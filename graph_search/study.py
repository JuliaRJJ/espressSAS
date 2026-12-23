"""Read-only snapshot for cross-sample statistics. Keep routes separate from evidence."""

from functools import cached_property, lru_cache

SAMPLES = """
MATCH (s:Sample)
RETURN s.uid AS id,s.name AS name,s.kind AS kind, COUNT { (s)-[:HAS_MEASUREMENT]->() } AS measured,
 [(s)-[:HAS_COMPONENT]->(c) | {id:c.uid,name:c.name,smiles:c.canonical_smiles,class:c.surfactant_class}] AS components,
 [(s)-[:HAS_COMPONENT]->(c)<-[:PRODUCES]-(r:Route)|r.uid] AS routes
"""
CATALOG = """
MATCH (e:CatalogEntry)
RETURN e.uid AS id,e.name AS name,e.surfactant_group AS family,e.surfactant_type AS kind,
 e.hydrophobe AS hydrophobe,e.head_group AS head,e.formula_pattern AS formula,e.reference_smiles AS smiles,e.reference_sample_name AS reference,e.cas_numbers_reported AS cas,
 [(e)-[:HAS_ROUTE]->(r) | r.uid] AS routes,
 [(e)-[:HAS_ROUTE]->(:Route)-[:PRODUCES]->(c)<-[:HAS_COMPONENT]-(s) | s.uid] AS samples
"""
ROUTES = """
MATCH (r:Route)
RETURN r.uid AS id,properties(r) AS raw,
 [(r)-[:REPORTED_IN]->(src) | src {.uid,.identifier,.title,.url}] AS sources
"""
FACTS = """
MATCH (p:Property {code:$code})<-[:MEASURES_PROPERTY]-(m)
WHERE m:Measurement OR m:Summary OR (m:ParameterSet AND p.code='Pour_point_c')
OPTIONAL MATCH (s:Sample)-[:HAS_MEASUREMENT]->(m)
OPTIONAL MATCH (m)-[:HAS_CONDITION]->(c)
RETURN s.uid AS id, m.uid AS uid, p.code AS code, m.sample_name_reported AS reported,
 m.normalized_value AS value,m.normalized_unit AS unit,m.method AS method,
 m.record_kind AS kind,m.source_locator AS locator,m.is_calculated AS calculated,
 coalesce(m.value_cat,CASE WHEN m.normalized_value IS NULL THEN
 head([(m)-[:HAS_REPORTED_VALUE]->(v)|v.raw_value]) END) AS category,
 properties(c) AS condition,
 [(m)-[:REPORTED_IN]->(src)|src {.uid,.identifier,.url,.title}] AS sources,
 [(e:CatalogEntry)-[v:HAS_EVIDENCE]->(m)|{id:e.uid,name:e.name,match:v.match_type}] AS evidence
"""


class Study:
    def __init__(self, db):
        self.db = db
        self.facts = lru_cache(maxsize=12)(self._facts)

    @cached_property
    def samples(self):
        return {s["id"]: s for s in self.db.read(SAMPLES)}

    @cached_property
    def catalog(self):
        return {s["id"]: s for s in self.db.read(CATALOG)}

    @cached_property
    def routes(self):
        return {r["id"]: r for r in self.db.read(ROUTES)}

    def _facts(self, code):
        rows = self.db.read(FACTS, {"code": code})
        for r in rows:
            c = r["condition"] = r["condition"] or {}
            r.update(
                temp=c.get("temperature_c"),
                salt=c.get("salinity_mg_l"),
                conc=c.get("surfactant_concentration"),
            )
            if not r["id"]:
                r["id"] = r["uid"]
            if r["calculated"]:
                r["origin"] = "Расчёт"
            elif r["calculated"] is False and (
                r["kind"] == "reported_lab_value"
                or any(
                    k in (r["method"] or "").lower()
                    for k in ("tensiomet", "visual assessment")
                )
            ):
                r["origin"] = "Эксперимент по методу или лабораторной записи"
            else:
                r["origin"] = "Метод не подтверждён"
        return rows

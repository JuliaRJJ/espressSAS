"""Static Cypher queries; user input is supplied only as parameters."""
REQUIRED_IMPORTS = ('sqlite:baseline:v1', 'pav96:catalog:v1')
IMPORT_STATUS = 'MATCH (r:ImportRun) RETURN r.uid AS uid, r.status AS status ORDER BY uid'
MEDIA = 'MATCH (c:Condition) WHERE c.medium IS NOT NULL RETURN DISTINCT c.medium AS medium ORDER BY medium'
PROPERTIES = '''
MATCH (p:Property)
OPTIONAL MATCH (m:Measurement)-[:MEASURES_PROPERTY]->(p)
RETURN p.code AS code, p.name AS name, p.preferred_unit AS preferred_unit,
       collect(DISTINCT m.normalized_unit) AS units, count(DISTINCT m) AS measurement_count
ORDER BY code
'''
FILTER = '''
// 1. Find measurements and apply all supplied filters.
MATCH (m:Measurement)-[:MEASURES_PROPERTY]->(p:Property)
WHERE ($property IS NULL OR p.code = $property)
  AND ($unit IS NULL OR m.normalized_unit = $unit)
  AND ($value_min IS NULL OR m.normalized_value >= $value_min)
  AND ($value_max IS NULL OR m.normalized_value <= $value_max)
  AND ($uid IS NULL OR m.uid=$uid)
  AND ($source IS NULL OR EXISTS { MATCH (m)-[:REPORTED_IN]->(src:Source)
       WHERE src.uid=$source OR toLower(src.identifier)=toLower($source) })
  AND ($sample IS NULL OR EXISTS { MATCH (:Sample {uid:$sample})-[:HAS_MEASUREMENT]->(m) })
  AND ($q IS NULL OR EXISTS { MATCH (s:Sample)-[:HAS_MEASUREMENT]->(m) WHERE s.uid IN $ids }
    OR (CASE WHEN $exact THEN toLower(m.sample_name_reported) IN $variants
             ELSE toLower(m.sample_name_reported) CONTAINS $q END)
    OR EXISTS { MATCH (c:CatalogEntry)-[:HAS_EVIDENCE]->(m)
                WHERE CASE WHEN $exact THEN toLower(c.name) IN $variants
                           ELSE toLower(c.name) CONTAINS $q END })
  AND (($medium IS NULL AND $temperature_min IS NULL AND $temperature_max IS NULL)
    OR EXISTS { MATCH (m)-[:HAS_CONDITION]->(cond:Condition)
                WHERE ($medium IS NULL OR toLower(cond.medium) = $medium)
                  AND ($temperature_min IS NULL OR cond.temperature_c >= $temperature_min)
                  AND ($temperature_max IS NULL OR cond.temperature_c <= $temperature_max) })
'''

COUNTS = FILTER + '''
OPTIONAL MATCH (s:Sample)-[:HAS_MEASUREMENT]->(m)
RETURN s.uid AS uid, count(DISTINCT m) AS n
'''

PAGE = '''
WITH DISTINCT m, p ORDER BY m.uid, p.code SKIP $offset LIMIT $fetch
'''

# One representative measurement per real sample, before paging.
SAMPLE_PAGE = '''
MATCH (s:Sample)-[:HAS_MEASUREMENT]->(m)
WITH s, min(m.uid) AS first_id ORDER BY first_id,s.uid SKIP $offset LIMIT $fetch
MATCH (m:Measurement {uid:first_id})-[:MEASURES_PROPERTY]->(p:Property)
WITH m,p ORDER BY m.uid
'''

DETAILS = '''
// 3. Collect the evidence without multiplying measurement rows.
RETURN m.uid AS measurement_uid,
       head([(s:Sample)-[:HAS_MEASUREMENT]->(m) | s {.uid, .name, .kind}]) AS sample,
       [(m)<-[:HAS_MEASUREMENT]-(:Sample)-[r:HAS_COMPONENT]->(c:Compound) |
          c {.uid, .name, .canonical_smiles, fraction: properties(r)['fraction'],
             fraction_kind: properties(r)['fraction_kind']}] AS components,
       m.sample_name_reported AS sample_name_reported,
       p.code AS property_code, m.normalized_value AS value, m.normalized_unit AS unit,
       m.value_cat AS value_cat, m.normalization_status AS normalization_status, m.is_calculated AS is_calculated,
       m.record_kind AS record_kind, m.source_locator AS source_locator,
       [(m)-[:HAS_CONDITION]->(c:Condition) | properties(c)] AS conditions,
       [(m)-[:REPORTED_IN]->(s:Source) | s {.uid, .identifier, .url, .title}] AS sources,
       [(c:CatalogEntry)-[r:HAS_EVIDENCE]->(m) |
          c {.uid, .name, match_type: r.match_type, reference_match_type: r.reference_match_type,
             raw_record_uid: r.raw_record_uid, source_url: r.source_url,
             source_locator: r.source_locator}] AS catalog_evidence,
       [(m)-[:HAS_REPORTED_VALUE]->(v:ReportedValue) | properties(v)] AS reported_values,
       [(s:Sample)-[:HAS_MEASUREMENT]->(m)
          WHERE $q IS NOT NULL AND s.uid IN $ids |
          {kind: 'sample', uid: s.uid, name: s.name}] +
       [(m)<-[:HAS_MEASUREMENT]-(:Sample)-[:HAS_COMPONENT]->(c:Compound)
          WHERE $q IS NOT NULL AND toLower(c.name) CONTAINS $q |
          {kind: 'component', uid: c.uid, name: c.name}] +
       [(c:CatalogEntry)-[:HAS_EVIDENCE]->(m)
          WHERE $q IS NOT NULL AND toLower(c.name) CONTAINS $q |
          {kind: 'catalog', uid: c.uid, name: c.name}] +
       CASE WHEN $q IS NOT NULL AND toLower(m.sample_name_reported) CONTAINS $q
          THEN [{kind: 'reported_sample', uid: m.uid, name: m.sample_name_reported}]
          ELSE [] END AS name_matches
'''

MEASUREMENTS = FILTER + PAGE + DETAILS
SAMPLES = FILTER + SAMPLE_PAGE + DETAILS

SAMPLE_INFO = '''
MATCH (s:Sample {uid:$id})
RETURN s {.uid,.name,.kind,.formulation_components} AS sample,
 [(s)-[r:HAS_COMPONENT]->(c:Compound) | c {.uid,.name,.canonical_smiles,.formula,
 .iupac_name,.pubchem_title,.cas,.cas_all,.molecular_weight,.formal_charge,
 .is_mixture,.counterion_missing,.inchi,.inchi_key_full,.synonyms,.surfactant_class,
 .pubchem_cid,.hba,.hbd,.rotatable_bonds,.tpsa,.xlogp,
 fraction:r.fraction, fraction_kind:r.fraction_kind}] AS components
'''
SAMPLE_PROPERTIES = '''
MATCH (s:Sample {uid:$id})-[:HAS_MEASUREMENT]->(m)-[:MEASURES_PROPERTY]->(p)
RETURN p.code AS code,count(DISTINCT m) AS n ORDER BY n DESC, code
'''
SAMPLE_SOURCES = '''
MATCH (:Sample {uid:$id})-[:HAS_MEASUREMENT]->(m)-[:REPORTED_IN]->(src)
RETURN src {.uid,.identifier,.title,.url} AS source,count(DISTINCT m) AS n ORDER BY n DESC
'''
RELATED = '''
MATCH (src:Source)<-[:REPORTED_IN]-(m)<-[:HAS_MEASUREMENT]-(s:Sample)
WHERE src.uid=$id OR toLower(src.identifier)=toLower($id)
RETURN s.uid AS uid,s.name AS name,count(DISTINCT m) AS n ORDER BY n DESC,uid
SKIP $offset LIMIT $limit
'''

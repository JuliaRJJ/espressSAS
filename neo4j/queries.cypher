// 1. Позиции каталога и доступные виды сведений.
MATCH (c:CatalogEntry)
OPTIONAL MATCH (c)-[:HAS_EVIDENCE]->(e)
RETURN c.catalog_row AS row, c.name AS name,
       count(DISTINCT e) AS evidence_count, collect(DISTINCT e.record_kind) AS kinds
ORDER BY toInteger(row);

// 2. Измерения выбранной позиции каталога: обязательно показывать тип соответствия.
MATCH (c:CatalogEntry {catalog_row:'8'})-[link:HAS_EVIDENCE]->(m:Measurement)
MATCH (m)-[:MEASURES_PROPERTY]->(p:Property)
MATCH (m)-[:REPORTED_IN]->(src:Source)
OPTIONAL MATCH (m)-[:HAS_CONDITION]->(cond:Condition)
RETURN c.name, m.uid, p.code, m.normalized_value, m.normalized_unit,
       m.normalization_status, m.record_kind, m.is_calculated,
       cond.temperature_c, cond.medium, src.identifier, src.url, m.source_locator,
       collect(DISTINCT link.match_type) AS match_types,
       collect(DISTINCT link.source_url) AS evidence_urls
ORDER BY p.code, m.normalized_value;

// 3. ККМ <= 0.001 mol/L в воде, 20–30 C: исключить расчётные и несопоставимые значения.
MATCH (s:Sample)-[:HAS_MEASUREMENT]->(m:Measurement)-[:MEASURES_PROPERTY]->(:Property {code:'cmc'})
MATCH (m)-[:HAS_CONDITION]->(cond:Condition)
MATCH (m)-[:REPORTED_IN]->(src:Source)
WHERE m.normalized_unit = 'mol/L' AND m.normalized_value <= 0.001
  AND m.normalization_status IN ['reported_unit', 'converted']
  AND m.is_calculated = false
  AND cond.medium = 'water' AND cond.temperature_c >= 20 AND cond.temperature_c <= 30
RETURN s.name, m.uid, m.normalized_value, m.normalized_unit, cond.temperature_c,
       cond.salinity_mg_l, src.identifier, m.source_locator
ORDER BY m.normalized_value LIMIT 30;

// 4. Исходные строки для конкретного измерения (заменить uid).
MATCH (m:Measurement {uid:'legacy:Measurement:1'})-[:FROM_RECORD]->(r:RawRecord)
MATCH (r)-[:FROM_SOURCE]->(src:Source)
RETURN m.uid, r.file_name, r.line_number, r.status, r.fields_json, src.identifier;

// 5. Отдельно сводки: их нельзя включать в выдачу отдельных экспериментов.
MATCH (c:CatalogEntry)-[link:HAS_EVIDENCE]->(s:Summary)-[:MEASURES_PROPERTY]->(p:Property)
RETURN c.name, p.code, s.normalized_value, s.normalized_unit,
       s.summary_statistic, s.summary_min, s.summary_max, s.summary_n,
       link.match_type, s.source_locator LIMIT 30;

// 6. Визуализация небольшого фрагмента в Neo4j Browser.
MATCH path=(c:CatalogEntry {catalog_row:'8'})-[:HAS_EVIDENCE]->(:Measurement)-[:MEASURES_PROPERTY]->(:Property)
RETURN path LIMIT 30;

// 7. Статус импорта. Оба снимка должны быть complete.
MATCH (r:ImportRun) RETURN r.uid, r.status, r.sha256, r.updated_at ORDER BY r.uid;

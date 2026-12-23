"""Import the PAV96 catalogue and its typed evidence after the SQLite baseline."""
from __future__ import annotations

from collections import Counter
import csv
import math

from .common import (Plan, apply_plan, check_run, connection, csv_path, digest,
    file_hash, flag, json_text, legacy, mark_run, number, parser, property_uid,
    report, source_key, verify_plan)
from .migrate_sqlite import RUN_ID as SQLITE_RUN_ID, load_legacy

RUN_ID = 'pav96:catalog:v1'
CATALOG_FIELDS = '''catalog_row name surfactant_type surfactant_group cas_numbers_reported
ec_numbers_reported smiles hydrophobe head_group eo_mean po_mean counterions
formula_variants formula_pattern representative_molar_mass_g_mol
variant_molar_mass_min_g_mol variant_molar_mass_max_g_mol hydroxyl_number_mg_koh_g
reference_match_type reference_sample_name reference_cas_numbers reference_smiles
reference_formula reference_molar_mass_g_mol griffin_hlb_calculated
reference_hydroxyl_number_mg_koh_g_calculated reference_datasets reference_source_url'''.split()
EVIDENCE_FIELDS = '''record_kind measurement_id sample_id sample_name match_type property_code
value unit normalization_status reported_value_1 reported_unit_1 reported_value_2
reported_unit_2 medium temperature_c salinity_mg_l ionic_strength_mmol_l ph
surfactant_concentration surfactant_concentration_unit additives oil_phase
oil_api_gravity oil_density_g_cm3 oil_viscosity_mpa_s method is_calculated
source_identifier source_url source_locator summary_statistic summary_min
summary_max summary_n summary_temperature_min_c summary_temperature_max_c
summary_salinity_min_mg_l summary_salinity_max_mg_l source_dataset hld_k hld_at
hld_b formulation_dose_percent monosurfactant_share_percent'''.split()
NUMERIC = frozenset('''eo_mean po_mean representative_molar_mass_g_mol
variant_molar_mass_min_g_mol variant_molar_mass_max_g_mol hydroxyl_number_mg_koh_g
reference_molar_mass_g_mol griffin_hlb_calculated
reference_hydroxyl_number_mg_koh_g_calculated value temperature_c salinity_mg_l
ionic_strength_mmol_l ph surfactant_concentration oil_api_gravity oil_density_g_cm3
oil_viscosity_mpa_s summary_min summary_max summary_n summary_temperature_min_c
summary_temperature_max_c summary_salinity_min_mg_l summary_salinity_max_mg_l
hld_k hld_at formulation_dose_percent monosurfactant_share_percent'''.split())
CONDITION_FIELDS = '''medium temperature_c salinity_mg_l ionic_strength_mmol_l ph
surfactant_concentration surfactant_concentration_unit additives oil_phase
oil_api_gravity oil_density_g_cm3 oil_viscosity_mpa_s'''.split()
KINDS = frozenset(('measurement', 'source_summary', 'source_parameter', 'reported_lab_value', 'catalog_only'))


def typed(row, fields):
    return {k: number(row[k]) if k in NUMERIC else row[k] or None for k in fields}


def same_number(left, right):
    if left is None or right is None:
        return left is right
    return math.isclose(left, right, rel_tol=1e-7, abs_tol=1e-10)


def build_catalog(rows, baseline):
    p = Plan()
    legacy_measurements = {str(r['id']): r for r in baseline.tables['measurements']}
    legacy_properties = {r['id']: r['code'] for r in baseline.tables['properties']}
    legacy_conditions = {r['id']: r for r in baseline.tables['conditions']}
    source_ids = {}
    for row in baseline.tables['sources']:
        key = source_key(row['identifier'])
        uid = legacy('Source', row['id'])
        if key in source_ids and source_ids[key] != uid:
            raise ValueError(f'Ambiguous source identifier: {key}')
        source_ids[key] = uid
    dataset = p.node('Source', 'pav96:dataset:v1', kind='dataset', identifier='local:pav96:v1', title='ПАВ96: исходный CSV')
    kinds = Counter()
    reused, added = set(), set()

    for line, row in enumerate(rows, 2):
        try:
            if set(row) != set(CATALOG_FIELDS + EVIDENCE_FIELDS) or any(v is None for v in row.values()):
                raise ValueError('Unexpected CSV columns or missing cells')
            kind = row['record_kind']
            if kind not in KINDS:
                raise ValueError(f'Unknown record_kind: {kind}')
            kinds[kind] += 1
            if not row['catalog_row'].isdigit() or not row['name']:
                raise ValueError('catalog_row and name are required')
            # Validate every typed scalar, including fields preserved only in the raw record.
            typed(row, NUMERIC)
            calculated = flag(row['is_calculated'])
            cat = p.node('CatalogEntry', f'pav96:catalog:{row["catalog_row"]}', **typed(row, CATALOG_FIELDS))
            raw = p.node('RawRecord', f'pav96:row:{line}', line_number=line,
                         status='imported_as_reported', fields_json=json_text(row))
            p.edge(('RawRecord', raw), 'FROM_SOURCE', ('Source', dataset))
            p.edge(('CatalogEntry', cat), 'FROM_RECORD', ('RawRecord', raw))
            if kind == 'catalog_only':
                if row['property_code'] or row['measurement_id'] or row['value']:
                    raise ValueError('catalog_only must not contain a measurement')
                continue
            if not row['property_code'] or not row['source_identifier']:
                raise ValueError('Evidence requires property_code and source_identifier')
            key = source_key(row['source_identifier'])
            source = source_ids.get(key)
            if source is None:
                source = f'pav96:source:{digest(key)}'
                url = 'https://doi.org/' + key if key.startswith('10.') else row['source_url'].split('#')[0]
                p.node('Source', source, identifier=key, identifier_key=key,
                       kind='bibliographic_reference', url=url)
                source_ids[key] = source
            prop = property_uid(row['property_code'])
            # Existing property names and preferred units remain authoritative.
            if prop not in baseline.plan.nodes['Property']:
                p.node('Property', prop, code=row['property_code'], name=row['property_code'])
            value = number(row['value'])
            facts = dict(normalized_value=value, normalized_unit=row['unit'] or None,
                         normalization_status=row['normalization_status'] or None,
                         source_locator=row['source_locator'] or None,
                         method=row['method'] or None, is_calculated=calculated, record_kind=kind)
            if kind == 'measurement':
                if not row['measurement_id'] or not row['sample_id'] or not row['sample_name']:
                    raise ValueError('measurement requires measurement_id, sample_id, sample_name')
                comparable = row['normalization_status'] in ('reported_unit', 'converted')
                if row['normalization_status'] not in ('reported_unit', 'converted', 'unit_not_comparable', 'ambiguous', 'source_value_mismatch'):
                    raise ValueError('Unknown normalization_status')
                if (value is not None) != bool(row['unit']) or comparable != (value is not None):
                    raise ValueError('Value/unit do not agree with normalization_status')
                old = legacy_measurements.get(row['measurement_id'])
                if old is not None:
                    _check_legacy_match(row, old, legacy_properties, legacy_conditions, source, value, calculated)
                    evidence = ('Measurement', legacy('Measurement', old['id']))
                    reused.add(row['measurement_id'])
                else:
                    uid = f'pav96:measurement:{row["measurement_id"]}'
                    evidence = ('Measurement', uid)
                    p.node('Measurement', uid, **facts, external_id=row['measurement_id'],
                           source_uid=source, sample_uid=f'pav96:sample:{row["sample_id"]}',
                           property_code=row['property_code'])
                    sample = p.node('Sample', f'pav96:sample:{row["sample_id"]}',
                                    name=row['sample_name'], kind='unresolved', external_id=row['sample_id'])
                    p.edge(('Sample', sample), 'HAS_MEASUREMENT', evidence)
                    added.add(row['measurement_id'])
            elif kind == 'reported_lab_value':
                uid = f'pav96:lab:{digest(json_text([cat, key, row["source_locator"], row["property_code"]]))}'
                evidence = ('Measurement', uid)
                p.node('Measurement', uid, **facts, sample_name_reported=row['sample_name'],
                       **typed(row, ['formulation_dose_percent', 'monosurfactant_share_percent']))
            else:
                label = 'Summary' if kind == 'source_summary' else 'ParameterSet'
                uid = f'pav96:{kind}:{line}'
                evidence = (label, uid)
                extra = ['summary_statistic', 'summary_min', 'summary_max', 'summary_n',
                    'summary_temperature_min_c', 'summary_temperature_max_c',
                    'summary_salinity_min_mg_l', 'summary_salinity_max_mg_l', 'source_dataset',
                    'hld_k', 'hld_at', 'hld_b']
                p.node(label, uid, **facts, **typed(row, extra), sample_name_reported=row['sample_name'])
            p.edge(('CatalogEntry', cat), 'HAS_EVIDENCE', evidence, key=raw,
                   match_type=row['match_type'], reference_match_type=row['reference_match_type'], raw_record_uid=raw,
                   source_url=row['source_url'], source_locator=row['source_locator'], source_dataset=row['source_dataset'])
            p.edge(evidence, 'FROM_RECORD', ('RawRecord', raw))
            p.edge(evidence, 'MEASURES_PROPERTY', ('Property', prop))
            p.edge(evidence, 'REPORTED_IN', ('Source', source))
            # Legacy measurement conditions are already linked and never overwritten.
            if kind != 'measurement' or row['measurement_id'] not in legacy_measurements:
                cond_props = typed(row, CONDITION_FIELDS)
                if any(v is not None for v in cond_props.values()):
                    condition = p.node('Condition', evidence[1] + ':condition', **cond_props)
                    p.edge(evidence, 'HAS_CONDITION', ('Condition', condition))
                for position in (1, 2):
                    raw_value = row[f'reported_value_{position}']
                    raw_unit = row[f'reported_unit_{position}']
                    if raw_value or raw_unit:
                        reported = p.node('ReportedValue', f'{evidence[1]}:value:{position}',
                                          position=position, raw_value=raw_value, raw_unit=raw_unit)
                        p.edge(evidence, 'HAS_REPORTED_VALUE', ('ReportedValue', reported))
        except (ValueError, KeyError) as e:
            raise ValueError(f'CSV line {line}: {e}') from e
    # One edge per route, independent of the number of CSV evidence rows.
    for route in baseline.tables['routes']:
        if route.get('catalog_row') is not None:
            p.edge(('CatalogEntry', f"pav96:catalog:{route['catalog_row']}"), 'HAS_ROUTE',
                   ('Route', legacy('Route', route['id'])))
    p.validate(baseline.plan)
    return p, dict(rows=len(rows), record_kinds=dict(kinds),
                   reused_legacy_measurements=len(reused), new_measurements=len(added), graph=p.counts())


def _check_legacy_match(row, old, props, conditions, source, value, calculated):
    expected = (str(old['sample_id']), props[old['property_id']], old['normalized_unit'] or '',
                legacy('Source', old['source_id']), old['normalization_status'], bool(old['is_calculated']))
    actual = (row['sample_id'], row['property_code'], row['unit'], source,
              row['normalization_status'], calculated)
    if actual != expected or not same_number(value, old['normalized_value']):
        raise ValueError(f'measurement_id {row["measurement_id"]} conflicts with SQLite')
    condition = conditions.get(old['condition_id'], {})
    for key in CONDITION_FIELDS:
        old_key = 'additives_raw' if key == 'additives' else key
        if not row[key] or condition.get(old_key) is None:
            continue
        equal = same_number(number(row[key]), condition[old_key]) if key in NUMERIC else row[key] == condition[old_key]
        if not equal:
            raise ValueError(f'measurement_id {row["measurement_id"]}: condition {key} conflicts with SQLite')


def load_catalog(path, baseline):
    before = file_hash(path)
    with path.open(encoding='utf-8-sig', newline='') as f:
        reader = csv.DictReader(f)
        if reader.fieldnames is None or len(reader.fieldnames) != len(set(reader.fieldnames)):
            raise ValueError('CSV requires unique column names')
        rows = list(reader)
    if not rows:
        raise ValueError('CSV is empty')
    p, stats = build_catalog(rows, baseline)
    if file_hash(path) != before:
        raise ValueError('CSV changed during preflight')
    stats['source_sha256'] = before
    return p, stats


def main():
    args = parser(__doc__, csv=True).parse_args()
    if args.batch_size < 1:
        raise ValueError('--batch-size must be positive')
    baseline = load_legacy(args.sqlite)
    plan, result = load_catalog(csv_path(args.csv), baseline)
    if not args.dry_run:
        with connection() as (driver, database):
            check_run(driver, database, SQLITE_RUN_ID, baseline.sha, required=True)
            check_run(driver, database, RUN_ID, result['source_sha256'])
            mark_run(driver, database, RUN_ID, result['source_sha256'], 'loading')
            apply_plan(driver, database, plan, args.batch_size)
            verify_plan(driver, database, plan, args.batch_size)
            mark_run(driver, database, RUN_ID, result['source_sha256'], 'complete')
    report(args, result)


if __name__ == '__main__':
    main()

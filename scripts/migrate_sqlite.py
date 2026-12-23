"""Migrate the frozen legacy SQLite snapshot without changing its chemical assignments."""
from __future__ import annotations

from dataclasses import dataclass
import json

from .common import (Plan, apply_plan, check_run, connection, file_hash, legacy,
    mark_run, parser, property_uid, read_snapshot, report, source_key, verify_plan)

TABLES = ('sources', 'raw_records', 'compounds', 'samples', 'properties',
    'conditions', 'measurements', 'measurement_values', 'sample_components',
    'measurement_provenance', 'sample_enrichment', 'hld_parameters', 'routes')
RUN_ID = 'sqlite:baseline:v1'


@dataclass
class LegacyData:
    plan: Plan
    tables: dict
    sha: str


def build_legacy(tables):
    p = Plan()
    for table, label in (('sources', 'Source'), ('raw_records', 'RawRecord'),
            ('compounds', 'Compound'), ('samples', 'Sample'), ('conditions', 'Condition'),
            ('measurements', 'Measurement'), ('routes', 'Route')):
        for row in tables[table]:
            props = {k: v for k, v in row.items() if k != 'id'}
            props['legacy_id'] = row['id']
            if label == 'Source':
                props['identifier_key'] = source_key(row['identifier'])
            if label == 'Measurement':
                props['record_kind'] = 'measurement'
                props['is_calculated'] = bool(row['is_calculated'])
            p.node(label, legacy(label, row['id']), **props)
    prop_ids = {}
    for row in tables['properties']:
        uid = property_uid(row['code'])
        prop_ids[row['id']] = uid
        p.node('Property', uid, **{k: v for k, v in row.items() if k != 'id'}, legacy_id=row['id'])

    def link(label, row, field, target, rel):
        if row.get(field) is not None:
            p.edge((label, legacy(label, row['id'])), rel, (target, legacy(target, row[field])))

    for row in tables['sources']:
        link('Source', row, 'parent_source_id', 'Source', 'PART_OF')
    for row in tables['raw_records']:
        link('RawRecord', row, 'source_id', 'Source', 'FROM_SOURCE')
    for table, label in (('compounds', 'Compound'), ('samples', 'Sample'), ('measurements', 'Measurement')):
        for row in tables[table]:
            link(label, row, 'raw_record_id', 'RawRecord', 'FROM_RECORD')
    for row in tables['sample_components']:
        p.edge(('Sample', legacy('Sample', row['sample_id'])), 'HAS_COMPONENT',
               ('Compound', legacy('Compound', row['compound_id'])),
               fraction=row['fraction'], fraction_kind=row['fraction_kind'])
    for row in tables['measurements']:
        m = ('Measurement', legacy('Measurement', row['id']))
        p.edge(('Sample', legacy('Sample', row['sample_id'])), 'HAS_MEASUREMENT', m)
        p.edge(m, 'MEASURES_PROPERTY', ('Property', prop_ids[row['property_id']]))
        link('Measurement', row, 'condition_id', 'Condition', 'HAS_CONDITION')
        link('Measurement', row, 'source_id', 'Source', 'REPORTED_IN')
    for row in tables['measurement_values']:
        uid = legacy('ReportedValue', f'{row["measurement_id"]}:{row["position"]}')
        p.node('ReportedValue', uid, **row)
        p.edge(('Measurement', legacy('Measurement', row['measurement_id'])),
               'HAS_REPORTED_VALUE', ('ReportedValue', uid))
    for row in tables['measurement_provenance']:
        m = ('Measurement', legacy('Measurement', row['measurement_id']))
        r = ('RawRecord', legacy('RawRecord', row['raw_record_id']))
        p.edge(r, 'SUPPORTS', m, key=str(row['sample_id']), sample_id=row['sample_id'])
        if row['sample_id'] is not None:
            p.edge(('Sample', legacy('Sample', row['sample_id'])),
                   'HAS_REFERENCED_MEASUREMENT', m, key=r[1], raw_record_uid=r[1])
    raw = {r['id']: r for r in tables['raw_records']}
    for row in tables['sample_enrichment']:
        uid = legacy('Sample', row['sample_id'])
        p.edge(('Sample', uid), 'ENRICHED_FROM', ('RawRecord', legacy('RawRecord', row['raw_record_id'])))
        fields = json.loads(raw[row['raw_record_id']]['fields_json'])
        p.node('Sample', uid, **{'enriched_' + k: v for k, v in fields.items()})
    for row in tables['hld_parameters']:
        uid = legacy('ParameterSet', row['raw_record_id'])
        p.node('ParameterSet', uid, **row, record_kind='hld_parameters')
        p.edge(('ParameterSet', uid), 'FROM_RECORD', ('RawRecord', legacy('RawRecord', row['raw_record_id'])))
        if row['sample_id'] is not None:
            p.edge(('ParameterSet', uid), 'HAS_SAMPLE', ('Sample', legacy('Sample', row['sample_id'])))
    keys = {c['id']: c.get('inchi_key_full') for c in tables['compounds']}
    for row in tables['routes']:
        if 'compound_match_status' in row:
            exact = row['compound_match_status'] == 'exact_inchi_key'
            if exact != (row['compound_id'] is not None) or (exact and (
                    not row.get('product_inchi_key_full') or
                    keys.get(row['compound_id']) != row['product_inchi_key_full'])):
                raise ValueError(f"Unverified product for route {row['id']}")
            if not all(row.get(k) for k in ('route_id', 'catalog_row', 'source_id', 'raw_record_id')):
                raise ValueError(f"Incomplete references for route {row['id']}")
        link('Route', row, 'raw_record_id', 'RawRecord', 'FROM_RECORD')
        link('Route', row, 'compound_id', 'Compound', 'PRODUCES')
        link('Route', row, 'source_id', 'Source', 'REPORTED_IN')
    p.validate()
    return p


def load_legacy(path):
    before = file_hash(path)
    with read_snapshot(path) as conn:
        tables = {t: [dict(r) for r in conn.execute('SELECT * FROM ' + t)] for t in TABLES}
    if before != file_hash(path):
        raise ValueError('SQLite changed during preflight')
    return LegacyData(build_legacy(tables), tables, before)


def main():
    args = parser(__doc__).parse_args()
    if args.batch_size < 1:
        raise ValueError('--batch-size must be positive')
    data = load_legacy(args.sqlite)
    result = dict(source_sha256=data.sha, input_tables={k: len(v) for k, v in data.tables.items()}, graph=data.plan.counts())
    if not args.dry_run:
        with connection() as (driver, database):
            check_run(driver, database, RUN_ID, data.sha)
            mark_run(driver, database, RUN_ID, data.sha, 'loading')
            apply_plan(driver, database, data.plan, args.batch_size)
            verify_plan(driver, database, data.plan, args.batch_size)
            mark_run(driver, database, RUN_ID, data.sha, 'complete')
    report(args, result)


if __name__ == '__main__':
    main()

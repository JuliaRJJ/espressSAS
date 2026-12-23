"""Shared graph plan, preflight checks, and batched Neo4j writes."""
from __future__ import annotations

import argparse
import base64
from collections import defaultdict
from contextlib import contextmanager
import hashlib
import json
import math
import os
from pathlib import Path
import sqlite3

ROOT = Path(__file__).resolve().parents[1]
LABELS = frozenset(('Source', 'RawRecord', 'Compound', 'Sample', 'Property',
                    'Condition', 'Measurement', 'ReportedValue', 'ParameterSet',
                    'Route', 'CatalogEntry', 'Summary', 'ImportRun'))
RELATIONS = frozenset(('PART_OF', 'FROM_SOURCE', 'FROM_RECORD', 'HAS_COMPONENT',
    'HAS_MEASUREMENT', 'MEASURES_PROPERTY', 'HAS_CONDITION', 'REPORTED_IN',
    'HAS_REPORTED_VALUE', 'SUPPORTS', 'HAS_REFERENCED_MEASUREMENT',
    'ENRICHED_FROM', 'HAS_SAMPLE', 'PRODUCES', 'HAS_EVIDENCE', 'HAS_ROUTE'))


def digest(value):
    return hashlib.sha256(value.encode('utf-8')).hexdigest()


def file_hash(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as f:
        for block in iter(lambda: f.read(1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()


def json_text(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


def number(value):
    if value is None or str(value).strip() == '':
        return None
    result = float(str(value).strip().replace(',', '.'))
    if not math.isfinite(result):
        raise ValueError(f'Non-finite number: {value!r}')
    return result


def flag(value):
    if value in (None, ''):
        return None
    if str(value) not in ('0', '1'):
        raise ValueError(f'Expected 0 or 1, got {value!r}')
    return bool(int(value))


def properties(row):
    """Keep scalar values; Neo4j does not accept nested maps as properties."""
    result = {}
    for key, value in row.items():
        if value is None or value == '':
            continue
        if isinstance(value, bytes):
            result[key + '_base64'] = base64.b64encode(value).decode('ascii')
        elif isinstance(value, (dict, list)):
            result[key + '_json'] = json_text(value)
        else:
            result[key] = value
    return result


class Plan:
    def __init__(self):
        self.nodes = defaultdict(dict)
        self.edges = defaultdict(dict)

    def node(self, label, uid, **props):
        if label not in LABELS:
            raise ValueError(f'Unknown label: {label}')
        props = properties(props)
        current = self.nodes[label].setdefault(uid, {'uid': uid})
        for key, value in props.items():
            if key in current and current[key] != value:
                raise ValueError(f'Conflicting {label} {uid}: {key}')
            current[key] = value
        return uid

    def edge(self, left, relation, right, key='', **props):
        if relation not in RELATIONS or left[0] not in LABELS or right[0] not in LABELS:
            raise ValueError('Unknown relationship or label')
        uid = digest(json_text([left, relation, right, key]))
        group = (left[0], relation, right[0])
        row = dict(uid=uid, left=left[1], right=right[1], props=properties(props))
        old = self.edges[group].get(uid)
        if old is not None and old != row:
            raise ValueError(f'Conflicting relationship: {uid}')
        self.edges[group][uid] = row

    def validate(self, baseline=None):
        for (left, _, right), rows in self.edges.items():
            for row in rows.values():
                for label, uid in ((left, row['left']), (right, row['right'])):
                    if uid not in self.nodes[label] and (baseline is None or uid not in baseline.nodes[label]):
                        raise ValueError(f'Missing endpoint: {label} {uid}')

    def counts(self):
        return {'nodes': {k: len(v) for k, v in sorted(self.nodes.items()) if v},
                'relationships': {':'.join(k): len(v) for k, v in sorted(self.edges.items()) if v}}


def legacy(label, value):
    return f'legacy:{label}:{value}'


def property_uid(code):
    return f'property:{code}'


def source_key(identifier):
    key = identifier.strip()
    for prefix in ('https://doi.org/', 'http://doi.org/', 'doi:'):
        if key.lower().startswith(prefix):
            key = key[len(prefix):].strip()
            break
    return key.lower() if key.startswith('10.') else key


@contextmanager
def read_snapshot(path):
    path = Path(path).resolve()
    if not path.is_file():
        raise ValueError(f'SQLite file does not exist: {path}')
    wal = Path(str(path) + '-wal')
    if wal.exists() and wal.stat().st_size:
        raise ValueError('Active WAL detected. Export a consistent SQLite backup first.')
    # immutable avoids creating -shm beside a static WAL-mode snapshot.
    conn = sqlite3.connect(path.as_uri() + '?mode=ro&immutable=1', uri=True)
    conn.row_factory = sqlite3.Row
    try:
        if conn.execute('PRAGMA quick_check').fetchone()[0] != 'ok':
            raise ValueError('SQLite integrity check failed')
        if conn.execute('PRAGMA foreign_key_check').fetchone() is not None:
            raise ValueError('SQLite has broken foreign keys')
        yield conn
    finally:
        conn.close()


def parser(description, csv=False):
    p = argparse.ArgumentParser(description=description)
    p.add_argument('--sqlite', type=Path, default=ROOT / 'data/surfactants.sqlite')
    if csv:
        p.add_argument('--csv', type=Path, help='Default: the only data/ПАВы_96*.csv')
    p.add_argument('--dry-run', action='store_true', help='Validate inputs without connecting to Neo4j')
    p.add_argument('--batch-size', type=int, default=500)
    p.add_argument('--report', type=Path)
    return p


def csv_path(value):
    if value is not None:
        return value
    matches = sorted((ROOT / 'data').glob('ПАВы_96*.csv'))
    if len(matches) != 1:
        raise ValueError('Specify --csv: expected exactly one data/ПАВы_96*.csv')
    return matches[0]


@contextmanager
def connection():
    from dotenv import load_dotenv
    from neo4j import GraphDatabase
    load_dotenv(ROOT / '.env', override=False)
    password = os.environ.get('NEO4J_PASSWORD')
    if not password or password == 'replace-with-a-long-local-password':
        raise ValueError('Set NEO4J_PASSWORD in .env')
    with GraphDatabase.driver(os.getenv('NEO4J_URI', 'bolt://localhost:7687'),
            auth=(os.getenv('NEO4J_USER', 'neo4j'), password)) as driver:
        driver.verify_connectivity()
        yield driver, os.getenv('NEO4J_DATABASE', 'neo4j')


def batches(rows, size):
    if size < 1:
        raise ValueError('--batch-size must be positive')
    rows = list(rows)
    for start in range(0, len(rows), size):
        yield rows[start:start + size]


def execute(driver, database, query, **params):
    return driver.execute_query(query, parameters_=params, database_=database).records


def check_run(driver, database, uid, sha, required=False):
    records = execute(driver, database, 'MATCH (n:ImportRun {uid:$uid}) RETURN n.sha256 AS sha, n.status AS status', uid=uid)
    if records and records[0]['sha'] != sha:
        raise ValueError(f'{uid}: source changed. Use a reviewed versioned migration; refusing stale associations.')
    if required and (not records or records[0]['status'] != 'complete'):
        raise ValueError(f'{uid}: matching completed import is required; run the corresponding importer first')


def apply_plan(driver, database, plan, size):
    if size < 1:
        raise ValueError('--batch-size must be positive')
    schema = (ROOT / 'neo4j/schema.cypher').read_text()
    for statement in schema.split(';'):
        if statement.strip():
            execute(driver, database, statement)
    for label, nodes in plan.nodes.items():
        if label == 'ImportRun':
            continue
        for chunk in batches(nodes.values(), size):
            execute(driver, database, f'UNWIND $rows AS row MERGE (n:{label} {{uid:row.uid}}) SET n += row', rows=chunk)
        if nodes:
            print(f'  {label}: {len(nodes)}', flush=True)
    for (left, rel, right), edges in plan.edges.items():
        for chunk in batches(edges.values(), size):
            records = execute(driver, database,
                f'UNWIND $rows AS row MATCH (a:{left} {{uid:row.left}}), (b:{right} {{uid:row.right}}) '
                f'MERGE (a)-[r:{rel} {{uid:row.uid}}]->(b) SET r += row.props RETURN count(r) AS n', rows=chunk)
            if records[0]['n'] != len(chunk):
                raise ValueError(f'Missing or duplicate graph endpoints: {left} {rel} {right}')


def mark_run(driver, database, uid, sha, status):
    execute(driver, database,
        'MERGE (r:ImportRun {uid:$uid}) SET r.sha256=$sha, r.status=$status, r.updated_at=datetime()',
        uid=uid, sha=sha, status=status)


def verify_plan(driver, database, plan, size=500):
    """Compare all planned properties, endpoints, and edge multiplicities."""
    for label, nodes in plan.nodes.items():
        for chunk in batches(nodes.values(), size):
            records = execute(driver, database, f'UNWIND $ids AS uid MATCH (n:{label} {{uid:uid}}) RETURN properties(n) AS props', ids=[r['uid'] for r in chunk])
            actual = {r['props']['uid']: r['props'] for r in records}
            if len(records) != len(chunk) or len(actual) != len(chunk):
                raise ValueError(f'Node count mismatch: {label}')
            for row in chunk:
                if any(actual[row['uid']].get(k) != v for k, v in row.items()):
                    raise ValueError(f'Node data mismatch: {label} {row["uid"]}')
    for (left, rel, right), edges in plan.edges.items():
        for chunk in batches(edges.values(), size):
            records = execute(driver, database,
                f'UNWIND $rows AS row MATCH (a:{left} {{uid:row.left}}), (b:{right} {{uid:row.right}}) '
                f'MATCH (a)-[r:{rel} {{uid:row.uid}}]->(b) '
                'RETURN a.uid AS left, b.uid AS right, properties(r) AS props', rows=chunk)
            actual = {r['props']['uid']: r for r in records}
            if len(records) != len(chunk) or len(actual) != len(chunk):
                raise ValueError(f'Relationship count mismatch: {left} {rel} {right}')
            for row in chunk:
                r = actual[row['uid']]
                if r['left'] != row['left'] or r['right'] != row['right'] or any(r['props'].get(k) != v for k, v in row['props'].items()):
                    raise ValueError(f'Relationship data mismatch: {row["uid"]}')


def report(args, result):
    result['status'] = 'dry_run_ok' if args.dry_run else 'verified'
    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n')
    print(json.dumps(result, ensure_ascii=False, indent=2))

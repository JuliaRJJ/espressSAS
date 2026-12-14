"""Opt-in test writes the supplied snapshots twice; never deletes graph data."""
import os
from pathlib import Path
import unittest

from scripts.common import (ROOT, apply_plan, check_run, connection, csv_path,
    execute, file_hash, mark_run, verify_plan)
from scripts.import_pav96 import RUN_ID as CATALOG_RUN_ID, load_catalog
from scripts.migrate_sqlite import RUN_ID, load_legacy


@unittest.skipUnless(os.getenv('NEO4J_INTEGRATION') == '1', 'Set NEO4J_INTEGRATION=1 to run live imports')
class LiveImportTest(unittest.TestCase):
    def test_import_twice_preserves_all_data_and_counts(self):
        sqlite = Path(os.getenv('SAS_TEST_SQLITE', ROOT / 'data/surfactants.sqlite'))
        csv = csv_path(Path(os.environ['SAS_TEST_CSV']) if 'SAS_TEST_CSV' in os.environ else None)
        baseline = load_legacy(sqlite)
        catalog, stats = load_catalog(csv, baseline)
        with connection() as (driver, database):
            counts = []
            for attempt in range(2):
                print(f'Import pass {attempt + 1}', flush=True)
                for uid, sha, plan in ((RUN_ID, baseline.sha, baseline.plan),
                                      (CATALOG_RUN_ID, stats['source_sha256'], catalog)):
                    check_run(driver, database, uid, sha)
                    mark_run(driver, database, uid, sha, 'loading')
                    apply_plan(driver, database, plan, 1000)
                    verify_plan(driver, database, plan, 1000)
                    mark_run(driver, database, uid, sha, 'complete')
                counts.append((
                    [dict(r) for r in execute(driver, database, 'MATCH (n) RETURN labels(n) AS labels, count(*) AS n ORDER BY labels')],
                    [dict(r) for r in execute(driver, database, 'MATCH ()-[r]->() RETURN type(r) AS type, count(*) AS n ORDER BY type')]))
            self.assertEqual(counts[0], counts[1], 'Repeated imports changed graph counts')
            verify_plan(driver, database, baseline.plan, 1000)
            verify_plan(driver, database, catalog, 1000)
            with self.assertRaisesRegex(ValueError, 'source changed'):
                check_run(driver, database, RUN_ID, 'wrong-source-hash')
        self.assertEqual(file_hash(sqlite), baseline.sha)
        self.assertEqual(file_hash(csv), stats['source_sha256'])


if __name__ == '__main__':
    unittest.main()

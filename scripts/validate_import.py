"""Rebuild expected graph from both inputs and verify every planned node and relation."""
from .common import check_run, connection, csv_path, parser, report, verify_plan
from .import_pav96 import RUN_ID, load_catalog
from .migrate_sqlite import RUN_ID as SQLITE_RUN_ID, load_legacy


def main():
    args = parser(__doc__, csv=True).parse_args()
    if args.batch_size < 1:
        raise ValueError('--batch-size must be positive')
    baseline = load_legacy(args.sqlite)
    catalog, stats = load_catalog(csv_path(args.csv), baseline)
    if not args.dry_run:
        with connection() as (driver, database):
            check_run(driver, database, SQLITE_RUN_ID, baseline.sha, required=True)
            check_run(driver, database, RUN_ID, stats['source_sha256'], required=True)
            verify_plan(driver, database, baseline.plan, args.batch_size)
            verify_plan(driver, database, catalog, args.batch_size)
    report(args, dict(sqlite_sha256=baseline.sha, catalog=stats, baseline=baseline.plan.counts()))


if __name__ == '__main__':
    main()

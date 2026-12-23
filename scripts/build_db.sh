#!/usr/bin/env bash
# Build and verify an isolated database. Never stop or delete the live graph.
set -euo pipefail
cd "$(dirname "$0")/.."
python_bin="${PYTHON:-python3}"
export GRAPH_VOLUME=espresssas-staging_staging_data GRAPH_HTTP_PORT=17474 GRAPH_BOLT_PORT=17687 GRAPH_RESTART=no
compose=(docker compose -p espresssas-staging -f docker-compose.yml)
if [[ ${1:-} == start || ${1:-} == stop ]]; then
    exec "${compose[@]}" "$1" neo4j
fi
reports=reports/staging
mkdir -p "$reports"
"$python_bin" -m scripts.validate_import --dry-run --report "$reports/preflight.json"
"${compose[@]}" up -d --wait --wait-timeout 180 neo4j
export NEO4J_URI=bolt://127.0.0.1:17687
"$python_bin" -m scripts.migrate_sqlite --report "$reports/sqlite-import.json"
"$python_bin" -m scripts.import_pav96 --report "$reports/pav96-import.json"
"$python_bin" -m scripts.validate_import --report "$reports/validation.json"
echo "Verified Neo4j at $NEO4J_URI. The main application still uses its original volume."

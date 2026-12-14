# Structured evidence

Use `jq` for a few JSON fields, Python's `json`/`csv`/`collections` for custom
invariants, and DuckDB for relational joins, JSONL aggregation and Parquet.
Scope inputs and select columns/aggregates before returning evidence.

```sh
jq '{name, scripts}' package.json
yq '.jobs.test.strategy' .github/workflows/ci.yml  # one YAML path
yq --yaml-fix-merge-anchor-to-spec 'explode(.) | .services.api' c.yml  # anchors and << merges resolved;
#   without the flag yq 4 lets a merge override keys the mapping sets itself (not the YAML spec)
yq -p toml -oy '.tool.ruff' pyproject.toml        # TOML in, YAML out; -e exits 1 when the path is missing
duckdb -no-agent -csv -c "SET autoinstall_known_extensions=false; SET autoload_known_extensions=false; SELECT status, count(*) AS n FROM read_json('artifacts/selected-run/*.json') GROUP BY status;"
sqlite3 -readonly snapshot.sqlite 'SELECT count(*) FROM events;'
```

The DuckDB flags target the verified CLI; check installed help on other versions.
Disable extension auto-install/autoload to avoid implicit downloads. Unsupported
formats/extensions need an explicit decision rather than a network fallback.
Use a temporary in-memory DuckDB connection; preserve source databases and files.
`sqlite3 -readonly` prevents ordinary writes through that connection; live WAL
snapshots and concurrent writers still need application-aware handling.

Save large query results locally. Return row counts, selected rows, input paths,
parse errors and coverage limits. CSV text search is not a substitute for quoted
CSV parsing. Reducing lines/bytes is a payload proxy, not a billing measurement.

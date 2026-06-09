# RESULTS

Running log of findings from the integration suite that are relevant to
duckicelake adoption or correctness. Add entries on top; do not delete.
Each entry: discovery context, what we observed, why it matters.

Tags: `behavior` (undocumented or surprising but not a bug), `bug`
(actual incorrect behavior), `doc` (gap in README/MISSING.md/etc.),
`compat` (client compatibility wart), `ops` (operational sharp edge).

---

## 2026-06-09 — Phase 0 smoke

### `behavior` `doc` — `CREATE TABLE` emits a schema-only snapshot
`tests/surface/test_smoke.py::test_create_append_scan_roundtrip`

A freshly created table has `current_snapshot()` set to a snapshot with
`summary["added-data-files"] == 0`. Source: DuckLake commits a snapshot
on every catalog mutation including DDL; the proxy materialises it as a
zero-data-file Iceberg snapshot. Acknowledged in code comments at
`src/duckicelake/notify.py:73–75` ("Schema-only snapshots (no data file
motion) — common for DDL commits").

**Why it matters:** the natural Iceberg mental model is "no snapshot
until first write." Adopters writing assertions like
`assert table.current_snapshot() is None` post-create will fail.
PyIceberg and Trino both accept this shape, but downstream code that
counts snapshots, or that expects `snapshot-log[]` to start empty, will
see one extra entry per CREATE.

Not documented in README. Worth a line in the "Snapshot chain" section.

### `behavior` — DuckLake snapshot ids are per-database, not per-table
`tests/surface/test_smoke.py::test_create_append_scan_roundtrip`

A brand-new table in a brand-new namespace had `current_snapshot.id == 3`
because prior test runs left snapshots in `ducklake_snapshot` and the
counter is global to the Postgres database.

**Why it matters:** anything that assumes "snapshot-id is small / starts
at 1 / monotonic per table" will be surprised. Time-travel across tests
can't use absolute snapshot ids — only relative deltas. The
"`DuckLake HEAD == Iceberg current-snapshot-id`" identity check in the
README is true *across* the catalog, which is the right semantics, but
the demo's per-table assertions hide the global-counter shape.

### `compat` `doc` — PyIceberg config shape is not in the README
`tests/_lib/clients.py::pyiceberg_catalog`

Correct PyIceberg construction:

```python
RestCatalog("lake", uri="http://proxy:8181", warehouse="lake", ...)
```

`uri` is the proxy's **base URL**, not the prefixed catalog URL.
PyIceberg discovers the prefix via `GET /v1/config?warehouse=lake`.
Passing `uri="http://proxy:8181/v1/lake"` results in `404` on
`http://proxy:8181/v1/lake/v1/config`.

Verified by reading `src/duckicelake/duckdb_client.py:251`. Not
documented in README; the README's PyIceberg snippet shows the v3 shim
install but not catalog construction.

### `compat` `doc` — DuckDB iceberg-ext ATTACH shape
`tests/_lib/clients.py::duckdb_iceberg_conn`

Correct DuckDB iceberg-ext ATTACH:

```sql
ATTACH 'lake' AS lake (
    TYPE ICEBERG,
    ENDPOINT 'http://proxy:8181',
    AUTHORIZATION_TYPE 'none',
    ACCESS_DELEGATION_MODE 'none'
)
```

First positional arg is the warehouse name (per `/v1/config`), not a
URL. README documents `ACCESS_DELEGATION_MODE 'none'` and the
`allow_moved_paths` gotcha, but doesn't show the canonical ATTACH form.
Source-of-truth example is `src/duckicelake/duckdb_client.py:123–130`.

### `behavior` — `/v1/oauth/tokens` returns 501 when no clients are configured
`tests/conftest.py::oauth_token`

With `DUCKICELAKE_OAUTH_CLIENTS` empty, the proxy responds 501 (not 404)
to `POST /v1/oauth/tokens`. Test harnesses that conditionally mint
tokens should treat 501 the same as 404.

**Why it matters:** spec-conformance for "endpoint exists but is
disabled" is 503 / 501 / 404 depending on your reading. Sticking with
501 is fine; just document it so client code doesn't crash on the
auth-off path. Worth carrying into the `negative/` suite as an explicit
test.

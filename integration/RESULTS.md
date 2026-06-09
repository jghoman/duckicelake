# RESULTS

Running log of findings from the integration suite that are relevant to
duckicelake adoption or correctness. Add entries on top; do not delete.
Each entry: discovery context, what we observed, why it matters.

Tags: `behavior` (undocumented or surprising but not a bug), `bug`
(actual incorrect behavior), `doc` (gap in README/MISSING.md/etc.),
`compat` (client compatibility wart), `ops` (operational sharp edge).

---

## 2026-06-09 — Phase 1 (negative)

### `bug` — `?snapshot-id=N` silently ignores non-existent ids
`tests/negative/test_not_found.py::test_load_table_at_missing_snapshot_silently_ignored` (regression pin)

`GET /v1/{prefix}/namespaces/{ns}/tables/{t}?snapshot-id=999999999999`
returns 200 with the *current* snapshot id in the response, not 400 or
404. The README's "?snapshot-id=N pins a historical snapshot for
time-travel" claim is false for non-existent ids.

Code path: `server.py:1218–1226` does contain a validation block
(`if not any(s["snapshot-id"] == snapshot_id_override for s in ...)`
raises 400), but the test shows it isn't taking effect on the standard
LoadTable path. Either the override is short-circuited before the
check (type coercion, `None` fallback) or the check is reached but its
result is discarded. Worth a focused investigation in `time_travel/`
during Phase 3.

**Why it matters:** clients doing time-travel reads will silently get
*current* data when their pin is wrong. Common cause: stale snapshot
ids cached client-side after compaction or expiry. The user thinks
they're querying as-of-T, gets as-of-now, sees data they shouldn't.

### `doc` — `summary.md` claim that `properties` are dropped on create is WRONG
`tests/negative/test_create_drops_fields.py::test_create_with_properties_persists_to_sidecar`

summary.md §4 ("Things silently dropped on create") listed
`req.properties` as embedded in the response doc but not persisted to
the sidecar. The integration test refutes this: a fresh LoadTable after
create returns the properties, including a `ducklake.snapshot-id` entry
the proxy adds itself.

So **`properties` on create do work correctly.** Update summary.md to
remove that bullet, and keep the `partition-spec` / `write-order` /
`stage-create` bullets which are still accurate (tested separately and
confirmed dropped / 501).

## 2026-06-09 — Phase 1 (surface)

### `bug` — `admin/compact` rewrites files with paths missing the `s3://` scheme
`tests/surface/test_admin.py::test_compact_then_scan_finds_files` (xfail, strict)

Sequence:
1. Create a table.
2. PyIceberg `append` N times — each file lands in the manifest with
   `file_path` = `s3://lakehouse/data/<ns>/<t>/data/...parquet`. Scans
   work.
3. `POST /v1/{prefix}/admin/namespaces/{ns}/tables/{t}/compact` — proxy
   calls `ducklake_merge_adjacent_files` + `ducklake_cleanup_old_files`,
   returns 200.
4. `LoadTable` after compact — the manifest entries for the rewritten
   files have `file_path` = `lakehouse/data/<ns>/<t>/data/...parquet`
   (no scheme). PyArrow's filesystem dispatch routes them to the local
   filesystem; the scan fails with
   `FileNotFoundError: Path does not exist 'lakehouse/...'`.

Disambiguated against multi-append-without-compact via a direct
`docker compose exec runner python -c ...` check: three sequential
appends in the same test path produce three `s3://...` paths and a
successful scan. So the issue is in the compact materialisation, not in
PyIceberg writes.

**Why it matters:** any operator running `compact` periodically (the
README endorses it as cron-safe) silently breaks every Iceberg client
that uses PyArrow's filesystem dispatch on the resulting tables —
which is PyIceberg, and likely Trino + Spark via Hadoop-style FS
selection too. Compact is meant to be a no-op for readers; today it's
a footgun.

**Root cause to verify:** likely in `materialize.py` or `catalog.py`'s
post-compact registration. DuckLake's `ducklake_data_file.path` for
compacted files is probably stored without the bucket scheme, and the
proxy doesn't prepend `s3://{bucket}/` the way it does for inserts.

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

# RESULTS

Running log of findings from the integration suite that are relevant to
duckicelake adoption or correctness. Add entries on top; do not delete.
Each entry: discovery context, what we observed, why it matters.

Tags: `behavior` (undocumented or surprising but not a bug), `bug`
(actual incorrect behavior), `doc` (gap in README/MISSING.md/etc.),
`compat` (client compatibility wart), `ops` (operational sharp edge).

**Confidence:** `🟢 baseline-confirmed` means the finding was checked
against `tabulario/iceberg-rest` and confirmed by differential — same
scenario passes against the reference impl but fails against
duckicelake. `🟡 client-only` means the finding rests on one or more
client behaviors without a reference comparison yet.

## QE-review follow-ups (Phase 3.6)

Following a Lead-QE coverage review, added differential / disambiguation tests and discovered:

| New finding | Tag | Status |
|---|---|---|
| Pydantic 422 responses use FastAPI's `{"detail": [...]}` envelope, not Iceberg spec `{"error": {...}}` | `bug` `compat` | 🟢 confirmed (direct-probe; baseline differential doesn't apply — spec-shape is unambiguous) |
| `day` partition transform writes fail "Invalid partition value" even via the proxy-accepted `add-partition-spec` action name | `bug` | 🟢 confirmed (disambiguated from the `add-spec` finding) |
| `bucket` partition transform writes fail same shape, independent of `add-spec` | `bug` | 🟢 confirmed |
| Nested types round-trip cleanly end-to-end on baseline (list-of-int, list-of-string, struct, map) | `validation` | ✅ confirms nested-type bug is purely in duckicelake's schema serialisation, not deeper |
| `truncate[N]` partition write **works** correctly through the old action name | `validation` | ✅ disambiguates: not all non-identity transforms broken |
| Compact preserves LoadTable and advances current-snapshot-id | `validation` | ✅ compaction itself is OK; only the post-compact scan path is broken (s3:// scheme drop) |
| Read-only branches: scan via the branch's snapshot_id returns the pinned snapshot's rows | `validation` | ✅ branch READ path works as advertised |
| Unknown / missing commit-action returns 4xx-5xx (varies between 422, 501) | `behavior` | ⚪ acceptable — no hard spec mandate; current behavior pinned |
| `dropTable?purgeRequested=true` actually clears S3 objects | `validation` | ✅ already covered by `surface/test_tables_crud.py::test_drop_table_with_purge_clears_s3` (predates QE review) |

## Attribution scoreboard (live)

| Finding | Differential result | Status |
|---|---|---|
| 404 envelope: all `NoSuchNamespaceException` | duckicelake collapses; baseline returns `NoSuchViewException` / `NoSuchTableException` per resource | 🟢 confirmed bug |
| PyIceberg `overwrite()` → `operation=delete` | duckicelake reports `delete`; baseline reports `append` | 🟢 confirmed bug |
| `FixedType(N)` → `binary` | duckicelake collapses; baseline preserves `fixed[16]` | 🟢 confirmed bug |
| Nested types as bare strings | duckicelake returns `"type": "list"`; baseline returns the full nested object and PyIceberg parses it | 🟢 confirmed bug |
| `int → long` promotion 501 | duckicelake refuses; baseline applies it | 🟢 confirmed bug |
| `rename-column` silently dropped | duckicelake doesn't apply; baseline does | 🟢 confirmed bug |
| Sort-order leak across tables | duckicelake leaks (2 fields in B's order); baseline scopes per-table (1 field) | 🟢 confirmed bug |
| `add-spec` action name unrecognized | duckicelake 501; baseline accepts | 🟢 confirmed bug |
| Trino can't read (NoSuchView misdispatch) | downstream of the 404-envelope bug → fixed by that | 🟢 (transitive) |
| `?snapshot-id=N` ignored | **both** duckicelake and baseline return current snapshot | ⚪ **re-classified — Iceberg-ecosystem behavior, not a duckicelake bug.** Spec apparently permits ignoring the server-side hint; clients filter via inline `metadata.snapshots[]`. |
| `UUIDType` write path failure | minimal differential case: **both impls succeed**. Original primitive-test failure was likely PyIceberg-specific around mixed-input lists. | ⚪ **likely spurious / re-investigate** |
| day-partition + bucket-partition write | downstream of `add-spec`: PyIceberg's `update_spec()` can't apply the spec on duckicelake at all. The "Invalid partition value" surfaced via the older `add-partition-spec` REST path; needs re-test once `add-spec` aliasing is added. | 🟢 (transitive on `add-spec`) |
| v3 → v2 format downgrade accepted | baseline doesn't accept v3 upgrade in default tabular-rest config; deferred until baseline v3 is enabled | 🟡 (pending) |
| Compact path missing `s3://` scheme | baseline has no compact endpoint; can't compare | ⚫ duckicelake-only feature; previously direct-probe confirmed |

**Net duckicelake bugs after Phase 3 + differential: 8 confirmed (🟢)
+ 1 transitive + 2 ecosystem (⚪) + 1 pending (🟡) + 1 single-side
(⚫).**

---

## 2026-06-09 — Meta: two compatibility axes, only one managed

### `compat` `doc` — file-format vs REST-surface drift are independent
*Cross-cutting; refer to from individual findings.*

duckicelake faces two independent spec-compatibility axes:

1. **File format** (v2 → v3) — Avro shape, Puffin DV, row lineage, v3
   primitive types. The `pyiceberg_v3.py` shim is the active mitigation
   here, monkey-patching `pyiceberg.manifest`, `pyiceberg.table.update`,
   `_apply_table_update`, and `IcebergType.handle_primitive_type`.
2. **REST API surface** (action names, request body shapes, error
   envelopes). No shim, no mitigation. The proxy implements the names
   from an older snapshot of the Iceberg REST OpenAPI spec — e.g.
   `add-partition-spec` but not `add-spec`. As clients move forward,
   this gap grows.

The `pyiceberg == 0.11.*` pin documented in summary.md was justified by
axis 1 (the shim's coupling to private symbols). The pin ALSO protects
against axis 2 — PyIceberg 0.11 still uses some older action names that
the proxy accepts. That second justification is not in summary.md and
should be added.

**Implication for adoption:** "supports modern Iceberg clients" is
narrower than it appears. The shim solves the file format problem for
PyIceberg only (not Trino, not Spark — they have their own paths).
Nothing solves the REST-surface drift, for any client, ever, until the
proxy itself catches up — or a server-side action-name aliasing layer
is added.

**Minimum-cost fix for REST drift:** alias the new action names to the
old ones inside the commit-table dispatcher in `server.py`. ~10 lines.
Probably also `add-sort` → `add-sort-order`, possibly others — needs a
sweep of PyIceberg / Trino / Spark current action vocabulary.

## 2026-06-09 — Phase 2 (commit actions)

### `bug` `compat` — Nested types serialize as bare strings, not Iceberg-spec objects
`tests/iceberg_types/test_nested.py::*` (5 tests, all xfail strict)

The proxy returns nested-type fields (struct, list, map) with `type` as
a **bare string** rather than the Iceberg-spec nested-type object.

Direct httpx probe — a `ListType(element_type=IntegerType())` column
comes back as:

```json
{"id": 1, "name": "tags", "required": false, "type": "list"}
```

The spec-correct shape is:

```json
{
  "id": 1, "name": "tags", "required": false,
  "type": {
    "type": "list",
    "element-id": 2,
    "element": "int",
    "element-required": false
  }
}
```

The bare-string form loses:
- The element type (was `int`)
- The element id (required for the manifest writer)
- The element-required flag

PyIceberg's Pydantic validator rejects every LoadTable response for a
table with any nested column:

```
ValidationError: Unsupported field type: 'list'
```

Same shape for `struct` and `map` columns — all collapse to bare type
strings.

**Why it matters:**
- **Nested types are completely unusable** end-to-end. Even though the
  proxy *accepts* a nested-type schema on create (the table goes into
  DuckLake's catalog), every subsequent client read is broken because
  the round-trip drops the type structure.
- This is one of the most-used features in real Iceberg workloads:
  user events (`struct<event_type, payload_json>`), tags arrays,
  property maps, addresses. Without nested-type support a catalog is
  toy-grade.
- Likely a `types.py` issue: the Iceberg → DuckDB translation maps
  nested types to DuckDB native types, but the **reverse** (DuckDB
  type → Iceberg JSON serialization) doesn't reconstruct the full
  nested object.

This is the most impactful finding so far. A real-world adopter trying
to load even a moderately complex table will hit this on the first
LoadTable.

### `bug` — `FixedType(N)` collapses to `binary` on create
`tests/iceberg_types/test_primitive_roundtrip.py::test_fixed_16` (xfail strict)

`POST .../tables` with a schema field `{"type": "fixed[16]"}` lands in
DuckLake's column store as a plain variable-length BLOB. A subsequent
LoadTable returns the schema field as `{"type": "binary"}`, dropping
the length constraint.

Verified by direct httpx probe — no PyIceberg layer involved:
```
input:  FixedType(16)
output: {"id": 1, "name": "v", "required": true, "type": "binary"}
```

**Why it matters:**
- Iceberg spec distinguishes `fixed[N]` from `binary`. Some encoders /
  optimizers behave differently on fixed-length columns (no length
  prefix on Parquet plain encoding, etc.).
- `fixed[N]` is the common shape for hash digests (16-byte UUIDs,
  20-byte SHA-1, 32-byte SHA-256). Collapsing to `binary` means readers
  no longer get the length guarantee.

Probably an entry in `types.py`'s Iceberg → DuckDB translation table
that maps `fixed[N]` to DuckDB's `BLOB`. Fix is to round-trip the
length through a sidecar column or a CHECK constraint, then surface
it back on read.

### `bug` `compat` — Server-side `?snapshot-id=N` is completely ignored
`tests/time_travel/test_snapshot_pin.py::test_load_at_first_data_snapshot` (xfail strict)
`tests/negative/test_not_found.py::test_load_table_at_missing_snapshot_silently_ignored` (xfail strict)

Combining the Phase 1 finding (non-existent snapshot id ignored) with
the Phase 3 finding (valid snapshot id also ignored):

```
GET /v1/{prefix}/namespaces/{ns}/tables/{t}?snapshot-id=N
```

**always** returns the table at its current snapshot, regardless of
what N is. The query parameter is parsed (no 400 / 422 response) but
never propagated into the LoadTable materialise path.

Verified for both a valid snapshot id (one returned by an earlier
LoadTable) and a non-existent id. Same behavior in both cases.

**Why it matters — client compat:**
- PyIceberg `Table.scan(snapshot_id=N)` works **only because** PyIceberg
  loads the whole `metadata.snapshots[]` array on LoadTable and filters
  locally. This is robust to broken server-side pinning.
- Trino, DuckDB iceberg-ext, and most JVM-based readers rely on the
  REST `?snapshot-id` parameter for time travel (`FOR VERSION AS OF`).
  None of those work against duckicelake today.
- Spec compliance: the Iceberg REST OpenAPI spec lists `snapshot-id`
  as an officially supported query parameter. Silently ignoring it is
  a spec violation.

**Code path to investigate:** `server.py:1218–1226` does contain a
validation block that should set `metadata["current-snapshot-id"]` to
the override. The block isn't taking effect — either short-circuited
before the check or the result is discarded. Probably a small fix.

### `bug` `compat` — All 404 error envelopes use `NoSuchNamespaceException` regardless of resource type
`tests/clients/test_trino_read.py::test_trino_reads_*` (all xfail strict)

The proxy returns 404 with an Iceberg-spec-shaped error envelope, but
the `type` field is always `NoSuchNamespaceException`, regardless of
which resource is missing:

| Request | Expected `type` | Actual `type` |
|---|---|---|
| GET `/v1/{p}/namespaces/{n}/tables/{nope}` | `NoSuchTableException` | `NoSuchNamespaceException` |
| GET `/v1/{p}/namespaces/{n}/views/{nope}` | `NoSuchViewException` | `NoSuchNamespaceException` |
| GET `/v1/{p}/namespaces/{nope}/...` | `NoSuchNamespaceException` | `NoSuchNamespaceException` ✓ |

The first two are bugs. The third is correct (by accident).

**Why it matters — Trino blast radius:**
Trino's iceberg-rest connector calls the views endpoint *first* on
SELECT to disambiguate view-vs-table. On 404 with type
`NoSuchNamespaceException`, Trino concludes that the *namespace* doesn't
exist and bails immediately rather than falling back to the table
endpoint. Net effect: **Trino can list tables (uses the namespace tables
endpoint, separate code path) but cannot read or describe them.**

Verified:
- `SHOW TABLES FROM iceberg.{ns}` — works
- `SELECT * FROM iceberg.{ns}.t` — fails with "View does not exist"
- `DESCRIBE iceberg.{ns}.t` — fails with "View does not exist"
- `SHOW CREATE TABLE iceberg.{ns}.t` — fails with "View does not exist"

**Fix:** dispatch the correct exception type per resource — these are
all spec-defined exception types. About a dozen lines in `server.py`'s
not-found handlers.

**Adoption implication:** **duckicelake is currently unusable from
Trino for the common case.** The README claims compat with Trino; in
practice every meaningful query fails. This is one of the highest-
priority fixes — it's blocking a documented client.

There is also a separate inconsistency: many other 404 paths (e.g. the
namespace-CRUD missing-namespace ones in `negative/test_not_found.py`)
return the FastAPI default `{"detail": "Not Found"}` envelope, not the
Iceberg-spec `{"error": {...}}` envelope. Mixed bag — needs a sweep.

### `bug` — Format-version downgrade v3 → v2 silently accepted
`tests/commit_actions/test_format_upgrade.py::test_downgrade_v3_to_v2_rejected` (xfail strict)

Iceberg spec forbids format-version downgrade. The proxy accepts
`{action: upgrade-format-version, format-version: 2}` against a v3 table
with **200 OK** and updates its `duckicelake.format-version` sidecar
property to `"2"`. A subsequent LoadTable returns
`"format-version": 2`.

**Why it matters:** v3 tables can carry features (Puffin DV files, row
lineage, v3 primitive types) that have no v2 representation. Flipping
back to v2 leaves a corrupt table: v2-shape manifests for files that
were registered with v3 semantics, or v3 features whose metadata
suddenly has no spec carrier.

The action name on the wire is `upgrade-format-version`. Per spec, the
intent is monotonic. The fix is a guard in the dispatcher:
`if requested < current: reject 400`.

### `bug` — Sort-order fields leak across tables
`tests/commit_actions/test_sort_order.py::test_sort_order_leaks_fields_across_tables`

A LoadTable response for table B's sort-order includes fields written
by `add-sort-order` commits on **other** tables. Verified by:

1. Fresh PG state, fresh test stack.
2. Create namespace A, table A. Commit `add-sort-order(order-id=1,
   fields=[(source-id=1, asc)])` against A.
3. Create namespace B, table B (different `table_id`). Commit
   `add-sort-order(order-id=1, fields=[(source-id=1, desc)])` against B.
4. `LoadTable B` returns `sort-orders[1].fields` with **2 entries** —
   A's field + B's field.

A single in-test reproduction also shows the response sort-order
accumulating *six* fields after only *one* add-sort-order call when
prior tests in the session left state behind. Independently:

```
"order-id": 1,
"fields": [
    {asc, source-id 2, nulls-last},         # ← leak from a prior test
    {desc, source-id 2, nulls-first},       # actual fields this test sent
    {asc, source-id 1, nulls-last},         # ← leak
    {desc, source-id 2, nulls-first},       # duplicate
    {desc, source-id 2, nulls-first},       # duplicate
    {desc, source-id 2, nulls-first}        # duplicate
]
```

Root cause likely in `catalog.py`'s sort-order read path:
`SELECT ... FROM ducklake_sort_info JOIN ducklake_sort_expression ...`
probably missing a `WHERE table_id = ?` filter (or has a broken JOIN).
Duplicates suggest a cross-product without a uniqueness clause.

**Why it matters:**
- Severe correctness bug. Sort-order metadata is supposed to be
  table-scoped; cross-table leakage means catalog state isn't tenant-
  isolated even within one DuckLake.
- Pushdown / sort-aware optimizers in Spark / Trino / DuckDB receive
  bogus sort info — could lead to wrong results if a reader trusts the
  declared sort order for skip-merging.
- Suggests the same class of bug may exist for any other sidecar /
  ducklake_* table query that returns lists.

### `bug` `compat` — Proxy doesn't accept the spec-current `add-spec` action name
`tests/commit_actions/test_partition_spec_changes.py::test_pyiceberg_update_spec_uses_add_spec_name` (xfail strict)

PyIceberg 0.11 issues `add-spec` as the commit-table action name when
evolving partition specs. The proxy rejects with:

```
NotImplementedException: Unknown commit update: add-spec
```

The older name `add-partition-spec` works — verified by direct REST with
identity / year / month / day / hour / bucket[N] / truncate[N] / multi-
field specs. README's commit-actions table uses the old name and shows
all transforms supported. They ARE supported in proxy logic — just
unreachable via PyIceberg's stock API.

**Why it matters:** every PyIceberg user trying to partition or evolve
a spec hits this. The workaround is constructing the commit-table body
by hand and POSTing through `httpx` — not realistic for end users.
Similarly affects Trino + Spark depending on which action name their
Iceberg-REST clients send.

**Suggested fix:** accept both `add-spec` and `add-partition-spec`
(and similarly `add-sort-order` / `add-sort` if applicable) in
`server.py`'s commit action dispatcher. Aliases the rename in
flight.

### `bug` — `rename-column` commit action is silently dropped
`tests/commit_actions/test_schema_changes.py::test_rename_column` (xfail strict)

PyIceberg `update_schema().rename_column("v", "value")` issues a
commit-table with the rename update. The proxy returns 200. A fresh
LoadTable still shows the old field name (`v`, not `value`).

Iceberg-spec allows rename freely (field-id stays stable). The proxy
either doesn't translate the rename into a DuckLake `ALTER TABLE …
RENAME COLUMN`, or DuckLake's ALTER doesn't propagate to the
materialised schema doc.

**Why it matters:** any tooling that drives off Iceberg field names
(BI tools, data catalogs, dbt) breaks silently on rename. Users see no
error, just that the rename "didn't take." Worst kind of bug.

### `bug` — `int → long` type promotion returns 501
`tests/commit_actions/test_schema_changes.py::test_promote_int_to_long` (xfail strict)

PyIceberg `update_schema().update_column("id", LongType())` hits the
proxy and returns:

```
NotImplementedException: Type change for column 'id' not supported: int → long
```

Iceberg spec explicitly allows this widening (and several others:
`float → double`, `decimal(p, s) → decimal(p', s)` with `p' > p`).

**Why it matters:** spec compliance gap. Tables started small and
later widened — a common evolution path — can't be done in-place.
Workaround is the manual "create new, copy data, swap" dance.



### `behavior` — PyIceberg `overwrite()` lands as `summary.operation=delete`
`tests/commit_actions/test_add_snapshot_overwrite.py::test_overwrite_advances_snapshot`

PyIceberg's `table.overwrite(rows)` decomposes into a
`delete-by-predicate` followed by an `append`. The proxy reports the
last DuckLake snapshot's `summary.operation` based on its
`ducklake_snapshot_changes.changes_made` text, which for the final
sub-commit ends up labeled `delete`.

Observed snapshot (post-overwrite):
```
operation=delete, added-data-files=1, added-records=1,
                  total-data-files=1, total-records=1
```

So row state is correct (1 file, 1 record after replacing the prior 3),
but a reader inspecting `summary.operation` to reason about history
sees `delete`. The Iceberg spec lists `overwrite` as the right tag.

**Why it matters:**
- Time-travel UIs that visualise history (e.g. Nessie-style) mis-label
  user-overwrite actions as deletes.
- Anything that drives behavior off `operation` (compaction policy,
  retention, change-data-feed) sees a different action than the user
  performed.
- The README's commit-actions table claims `add-snapshot
  (append/overwrite/replace/delete)` maps to DuckLake operations
  faithfully; this is the first cell that doesn't.

Probably fixable in `catalog.py`'s `tables_touched_by_snapshot` /
materialise summary path: produce `overwrite` when the snapshot
contains *both* added data files and tombstones, `delete` only when
it's tombstones-only. Untested whether DuckLake retains the
"replace-in-place" hint.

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

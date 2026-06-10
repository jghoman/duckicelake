# duckicelake integration suite

End-to-end Iceberg-spec test suite for the duckicelake REST catalog
proxy, running against a real Postgres + MinIO + Trino stack and a
reference Iceberg REST catalog (`tabulario/iceberg-rest`) for
differential attribution.

## Results

### Suite shape

| | Count |
|---|---:|
| Tests passing | 199 |
| Tests xfail (pinned findings) | 37 |
| Tests skipped (gated profile / deferred) | 14 |
| Total | 250 |
| Full-suite runtime on a fresh stack | ~53s |

### Bug counts

| Category | Count |
|---|---:|
| Baseline-confirmed duckicelake bugs (🟢) | 11 |
| Direct-probe confirmed bugs (no baseline equivalent) | 3 |
| Transitive on a primary bug | 2 |
| Iceberg-ecosystem behavior, not a duckicelake bug (⚪) | 2 |
| Deferred attribution (🟡) | 1 |
| Doc corrections to `summary.md` | 1 |
| Positive validations (suspected bugs that don't reproduce) | 4 |

---

## 🟢 Baseline-confirmed duckicelake bugs

These were checked against `tabulario/iceberg-rest`: same scenario
passes against the reference impl, fails against duckicelake.

### 1. 404 error envelope uses wrong `type` field
**Path:** `tests/negative/test_error_envelopes.py`, `tests/differential/test_finding_attribution.py::test_404_envelope_attribution`

Every 404 response from the proxy carries `error.type =
NoSuchNamespaceException` regardless of the missing resource. Spec
mandates `NoSuchTableException` for missing tables and
`NoSuchViewException` for missing views. Baseline returns the correct
type per resource.

**Blast radius:** Trino's iceberg-rest connector calls the view
endpoint first on SELECT; on `NoSuchNamespaceException` it concludes
the namespace doesn't exist and bails. Net effect: **Trino can list
tables but cannot SELECT, DESCRIBE, or SHOW CREATE TABLE.**

### 2. PyIceberg `overwrite()` reports `summary.operation = delete`
**Path:** `tests/commit_actions/test_add_snapshot_overwrite.py`, `tests/differential/test_finding_attribution.py::test_pyiceberg_overwrite_operation_attribution`

`table.overwrite(rows)` decomposes into delete + append client-side.
duckicelake reports `operation=delete` on the resulting snapshot;
baseline reports `operation=append`. Row data is correct in both
cases; only the summary tag is wrong. Affects CDF, retention policy,
history visualisation tools that drive off `operation`.

### 3. `FixedType(N)` collapses to `binary`
**Path:** `tests/iceberg_types/test_primitive_roundtrip.py::test_fixed_16`, `tests/differential/test_finding_attribution.py::test_fixed_type_attribution`

Schema with `{"type": "fixed[16]"}` is stored as variable-length
`BLOB` in DuckLake. LoadTable returns `{"type": "binary"}`. Baseline
preserves `fixed[16]`. Affects fixed-length hash columns (UUIDs,
SHA-1, SHA-256).

### 4. Nested types serialise as bare strings
**Path:** `tests/iceberg_types/test_nested.py::*` (5 tests), `tests/differential/test_nested_roundtrip_on_baseline.py`, `tests/differential/test_finding_attribution.py::test_nested_type_serialization_attribution`

Schema field with nested type comes back as:
```json
{"id": 1, "name": "tags", "required": false, "type": "list"}
```
Spec-correct:
```json
{"id": 1, "name": "tags", "required": false,
 "type": {"type": "list", "element-id": 2, "element": "int", "element-required": false}}
```
PyIceberg's Pydantic validator rejects every LoadTable for a table
with any nested column. **Nested types are completely unusable
end-to-end.** Baseline round-trips list-of-int, list-of-string,
struct, and map cleanly.

### 5. `int → long` type promotion returns 501
**Path:** `tests/commit_actions/test_schema_changes.py::test_promote_int_to_long`, `tests/differential/test_finding_attribution.py::test_int_long_promotion_attribution`

Spec-allowed widening rejected with `NotImplementedException`.
Baseline applies it cleanly.

### 6. `rename-column` action silently dropped
**Path:** `tests/commit_actions/test_schema_changes.py::test_rename_column`, `tests/differential/test_finding_attribution.py::test_rename_column_attribution`

Proxy returns 200 to `rename-column`; fresh LoadTable still shows the
old name. Baseline applies the rename and the new name appears in the
schema.

### 7. Sort-order fields leak across tables
**Path:** `tests/commit_actions/test_sort_order.py::test_sort_order_leaks_fields_across_tables`, `tests/differential/test_remaining_attributions.py::test_sort_order_leak_attribution`

`add-sort-order` on table B returns a sort-order containing fields
from earlier writes on **other** tables. Repro:

1. Namespace A, table A — `add-sort-order(order-id=1, fields=[(source-id=1, asc)])`.
2. Namespace B, table B (different `table_id`) — `add-sort-order(order-id=1, fields=[(source-id=1, desc)])`.
3. LoadTable B → `sort-orders[1].fields` has 2 entries: A's + B's.

Likely a missing `WHERE table_id = ?` on the sort-info read path in
`catalog.py`. Spec mandates per-table scoping; baseline scopes
correctly (1 field).

### 8. Spec-current `add-spec` action name unrecognised
**Path:** `tests/commit_actions/test_partition_spec_changes.py::test_pyiceberg_update_spec_uses_add_spec_name`, `tests/differential/test_remaining_attributions.py::test_add_spec_action_name_attribution`

PyIceberg 0.11 issues `add-spec` for partition spec evolution; proxy
rejects with `NotImplementedException: Unknown commit update:
add-spec`. The older name `add-partition-spec` works (verified for
identity / year / month / day / hour / bucket[N] / truncate[N] /
multi-field). Baseline accepts `add-spec`. **All PyIceberg partition
evolution silently fails.**

### 9. `day` partition transform writes fail
**Path:** `tests/partitioning/test_write_through_old_action.py::test_day_write_via_old_action_name`

Writing to a day-partitioned table fails with `Invalid partition
value`. Confirmed independent of the `add-spec` finding — exists even
through the proxy-accepted `add-partition-spec` action name.

### 10. `bucket` partition transform writes fail
**Path:** `tests/partitioning/test_write_through_old_action.py::test_bucket_write_via_old_action_name`

Same shape as #9 — independent transform-handling bug. `identity` and
`truncate[N]` work; `day` and `bucket[N]` don't.

### 11. Pydantic 422 responses use FastAPI envelope
**Path:** `tests/negative/test_error_envelopes.py::test_missing_required_field_envelope`

Missing-required-field requests return FastAPI's
`{"detail": [...]}` envelope instead of the Iceberg-spec
`{"error": {message, type, code}}` envelope. Other 4xx/5xx paths
(404, 409, 501) use the spec envelope correctly. Spec-conformant
clients parse `error.type`; the bare `detail` shape is unparseable.

---

## Direct-probe confirmed bugs (no baseline applies)

### 12. `admin/compact` strips `s3://` scheme from rewritten file paths
**Path:** `tests/surface/test_admin.py::test_compact_then_scan_finds_files`

After `ducklake_merge_adjacent_files` runs, rewritten files are
recorded with `file_path = lakehouse/data/<ns>/<t>/data/...parquet`
(no scheme). Pre-compact appends use `s3://lakehouse/...` correctly.
PyArrow's filesystem dispatch routes the schemeless path to the local
filesystem; scans fail with `FileNotFoundError`. README claims compact
is cron-safe. Baseline has no equivalent endpoint.

### 13. v3 → v2 format-version downgrade silently accepted
**Path:** `tests/commit_actions/test_format_upgrade.py::test_downgrade_v3_to_v2_rejected`

Spec forbids monotonic-decrease of format-version. Proxy accepts
`{action: upgrade-format-version, format-version: 2}` against a v3
table with 200 OK. Baseline doesn't support v3 in its default config
so a differential isn't possible today; the direct probe is
conclusive. Risk: v3-only features (Puffin DV, row lineage) on a
table whose declared format-version is now 2.

### 14. CreateTableRequest silently drops `partition-spec`, `write-order`, `stage-create`
**Path:** `tests/negative/test_create_drops_fields.py`

`POST .../tables` body fields beyond `name` and `schema` are dropped
by the proxy without a 4xx. `stage-create: true` returns 501 (handled
correctly). `partition-spec` and `write-order` accept and silently
discard. Note: `properties` IS persisted correctly (refutes
summary.md claim).

---

## Transitive findings

| Finding | Root | Test |
|---|---|---|
| Trino can't SELECT / DESCRIBE / SHOW CREATE TABLE | #1 (404 envelope type) | `tests/clients/test_trino_read.py` |
| PyIceberg `update_spec()` can't evolve partition spec | #8 (add-spec rejected) | `tests/commit_actions/test_partition_spec_changes.py::test_pyiceberg_update_spec_uses_add_spec_name` |

---

## ⚪ Ecosystem behavior (not duckicelake bugs)

### 15. `?snapshot-id=N` query parameter ignored
**Path:** `tests/time_travel/test_snapshot_pin.py::test_load_at_first_data_snapshot`, `tests/differential/test_finding_attribution.py::test_snapshot_id_pin_attribution`

**Both** duckicelake and `tabulario/iceberg-rest` return the current
snapshot regardless of the value passed. Spec permits the server to
ignore the hint; clients filter the inline `metadata.snapshots[]`
client-side (which is what PyIceberg's `Table.scan(snapshot_id=N)`
does). Pinned as a regression in case duckicelake later goes out of
its way to implement it.

### 16. PyIceberg `UUIDType` write quirk
**Path:** `tests/iceberg_types/test_primitive_roundtrip.py::test_uuid`, `tests/differential/test_remaining_attributions.py::test_uuid_type_attribution`

Original failure (`TypeError: object of type 'UUID' has no len()`)
does NOT reproduce in the minimal differential case. Likely a
PyIceberg-side quirk with mixed-input lists or a transient. Pin held
on the original test; differential skips.

---

## 🟡 Deferred

### 17. v3 → v2 downgrade differential
Baseline (`tabulario/iceberg-rest`) doesn't accept format-version 3
in its default configuration, so differential comparison of the
downgrade behavior isn't currently possible. The duckicelake bug (#13)
is confirmed via direct probe.

---

## ✅ Positive validations

Findings asserted via direct test that the suspected behavior does
NOT in fact reproduce:

| Behavior | Evidence |
|---|---|
| `properties` on `CreateTableRequest` are persisted | `tests/negative/test_create_drops_fields.py::test_create_with_properties_persists_to_sidecar` |
| `truncate[N]` partition transform works | `tests/partitioning/test_write_through_old_action.py::test_truncate_write_via_old_action_name` |
| Compact preserves LoadTable + advances `current-snapshot-id` | `tests/surface/test_admin.py::test_compact_idempotent_after_writes`, `test_compact_advances_snapshot` |
| `?purgeRequested=true` actually deletes S3 objects | `tests/surface/test_tables_crud.py::test_drop_table_with_purge_clears_s3` |
| Read-only branches: scan via branch's snapshot id returns pinned rows | `tests/commit_actions/test_refs_branches.py::test_read_only_branch_scan_returns_pinned_data` |
| Nested types round-trip end-to-end on baseline | `tests/differential/test_nested_roundtrip_on_baseline.py` (confirms the bug is in serialisation, not deeper) |
| Bounds encoding is spec-correct for int / long / float / double / string / date / timestamp | `tests/bounds/test_lower_upper_encoding.py` (7 tests, all pass) |

---

## Documented behaviors and clarifications

Not bugs, but adoption-relevant facts that should be in the duckicelake
README:

| Fact | Test |
|---|---|
| `CREATE TABLE` emits a schema-only snapshot (`added-data-files=0`); a fresh table has `current_snapshot()` set, not None | `tests/surface/test_smoke.py::test_create_append_scan_roundtrip` |
| DuckLake snapshot-id counter is global to the PG database, not per-table | same |
| PyIceberg config: `uri` is proxy base URL, prefix discovered via `/v1/config?warehouse=...` | `tests/_lib/clients.py::pyiceberg_catalog` |
| DuckDB iceberg-ext ATTACH: warehouse name as first arg, `ENDPOINT 'http://...'` separately | `tests/_lib/clients.py::duckdb_iceberg_conn` |
| `/v1/oauth/tokens` returns 501 (not 404) when no clients are configured | `tests/conftest.py::oauth_token` |
| `DuckLake-direct` writers must `ATTACH (... DATA_INLINING_ROW_LIMIT 0)` or small INSERTs are invisible to Iceberg until DuckLake flushes them | `tests/write_surfaces/test_ducklake_direct.py::test_ducklake_direct_small_insert_inlining_sharp_edge` |
| PyIceberg sends `assert-ref-snapshot-id` precondition; concurrent appends must retry on `CommitFailedException` | `tests/concurrency/test_concurrent_writes.py::test_concurrent_appends_to_same_table_serialize_via_retry` |
| Vended STS creds are currently always write-capable regardless of caller scope | `tests/sts/test_vended_credentials.py::test_vended_creds_currently_always_write_capable` |

---

## Cross-cutting: two compatibility axes

duckicelake faces two independent spec-compatibility axes. The
PyIceberg shim addresses one; the other is unmitigated.

| Axis | What evolves | duckicelake's posture |
|---|---|---|
| File format (v2 → v3) | Avro shape, Puffin DV, row lineage, v3 primitive types | Actively tracked via `src/duckicelake/pyiceberg_v3.py` monkey-patch shim |
| REST API surface | Action names, request body shapes, error envelopes | **Unmitigated.** Implements names from an older snapshot of the Iceberg REST OpenAPI spec (e.g. `add-partition-spec` but not `add-spec`) |

The `pyiceberg == 0.11.*` pin in `runner/pyproject.toml` is doing
double duty — protecting against both axes — even though only the
file-format axis is documented in summary.md.

Minimum-cost mitigation for axis 2: server-side action-name aliasing
in `server.py`'s commit-table dispatcher (~10 LoC).

---

## Stack

| Service | Image | Role |
|---|---|---|
| `pg` | `postgres:17-alpine` | DuckLake metastore |
| `minio` | `minio/minio` | S3 backend |
| `minio-init` | `minio/mc` | One-shot bucket creation |
| `proxy-init` | built from `docker/proxy.Dockerfile` | One-shot: `python -m duckicelake.bootstrap` |
| `proxy` | same image | duckicelake under test |
| `baseline-rest` | `tabulario/iceberg-rest:latest` | Reference Iceberg REST catalog for differential attribution |
| `trino` | `trinodb/trino:latest` | Iceberg-REST consumer |
| `runner` | built from `docker/runner.Dockerfile` | pytest + PyIceberg + DuckDB + Trino DBAPI |

No pixi. All Python managed by `uv` inside containers.

---

## Running

Prereqs: Docker + Docker Compose v2 + `just`. No host Python.

```sh
just build           # build proxy + runner images
just up              # bring up the stack, wait for /readyz
just test            # run the full suite
just down            # stop, keep volumes
just nuke            # stop + wipe volumes
```

Targeted runs:

```sh
just test surface/test_namespaces.py       # one file
just test -k load_table                    # by keyword
just test-mark v3                          # by marker
just test-mark regression                  # regression pins only
just shell                                 # poke around in the runner
just psql                                  # psql into pg
just trino-cli                             # trino CLI
```

Compose profiles:

| Profile | Effect |
|---|---|
| (default) | Single-worker proxy, auth off |
| `auth` | Enables `DUCKICELAKE_REQUIRE_AUTH=1`; required for the 9 `auth/` tests |
| `concurrency` | Runs proxy with `--workers 4`; required for cross-worker cache tests |

---

## Test inventory

| Suite | Tests | Notes |
|---|---:|---|
| `surface/` | 36 | Every REST endpoint, OpenAPI advertisement |
| `negative/` | 33 | 404/409/422/501 surfaces + error envelope audit |
| `commit_actions/` | 52 | Every row of the README's commit-actions table |
| `clients/` | 14 | PyIceberg, DuckDB iceberg-ext, Trino read-paths |
| `iceberg_types/` | 22 | Every primitive type + nested (struct/list/map) |
| `bounds/` | 7 | Hex-level binary encoding per spec |
| `time_travel/` | 9 | snapshot-id, tag, branch pinning |
| `partitioning/` | 17 | All transforms + pushdown + writes via old action name |
| `deletes/` | 6 | Delete visibility through PyIceberg |
| `differential/` | 18 | Baseline attribution for each finding |
| `write_surfaces/` | 4 | REST vs DuckLake-direct, inlining sharp edge |
| `concurrency/` | 4 | Concurrent reads/writes, retry-on-conflict |
| `observability/` | 10 | `/metrics`, `/healthz`, `/readyz`, OpenAPI |
| `sts/` | 6 | Vended credentials, session policy |
| `auth/` | 9 | OAuth2 + JWT (gated on `PROFILE=auth`) |
| `regressions/` | 6 | Named findings from `summary.md` |

---

## Layout

```
integration/
├── docker-compose.yml
├── justfile
├── docker/
│   ├── proxy.Dockerfile
│   ├── runner.Dockerfile
│   ├── minio-bootstrap.sh
│   └── trino/                      # coordinator + iceberg catalog config
├── runner/
│   └── pyproject.toml              # uv-managed Python deps
└── tests/
    ├── pytest.ini
    ├── conftest.py                 # session fixtures, oauth_token, namespace factory
    ├── _lib/                       # shared helpers
    │   ├── clients.py              # PyIceberg / DuckDB / Trino / baseline factories
    │   ├── factories.py            # schema + arrow row builders
    │   └── state.py                # random namespace, S3/PG admin, purge
    ├── surface/                    # REST endpoint coverage
    ├── negative/                   # 4xx/5xx surface + error envelope audit
    ├── commit_actions/             # one file per commit action
    ├── clients/                    # per-client read-paths
    ├── iceberg_types/              # primitive + nested type round-trip
    ├── bounds/                     # hex-level encoding
    ├── time_travel/                # snapshot-id, tag, branch pin
    ├── partitioning/               # transforms + pushdown + writes
    ├── deletes/                    # delete visibility
    ├── differential/               # baseline attribution
    ├── write_surfaces/             # REST vs DuckLake-direct
    ├── concurrency/                # concurrent reads/writes
    ├── observability/              # /metrics, /healthz, /readyz
    ├── sts/                        # vended credentials
    ├── auth/                       # OAuth2 + JWT (gated)
    └── regressions/                # named findings from summary.md
```

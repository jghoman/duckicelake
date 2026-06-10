# Integration test plan

Persisted plan for the `integration/` suite. The branch this lives on is
called `torture_test`; the suite itself is not.

## Goals

Cover every Iceberg-spec aspect of the duckicelake REST surface (read +
write) end-to-end through real clients, against a real Postgres + MinIO,
in a reproducible Docker stack. Find regressions before users do.

## Out of scope

- Spark client (deferred — Trino covers most of the same ground; Spark
  4.0 v3 testing can come later).
- Chaos / fault injection (Toxiproxy, mid-commit kills). Defer until the
  functional surface is solid.
- Sustained load / perf (k6, locust). Same reason.
- Multi-platform CI matrix. `linux/amd64` first, add others on demand.

## Stack

| Service | Image | Role |
|---|---|---|
| `pg` | `postgres:17-alpine` | DuckLake metastore. `POSTGRES_HOST_AUTH_METHOD=trust` (no password — DuckLake DSN omits one). |
| `minio` | `minio/minio` | S3 backend. |
| `minio-init` | `minio/mc` | One-shot: waits for MinIO, creates bucket. |
| `proxy-init` | `proxy` image | One-shot: runs `python -m duckicelake.bootstrap`. Depends on pg + minio-init. |
| `proxy` | built from `docker/proxy.Dockerfile` | duckicelake under test. Depends on `proxy-init` completing. |
| `trino` | `trinodb/trino:latest` | Iceberg REST connector pointed at `proxy`. |
| `runner` | built from `docker/runner.Dockerfile` | Holds test code + deps. `tail -f /dev/null` entrypoint; tests via `docker compose exec runner pytest`. |

No pixi. Python deps inside containers managed by `uv` with a lockfile
in `integration/runner/`.

Networks: single `iceberg_net` bridge. Volumes: `pg_data`, `minio_data`,
`runner_cache`.

## Toolchain decisions

| Decision | Choice |
|---|---|
| Python package manager (containers) | `uv` |
| Test framework | `pytest` |
| Test parallelism | `pytest-xdist` for read-only suites; serial for state-mutating ones (module-scoped lock fixture) |
| Trino version | `trinodb/trino:latest` initially, pin once compat is known |
| Multi-worker proxy in CI | compose profile `concurrency` runs `--workers 4`; default is `--workers 1` |
| OAuth in tests | enabled by default via the `auth` profile; smoke + Phase 0 leave it off to keep wiring simple |
| Fixture isolation | per-test ephemeral namespace via conftest factory; teardown by `DROP TABLE ... ?purgeRequested=true` then drop namespace |
| pytest markers | `v3`, `concurrency`, `regression`, `client_pyiceberg` / `client_duckdb` / `client_trino`, `slow`, `auth` |
| PyIceberg pin | `==0.11.*` (per `summary.md` — the v3 shim monkey-patches private symbols) |

## Layout

```
integration/
├── justfile
├── docker-compose.yml
├── .env.example
├── README.md
├── PLAN.md
├── docker/
│   ├── proxy.Dockerfile
│   ├── runner.Dockerfile
│   ├── minio-bootstrap.sh
│   └── trino/
│       ├── config.properties
│       ├── jvm.config
│       ├── node.properties
│       └── catalog/iceberg.properties
├── runner/
│   ├── pyproject.toml
│   └── README.md
└── tests/
    ├── pytest.ini
    ├── conftest.py
    ├── _lib/
    │   ├── __init__.py
    │   ├── clients.py        # PyIceberg / DuckDB / Trino factories
    │   └── state.py          # namespace factory, teardown, S3 admin
    ├── surface/              # REST endpoint coverage
    ├── commit_actions/       # one file per commit action
    ├── clients/              # per-client round-trips
    ├── write_surfaces/       # REST vs DuckLake-direct, dual-write, inlining
    ├── types/                # primitive + nested + v3 type matrix
    ├── partitioning/         # transforms + pruning + evolution
    ├── time_travel/
    ├── deletes/              # v2 pos + v2 eq + v3 Puffin DV
    ├── bounds/               # hex-level encoding + count fields
    ├── auth/
    ├── sts/
    ├── observability/
    ├── negative/             # 501/409/404/401/403/400
    ├── concurrency/
    └── regressions/          # named findings from summary.md
```

## Phasing

| Phase | Scope | Ship gate |
|---|---|---|
| **0** | Stack + justfile + Dockerfiles + bootstrap + 1 smoke test | `just ci` green; smoke `CREATE → INSERT → LoadTable → SELECT` round-trips through PyIceberg |
| **1** | `surface/` + `negative/` | every endpoint exercised + 4xx/5xx error shapes |
| **2** | `commit_actions/` + `clients/` | every row of README's commit-actions table tested through at least one client |
| **3** | `types/` + `partitioning/` + `time_travel/` + `deletes/` + `bounds/` | type matrix complete; partition pushdown verified end-to-end |
| **4** | `auth/` + `sts/` + `observability/` | security paths + ops endpoints |
| **5** | `write_surfaces/` + `concurrency/` + `regressions/` | hybrid-write + race conditions + named bugs |

Each phase ships under its own commit; commits require explicit
approval.

## Coverage matrix (target counts)

| Area | Tests (est.) |
|---|---:|
| surface | ~40 |
| commit_actions | ~25 |
| clients | ~24 |
| write_surfaces | ~12 |
| types | ~30 |
| partitioning | ~20 |
| time_travel | ~6 |
| deletes | ~10 |
| bounds | ~20 |
| auth | ~15 |
| sts | ~8 |
| observability | ~6 |
| negative | ~25 |
| concurrency | ~12 |
| regressions | ~6 |
| **Total** | **~260** |

## Justfile recipes

| Recipe | What it does |
|---|---|
| `just build` | Build proxy + runner images |
| `just up` | Bring up pg + minio + minio-init + proxy-init + proxy + trino + runner; wait for `/readyz` |
| `just down` | Stop containers, keep volumes |
| `just nuke` | Stop + wipe volumes (fresh state) |
| `just logs SERVICE` | `docker compose logs -f <svc>` |
| `just shell` | Exec into runner |
| `just psql` | Exec psql into pg |
| `just mc` | Exec `mc` into minio-init |
| `just trino-cli` | Trino CLI into trino |
| `just test [ARGS]` | Run full suite, or pass `ARGS` to pytest |
| `just test-file PATH` | Run a specific file |
| `just test-mark MARK` | `pytest -m MARK` |
| `just rerun` | `pytest --lf` |
| `just coverage` | `pytest --cov`, HTML report into `reports/` |
| `just lint` | ruff + mypy on `tests/` |
| `just ci` | `nuke && build && up && test && down` |

## Conventions

- Every test file declares the relevant pytest marker at module level.
- Test factories return clean state; teardown is automatic via fixtures.
- Hex-level byte assertions for Iceberg-spec encoding live in
  `tests/bounds/` with explicit per-type cases.
- Known-incompatible (client, format-version) cells use `xfail` with a
  reason linking the upstream issue, not `skip`.
- Negative tests assert the exact status code + the `error.message`
  field; the proxy's error envelope shape is part of the spec contract.
- **Never assert on absolute snapshot-id values.** The DuckLake
  snapshot-id counter is global to the PG database, not scoped per
  table or per namespace; the value at any point depends on every
  prior test that ever ran against the same PG. Always use relative
  comparisons (captured pre-state vs. post-state, or `!=` between two
  values from the same test). The `nuke` recipe wipes PG between full
  CI runs; individual test runs cannot assume any specific starting
  value.

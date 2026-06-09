# integration/

End-to-end Iceberg-spec test suite for duckicelake. Runs the proxy plus
Postgres, MinIO, and Trino in a Docker stack; tests live in a separate
runner container.

Coverage plan: see [PLAN.md](PLAN.md).

## Prerequisites

- Docker + Docker Compose v2 (`docker compose`, not `docker-compose`).
- `just` (https://github.com/casey/just).

No host-side Python, no pixi.

## First run

```sh
just build           # build proxy + runner images
just up              # bring up the stack, wait for /readyz
just test            # run the full suite inside the runner
```

When you're done:

```sh
just down            # stop, keep state
just nuke            # stop + wipe volumes
```

## Targeted runs

```sh
just test surface/test_namespaces.py           # one file
just test -k load_table                        # by keyword
just test-mark v3                              # by marker
just shell                                     # poke around inside the runner
just psql                                      # psql into pg
just trino-cli                                 # trino CLI
just logs proxy                                # tail proxy logs
```

## Layout

| Path | Purpose |
|---|---|
| `docker-compose.yml` | Service definitions for pg, minio, proxy, trino, runner. |
| `docker/` | Dockerfiles + per-service config. |
| `runner/pyproject.toml` | Python deps for the test runner. Locked with `uv lock`. |
| `tests/` | The suite itself. Phases per [PLAN.md](PLAN.md). |
| `tests/_lib/` | Shared fixtures, client factories, type matrices. |

## Compose profiles

| Profile | Effect |
|---|---|
| (default) | Single-worker proxy, OAuth off. Fast spin-up; matches what most tests need. |
| `auth` | Enables `DUCKICELAKE_REQUIRE_AUTH=1` and a configured client. `auth/` and `sts/` suites depend on this. |
| `concurrency` | Runs the proxy with `--workers 4`. The `concurrency/` suite depends on this. |

`just up`, `just test` etc. pass profiles through with `PROFILE=foo`:

```sh
PROFILE=auth just up
PROFILE=concurrency just test concurrency/
```

## Notes on environment

- Postgres uses `POSTGRES_HOST_AUTH_METHOD=trust`. DuckLake's connection
  string doesn't carry a password, and a test container is the only
  thing that should be reaching this DB.
- MinIO root creds are `minioadmin:minioadmin`. The proxy uses them
  directly in the default profile; the `sts` profile exercises real
  AssumeRole.
- The proxy's `metadata/*` writes go to bucket `lakehouse` under
  `data/<ns>/<table>/`.
- Trino's iceberg connector points at `http://proxy:8181/v1/lake` and
  talks to MinIO directly for data file reads.

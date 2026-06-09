# Runner image: test harness. Holds pytest + Iceberg clients + glue.
#
# Tests live on the host under integration/tests/ and are bind-mounted
# in at runtime so iteration doesn't require image rebuilds. The image
# itself only carries Python + pinned deps.
#
# DuckDB extensions are pre-INSTALLED here too — the runner connects to
# Iceberg + httpfs against MinIO independently of the proxy.

FROM python:3.12-slim AS base

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    UV_SYSTEM_PYTHON=1

RUN apt-get update && apt-get install -y --no-install-recommends \
        curl ca-certificates \
    && rm -rf /var/lib/apt/lists/*

COPY --from=ghcr.io/astral-sh/uv:latest /uv /uvx /usr/local/bin/

WORKDIR /opt/runner

# Dep manifest. Lock with `uv lock` and check uv.lock in once Phase 0
# stabilises; for now we install from the manifest directly so first
# build doesn't require a lockfile to exist.
COPY runner/pyproject.toml ./
RUN uv pip install --no-cache .

RUN python -c "import duckdb; c = duckdb.connect(); \
        c.execute('INSTALL ducklake'); \
        c.execute('INSTALL iceberg'); \
        c.execute('INSTALL httpfs'); \
        c.execute('INSTALL spatial');"

WORKDIR /tests

CMD ["tail", "-f", "/dev/null"]

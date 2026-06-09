# Proxy image: duckicelake under test.
#
# Built from the repo root. Bakes the source + deps into the image. No
# bind mount at runtime — change source, `just build` to roll forward.
#
# DuckDB extensions (ducklake, iceberg, httpfs, spatial) are pre-INSTALLED
# at build time so the proxy doesn't need extension-CDN access on first
# query, and the build hash captures which extension versions are in use.

FROM python:3.12-slim AS base

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    UV_SYSTEM_PYTHON=1

RUN apt-get update && apt-get install -y --no-install-recommends \
        build-essential curl ca-certificates \
    && rm -rf /var/lib/apt/lists/*

COPY --from=ghcr.io/astral-sh/uv:latest /uv /uvx /usr/local/bin/

WORKDIR /app

# Deps. The duckicelake pyproject.toml under-declares; the canonical
# list is in pixi.toml. We install the union here so the proxy behaves
# the same as the pixi-managed local dev environment.
RUN uv pip install --no-cache \
        "fastapi>=0.115,<1" \
        "uvicorn[standard]>=0.32,<1" \
        "pydantic>=2.9,<3" \
        "psycopg[binary]>=3.2,<4" \
        "psycopg-pool>=3.2,<4" \
        "duckdb>=1.4,<2" \
        "pyiceberg[pyarrow]==0.11.*" \
        "pyarrow>=18,<22" \
        "boto3>=1.35,<2" \
        "botocore>=1.35,<2" \
        "orjson>=3.10,<4" \
        "httpx>=0.27,<1" \
        "fastavro>=1.9,<2" \
        "pyjwt>=2.8,<3" \
        "python-multipart>=0.0.17,<1" \
        "prometheus-client>=0.20,<1" \
        "python-json-logger>=2.0,<4" \
        "defusedxml>=0.7,<1" \
        "pytz" \
        "rich>=13,<15"

# Pre-install DuckDB extensions so the first query doesn't fetch them
# from the network. Failure here means the build fails loudly instead
# of the first request silently stalling.
RUN python -c "import duckdb; c = duckdb.connect(); \
        c.execute('INSTALL ducklake'); \
        c.execute('INSTALL iceberg'); \
        c.execute('INSTALL httpfs'); \
        c.execute('INSTALL spatial');"

# Package source goes last so dep-install layers cache across edits.
COPY pyproject.toml ./
COPY src ./src
RUN uv pip install --no-cache --no-deps .

EXPOSE 8181

# Default CMD; compose overrides this with the full uvicorn invocation.
CMD ["uvicorn", "duckicelake.server:app", "--host", "0.0.0.0", "--port", "8181"]

"""Factory functions for the three Iceberg clients we exercise.

Conftest exposes session-scoped fixtures for each; helpers here construct
the underlying objects so other code paths (e.g. concurrency tests
spinning up parallel clients) can call them directly.
"""
from __future__ import annotations

import os
from typing import Any

import duckdb
import trino.dbapi
from pyiceberg.catalog import load_catalog
from pyiceberg.catalog.rest import RestCatalog


def _proxy_url() -> str:
    return os.environ["PROXY_URL"]


def _catalog_name() -> str:
    return os.environ["CATALOG_NAME"]


def baseline_pyiceberg_catalog() -> RestCatalog:
    """PyIceberg catalog pointed at the tabular reference REST server.

    Used for differential testing: when a finding against duckicelake
    needs sanity-checking, exercise the same flow against the reference
    impl and see if it behaves the same way."""
    return load_catalog(
        "baseline",
        uri=os.environ["BASELINE_URL"],
        warehouse=os.environ["BASELINE_WAREHOUSE"],
        **{
            "s3.endpoint": os.environ["MINIO_ENDPOINT"],
            "s3.access-key-id": os.environ["MINIO_ACCESS_KEY"],
            "s3.secret-access-key": os.environ["MINIO_SECRET_KEY"],
            "s3.region": "us-east-1",
            "s3.path-style-access": "true",
        },
    )


def pyiceberg_catalog(*, token: str | None = None) -> RestCatalog:
    """Construct a PyIceberg `RestCatalog` against the in-stack proxy.

    `uri` is the proxy's base URL; PyIceberg fetches `/v1/config` with
    `warehouse=...` to discover the prefix (which the proxy returns as
    its catalog name).

    `token` is the bearer JWT for the auth profile. Default profile
    leaves auth off, so token is None.
    """
    props: dict[str, str] = {
        "uri": _proxy_url(),
        "warehouse": _catalog_name(),
        # The proxy returns S3 config in LoadTable; PyIceberg picks it
        # up automatically. These root creds are used for any path not
        # covered by vended-credentials.
        "s3.endpoint": os.environ["MINIO_ENDPOINT"],
        "s3.access-key-id": os.environ["MINIO_ACCESS_KEY"],
        "s3.secret-access-key": os.environ["MINIO_SECRET_KEY"],
        "s3.region": "us-east-1",
        "s3.path-style-access": "true",
    }
    if token is not None:
        props["token"] = token
    return load_catalog("duckicelake", **props)


def duckdb_iceberg_conn() -> duckdb.DuckDBPyConnection:
    """DuckDB connection wired to read Iceberg through the proxy.

    Per README, ATTACH must use `ACCESS_DELEGATION_MODE 'none'` so the
    extension uses our regular S3 secret rather than synthesising its
    own from the REST config map (which mis-handles `use_ssl` against
    MinIO).
    """
    con = duckdb.connect()
    con.execute("INSTALL iceberg; LOAD iceberg;")
    con.execute("INSTALL httpfs; LOAD httpfs;")
    endpoint = os.environ["MINIO_ENDPOINT"].split("://", 1)[1]
    con.execute(
        f"""
        CREATE OR REPLACE SECRET s3_root (
            TYPE S3,
            KEY_ID '{os.environ["MINIO_ACCESS_KEY"]}',
            SECRET '{os.environ["MINIO_SECRET_KEY"]}',
            REGION 'us-east-1',
            ENDPOINT '{endpoint}',
            USE_SSL false,
            URL_STYLE 'path'
        )
        """
    )
    con.execute(
        f"""
        ATTACH '{_catalog_name()}' AS lake (
            TYPE ICEBERG,
            ENDPOINT '{_proxy_url()}',
            AUTHORIZATION_TYPE 'none',
            ACCESS_DELEGATION_MODE 'none'
        )
        """
    )
    return con


def duckdb_ducklake_conn(*, disable_inlining: bool = False) -> duckdb.DuckDBPyConnection:
    """DuckDB connection ATTACHing the DuckLake catalog directly.

    Bypasses the proxy entirely — exercises the DuckLake-direct write
    surface from the hybrid-write model.

    `disable_inlining=False` by default so the inlining sharp edge from
    summary.md §6 is exercised. Pass `disable_inlining=True` to mirror
    the proxy's recommended ATTACH (`DATA_INLINING_ROW_LIMIT 0`) for
    happy-path round-trip tests.
    """
    con = duckdb.connect()
    con.execute("INSTALL ducklake; LOAD ducklake;")
    con.execute("INSTALL httpfs; LOAD httpfs;")
    endpoint = os.environ["MINIO_ENDPOINT"].split("://", 1)[1]
    con.execute(
        f"""
        CREATE OR REPLACE SECRET s3_root (
            TYPE S3,
            KEY_ID '{os.environ["MINIO_ACCESS_KEY"]}',
            SECRET '{os.environ["MINIO_SECRET_KEY"]}',
            REGION 'us-east-1',
            ENDPOINT '{endpoint}',
            USE_SSL false,
            URL_STYLE 'path'
        )
        """
    )
    dsn = (
        f"dbname={os.environ['PG_DATABASE']} host={os.environ['PG_HOST']} "
        f"port={os.environ['PG_PORT']} user={os.environ['PG_USER']}"
    )
    bucket = os.environ["MINIO_BUCKET"]
    data_path = f"s3://{bucket}/data/"
    inline_opt = ", DATA_INLINING_ROW_LIMIT 0" if disable_inlining else ""
    con.execute(
        f"""
        ATTACH 'ducklake:postgres:{dsn}' AS lake (
            DATA_PATH '{data_path}'{inline_opt}
        )
        """
    )
    con.execute("USE lake")
    return con


def trino_conn(*, schema: str | None = None) -> Any:
    """Trino DBAPI connection against the iceberg catalog."""
    return trino.dbapi.connect(
        host=os.environ["TRINO_HOST"],
        port=int(os.environ["TRINO_PORT"]),
        user="integration",
        catalog="iceberg",
        schema=schema,
    )

"""Session-wide fixtures for the integration suite.

Scopes:
- session: proxy_url, http_client, oauth_token (auth profile), s3, pg admin
- function: namespace (ephemeral name + teardown), per-client catalogs

Tests get the right slice via fixture composition. Do not import client
factories directly in tests — request the fixture.
"""
from __future__ import annotations

import os
from collections.abc import Iterator
from typing import Any

import httpx
import pytest

from _lib import clients, state


# --------------------------------------------------------------------------
# Session-scoped infrastructure
# --------------------------------------------------------------------------


@pytest.fixture(scope="session")
def proxy_url() -> str:
    return os.environ["PROXY_URL"]


@pytest.fixture(scope="session")
def baseline_url() -> str:
    return os.environ["BASELINE_URL"]


@pytest.fixture(scope="session")
def baseline_http() -> Iterator[httpx.Client]:
    """httpx client against the reference REST catalog. Baseline doesn't
    use a prefix — paths are `/v1/namespaces`, `/v1/namespaces/{ns}/tables`,
    etc. (no `/v1/{prefix}/...`)."""
    with httpx.Client(base_url=os.environ["BASELINE_URL"], timeout=30.0) as c:
        yield c


@pytest.fixture
def baseline_pyiceberg() -> Any:
    return clients.baseline_pyiceberg_catalog()


@pytest.fixture(scope="session")
def catalog_name() -> str:
    return os.environ["CATALOG_NAME"]


@pytest.fixture(scope="session")
def s3_bucket() -> str:
    return os.environ["MINIO_BUCKET"]


@pytest.fixture(scope="session")
def oauth_token(proxy_url: str) -> str | None:
    """Bearer token used by clients when the `auth` profile is enabled.

    Returns None when auth is off — tests that need a token must use
    `@pytest.mark.auth` and skip when this is None.
    """
    client_id = os.environ.get("OAUTH_CLIENT_ID")
    client_secret = os.environ.get("OAUTH_CLIENT_SECRET")
    if not client_id or not client_secret:
        return None
    r = httpx.post(
        f"{proxy_url}/v1/oauth/tokens",
        data={
            "grant_type": "client_credentials",
            "client_id": client_id,
            "client_secret": client_secret,
        },
        timeout=10.0,
    )
    # Proxy returns 501 when no clients are configured (auth off), and
    # 404 if the route is gated out. Either way, no token is available.
    if r.status_code in (404, 501):
        return None
    r.raise_for_status()
    return r.json()["access_token"]


@pytest.fixture(scope="session")
def http_client(proxy_url: str, oauth_token: str | None) -> Iterator[httpx.Client]:
    """Raw httpx client for direct REST tests. Carries the bearer token
    when one is configured. Per-test clients can override headers."""
    headers: dict[str, str] = {}
    if oauth_token:
        headers["Authorization"] = f"Bearer {oauth_token}"
    with httpx.Client(base_url=proxy_url, headers=headers, timeout=30.0) as c:
        yield c


# --------------------------------------------------------------------------
# Per-test isolation
# --------------------------------------------------------------------------


@pytest.fixture
def unique_name(
    http_client: httpx.Client,
    catalog_name: str,
    s3_bucket: str,
) -> Iterator[Any]:
    """Factory returning fresh random namespace names. Each name returned
    is added to a cleanup list and torn down at end-of-test, whether or
    not the test actually created the namespace.

    Used by tests that exercise namespace/table CRUD themselves and so
    can't take the pre-created `namespace` fixture.
    """
    issued: list[str] = []

    def make(prefix: str = "it") -> str:
        n = state.random_namespace(prefix)
        issued.append(n)
        return n

    yield make

    for ns in issued:
        try:
            list_resp = http_client.get(f"/v1/{catalog_name}/namespaces/{ns}/tables")
            if list_resp.status_code == 200:
                for ident in list_resp.json().get("identifiers", []):
                    http_client.delete(
                        f"/v1/{catalog_name}/namespaces/{ns}/tables/{ident['name']}",
                        params={"purgeRequested": "true"},
                    )
            http_client.delete(f"/v1/{catalog_name}/namespaces/{ns}")
        except Exception:
            pass
        try:
            state.purge_s3_prefix(s3_bucket, f"data/{ns}/")
        except Exception:
            pass


@pytest.fixture
def namespace(
    http_client: httpx.Client,
    catalog_name: str,
    s3_bucket: str,
    request: pytest.FixtureRequest,
) -> Iterator[str]:
    """Reserve a fresh namespace for one test. Drop everything in it on
    teardown — including S3 prefix purges so leftover files don't poison
    later tests.

    Yields the namespace name (single component; nested NS isn't
    supported by DuckLake).
    """
    ns = state.random_namespace()
    r = http_client.post(
        f"/v1/{catalog_name}/namespaces",
        json={"namespace": [ns], "properties": {}},
    )
    r.raise_for_status()
    yield ns

    # Teardown: list tables, drop with purge, then drop namespace. Best
    # effort — log don't raise, since teardown failure shouldn't mask
    # the actual test result.
    try:
        list_resp = http_client.get(f"/v1/{catalog_name}/namespaces/{ns}/tables")
        if list_resp.status_code == 200:
            for ident in list_resp.json().get("identifiers", []):
                name = ident["name"]
                http_client.delete(
                    f"/v1/{catalog_name}/namespaces/{ns}/tables/{name}",
                    params={"purgeRequested": "true"},
                )
        http_client.delete(f"/v1/{catalog_name}/namespaces/{ns}")
    except Exception:  # noqa: BLE001 — teardown is best-effort
        pass
    # Belt and braces — any orphaned objects under data/<ns>/.
    try:
        state.purge_s3_prefix(s3_bucket, f"data/{ns}/")
    except Exception:  # noqa: BLE001
        pass


# --------------------------------------------------------------------------
# Client fixtures
# --------------------------------------------------------------------------


@pytest.fixture
def pyiceberg(oauth_token: str | None) -> Any:
    return clients.pyiceberg_catalog(token=oauth_token)


@pytest.fixture
def duckdb_iceberg() -> Iterator[Any]:
    con = clients.duckdb_iceberg_conn()
    try:
        yield con
    finally:
        con.close()


@pytest.fixture
def duckdb_ducklake() -> Iterator[Any]:
    """DuckLake-direct connection with **inlining enabled** (default).
    Use the sharp-edge tests in write_surfaces/ to exercise the gap."""
    con = clients.duckdb_ducklake_conn(disable_inlining=False)
    try:
        yield con
    finally:
        con.close()


@pytest.fixture
def duckdb_ducklake_no_inlining() -> Iterator[Any]:
    """DuckLake-direct connection mirroring the proxy's recommended
    `DATA_INLINING_ROW_LIMIT 0` ATTACH. Use for happy-path round-trip
    tests where we want every INSERT to land as a Parquet file."""
    con = clients.duckdb_ducklake_conn(disable_inlining=True)
    try:
        yield con
    finally:
        con.close()


@pytest.fixture
def trino_client() -> Iterator[Any]:
    conn = clients.trino_conn()
    try:
        yield conn
    finally:
        conn.close()


# --------------------------------------------------------------------------
# v3 shim — install once per session for tests that ask
# --------------------------------------------------------------------------


@pytest.fixture(scope="session")
def v3_shim_installed() -> bool:
    """Install the duckicelake.pyiceberg_v3 shim before any v3 tests
    construct a RestCatalog. Idempotent."""
    from duckicelake.pyiceberg_v3 import install

    install()
    return True

"""/v1/config — catalog discovery endpoint. PyIceberg + Trino call this
first to learn the catalog's prefix and any global config overrides."""
from __future__ import annotations


def test_config_with_warehouse(http_client, catalog_name):
    r = http_client.get(f"/v1/config?warehouse={catalog_name}")
    assert r.status_code == 200
    body = r.json()
    assert body["overrides"]["prefix"] == catalog_name
    assert isinstance(body.get("defaults", {}), dict)
    assert isinstance(body.get("endpoints", []), list)


def test_config_advertises_endpoints(http_client, catalog_name):
    r = http_client.get(f"/v1/config?warehouse={catalog_name}")
    endpoints = r.json().get("endpoints", [])
    # The proxy must advertise at minimum the catalog mutation endpoints
    # the README lists; clients gate behavior on this list.
    needed = [
        "GET /v1/{prefix}/namespaces",
        "POST /v1/{prefix}/namespaces",
        "GET /v1/{prefix}/namespaces/{namespace}/tables",
        "POST /v1/{prefix}/namespaces/{namespace}/tables",
        "GET /v1/{prefix}/namespaces/{namespace}/tables/{table}",
        "POST /v1/{prefix}/namespaces/{namespace}/tables/{table}",
        "DELETE /v1/{prefix}/namespaces/{namespace}/tables/{table}",
    ]
    missing = [e for e in needed if e not in endpoints]
    assert not missing, f"missing endpoints in /v1/config response: {missing}"


def test_config_without_warehouse(http_client, catalog_name):
    # Iceberg spec says `warehouse` is optional in the query string;
    # the proxy should still return *something* useful. The exact shape
    # is implementation-defined.
    r = http_client.get("/v1/config")
    assert r.status_code == 200
    body = r.json()
    # If a prefix is returned without a warehouse param, it has to match
    # the configured catalog name.
    prefix = body.get("overrides", {}).get("prefix")
    if prefix is not None:
        assert prefix == catalog_name

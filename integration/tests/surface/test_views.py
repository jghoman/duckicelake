"""Iceberg view CRUD. Views are SQL stored in DuckLake; the proxy
exposes them via the standard `/v1/{prefix}/namespaces/{ns}/views`
surface."""
from __future__ import annotations

import pytest


def _view_body(name: str, sql: str = "SELECT 1 AS one") -> dict:
    return {
        "name": name,
        "schema": {
            "type": "struct",
            "schema-id": 0,
            "fields": [
                {"id": 1, "name": "one", "type": "int", "required": False},
            ],
        },
        "view-version": {
            "version-id": 1,
            "schema-id": 0,
            "timestamp-ms": 0,
            "summary": {"engine-name": "test"},
            "representations": [
                {"type": "sql", "sql": sql, "dialect": "duckdb"},
            ],
            "default-namespace": [],
        },
        "properties": {},
    }


def test_list_views_empty(http_client, catalog_name, namespace):
    r = http_client.get(f"/v1/{catalog_name}/namespaces/{namespace}/views")
    assert r.status_code in (200, 501), r.text
    if r.status_code == 501:
        pytest.skip("views surface not implemented on this build")
    assert r.json() == {"identifiers": []}


def test_create_view_minimal(http_client, catalog_name, namespace):
    r = http_client.post(
        f"/v1/{catalog_name}/namespaces/{namespace}/views",
        json=_view_body("v1"),
    )
    if r.status_code == 501:
        pytest.skip("view create not implemented on this build")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["metadata"]["current-version-id"] == 1


def test_load_view_after_create(http_client, catalog_name, namespace):
    create = http_client.post(
        f"/v1/{catalog_name}/namespaces/{namespace}/views",
        json=_view_body("v1"),
    )
    if create.status_code == 501:
        pytest.skip("view create not implemented")
    create.raise_for_status()

    r = http_client.get(f"/v1/{catalog_name}/namespaces/{namespace}/views/v1")
    assert r.status_code == 200
    versions = r.json()["metadata"]["versions"]
    assert len(versions) == 1


def test_list_views_after_create(http_client, catalog_name, namespace):
    for n in ("a", "b"):
        r = http_client.post(
            f"/v1/{catalog_name}/namespaces/{namespace}/views",
            json=_view_body(n),
        )
        if r.status_code == 501:
            pytest.skip("view create not implemented")
        r.raise_for_status()
    listing = http_client.get(f"/v1/{catalog_name}/namespaces/{namespace}/views")
    assert listing.status_code == 200
    names = sorted(ident["name"] for ident in listing.json()["identifiers"])
    assert names == ["a", "b"]


def test_drop_view(http_client, catalog_name, namespace):
    r = http_client.post(
        f"/v1/{catalog_name}/namespaces/{namespace}/views",
        json=_view_body("v1"),
    )
    if r.status_code == 501:
        pytest.skip("view create not implemented")
    r.raise_for_status()

    drop = http_client.delete(f"/v1/{catalog_name}/namespaces/{namespace}/views/v1")
    assert drop.status_code in (200, 204)
    assert (
        http_client.get(f"/v1/{catalog_name}/namespaces/{namespace}/views/v1").status_code
        == 404
    )

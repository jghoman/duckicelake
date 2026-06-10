"""Namespace CRUD via the REST surface.

DuckLake doesn't support nested namespaces; the proxy enforces that on
create. See catalog.py:512.
"""
from __future__ import annotations


def test_create_namespace_minimal(http_client, catalog_name, unique_name):
    ns = unique_name()
    r = http_client.post(
        f"/v1/{catalog_name}/namespaces",
        json={"namespace": [ns], "properties": {}},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["namespace"] == [ns]


def test_create_namespace_with_properties(http_client, catalog_name, unique_name):
    ns = unique_name()
    r = http_client.post(
        f"/v1/{catalog_name}/namespaces",
        json={
            "namespace": [ns],
            "properties": {"owner": "qa", "purpose": "integration"},
        },
    )
    assert r.status_code == 200, r.text


def test_head_namespace_exists(http_client, catalog_name, namespace):
    r = http_client.head(f"/v1/{catalog_name}/namespaces/{namespace}")
    assert r.status_code in (200, 204)


def test_head_namespace_missing(http_client, catalog_name):
    r = http_client.head(f"/v1/{catalog_name}/namespaces/does_not_exist")
    assert r.status_code == 404


def test_list_namespaces_includes_created(http_client, catalog_name, namespace):
    r = http_client.get(f"/v1/{catalog_name}/namespaces")
    assert r.status_code == 200
    found = r.json().get("namespaces", [])
    # Each namespace is a list[str]; ours is single-component.
    assert [namespace] in found


def test_drop_empty_namespace(http_client, catalog_name, unique_name):
    ns = unique_name()
    http_client.post(
        f"/v1/{catalog_name}/namespaces",
        json={"namespace": [ns], "properties": {}},
    )
    r = http_client.delete(f"/v1/{catalog_name}/namespaces/{ns}")
    assert r.status_code in (200, 204), r.text
    head = http_client.head(f"/v1/{catalog_name}/namespaces/{ns}")
    assert head.status_code == 404

"""400 surface — malformed requests. The proxy should reject early
with a 4xx, not 500 or silently succeed.
"""
from __future__ import annotations


def test_create_namespace_empty_body(http_client, catalog_name):
    r = http_client.post(
        f"/v1/{catalog_name}/namespaces",
        content=b"",
        headers={"Content-Type": "application/json"},
    )
    assert 400 <= r.status_code < 500, r.text


def test_create_namespace_garbage_json(http_client, catalog_name):
    r = http_client.post(
        f"/v1/{catalog_name}/namespaces",
        content=b"{not-json",
        headers={"Content-Type": "application/json"},
    )
    assert 400 <= r.status_code < 500, r.text


def test_create_namespace_missing_namespace_field(http_client, catalog_name):
    r = http_client.post(
        f"/v1/{catalog_name}/namespaces",
        json={"properties": {}},
    )
    assert r.status_code == 422, r.text


def test_create_table_missing_schema(http_client, catalog_name, namespace):
    r = http_client.post(
        f"/v1/{catalog_name}/namespaces/{namespace}/tables",
        json={"name": "t"},
    )
    assert r.status_code in (400, 422), r.text


def test_create_table_missing_name(http_client, catalog_name, namespace):
    r = http_client.post(
        f"/v1/{catalog_name}/namespaces/{namespace}/tables",
        json={
            "schema": {
                "type": "struct",
                "schema-id": 0,
                "fields": [{"id": 1, "name": "id", "type": "int", "required": True}],
            }
        },
    )
    assert r.status_code in (400, 422), r.text

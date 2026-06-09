"""409 surface — creating an entity that already exists."""
from __future__ import annotations


def _table_body(name: str) -> dict:
    return {
        "name": name,
        "schema": {
            "type": "struct",
            "schema-id": 0,
            "fields": [{"id": 1, "name": "id", "type": "int", "required": True}],
        },
    }


def test_create_namespace_twice(http_client, catalog_name, namespace):
    r = http_client.post(
        f"/v1/{catalog_name}/namespaces",
        json={"namespace": [namespace], "properties": {}},
    )
    assert r.status_code == 409, r.text


def test_create_table_twice(http_client, catalog_name, namespace):
    body = _table_body("dup")
    http_client.post(
        f"/v1/{catalog_name}/namespaces/{namespace}/tables", json=body
    ).raise_for_status()
    r = http_client.post(
        f"/v1/{catalog_name}/namespaces/{namespace}/tables", json=body
    )
    assert r.status_code == 409, r.text


def test_rename_to_existing(http_client, catalog_name, namespace):
    http_client.post(
        f"/v1/{catalog_name}/namespaces/{namespace}/tables",
        json=_table_body("a"),
    ).raise_for_status()
    http_client.post(
        f"/v1/{catalog_name}/namespaces/{namespace}/tables",
        json=_table_body("b"),
    ).raise_for_status()
    r = http_client.post(
        f"/v1/{catalog_name}/tables/rename",
        json={
            "source": {"namespace": [namespace], "name": "a"},
            "destination": {"namespace": [namespace], "name": "b"},
        },
    )
    assert r.status_code == 409, r.text

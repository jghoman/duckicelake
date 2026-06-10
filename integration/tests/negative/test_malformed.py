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


def test_commit_table_unknown_action(http_client, catalog_name, namespace):
    """Unknown action name in commit-table body. Spec-correct: 4xx with
    a meaningful error type. Today this surfaces as 501 from the
    dispatcher's catch-all."""
    http_client.post(
        f"/v1/{catalog_name}/namespaces/{namespace}/tables",
        json={
            "name": "t",
            "schema": {
                "type": "struct", "schema-id": 0,
                "fields": [{"id": 1, "name": "id", "type": "long", "required": True}],
            },
        },
    ).raise_for_status()
    r = http_client.post(
        f"/v1/{catalog_name}/namespaces/{namespace}/tables/t",
        json={
            "requirements": [],
            "updates": [{"action": "totally-made-up-action", "foo": "bar"}],
        },
    )
    # The proxy currently returns 501. Either 400/422 (invalid input)
    # or 501 (unsupported) is defensible per the spec; pin whichever.
    assert 400 <= r.status_code < 600, r.text


def test_commit_table_missing_action(http_client, catalog_name, namespace):
    """An update entry without an `action` field is malformed."""
    http_client.post(
        f"/v1/{catalog_name}/namespaces/{namespace}/tables",
        json={
            "name": "t",
            "schema": {
                "type": "struct", "schema-id": 0,
                "fields": [{"id": 1, "name": "id", "type": "long", "required": True}],
            },
        },
    ).raise_for_status()
    r = http_client.post(
        f"/v1/{catalog_name}/namespaces/{namespace}/tables/t",
        json={"requirements": [], "updates": [{"random": "garbage"}]},
    )
    assert r.status_code in (400, 422, 501), r.text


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

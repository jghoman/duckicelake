"""501 surface — the things README + summary.md document as
deliberately unimplemented or unimplementable on DuckLake."""
from __future__ import annotations


def _base_table(http_client, catalog_name, namespace, name: str = "t") -> dict:
    body = {
        "name": name,
        "schema": {
            "type": "struct",
            "schema-id": 0,
            "fields": [
                {"id": 1, "name": "id", "type": "int", "required": True},
                {"id": 2, "name": "ts", "type": "timestamp", "required": False},
            ],
        },
    }
    http_client.post(
        f"/v1/{catalog_name}/namespaces/{namespace}/tables", json=body
    ).raise_for_status()
    return body


def test_stage_create_returns_501(http_client, catalog_name, namespace):
    r = http_client.post(
        f"/v1/{catalog_name}/namespaces/{namespace}/tables",
        json={
            "name": "stg",
            "stage-create": True,
            "schema": {
                "type": "struct",
                "schema-id": 0,
                "fields": [{"id": 1, "name": "id", "type": "int", "required": True}],
            },
        },
    )
    assert r.status_code == 501, r.text


def test_commit_set_location_returns_501(http_client, catalog_name, namespace):
    _base_table(http_client, catalog_name, namespace)
    r = http_client.post(
        f"/v1/{catalog_name}/namespaces/{namespace}/tables/t",
        json={
            "requirements": [],
            "updates": [
                {"action": "set-location", "location": "s3://other-bucket/elsewhere"}
            ],
        },
    )
    assert r.status_code == 501, r.text


def test_commit_void_partition_transform_returns_501(http_client, catalog_name, namespace):
    _base_table(http_client, catalog_name, namespace)
    r = http_client.post(
        f"/v1/{catalog_name}/namespaces/{namespace}/tables/t",
        json={
            "requirements": [],
            "updates": [
                {
                    "action": "add-partition-spec",
                    "spec": {
                        "spec-id": 1,
                        "fields": [
                            {
                                "name": "ts_void",
                                "source-id": 2,
                                "field-id": 1000,
                                "transform": "void",
                            }
                        ],
                    },
                }
            ],
        },
    )
    assert r.status_code == 501, r.text

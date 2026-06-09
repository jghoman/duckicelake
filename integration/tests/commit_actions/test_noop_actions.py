"""Actions documented as "accepted no-ops" by the proxy:
- `assign-uuid` — proxy derives table-uuid itself.
- `add-statistics` / `remove-statistics` — proxy synthesises stats
  from DuckLake column stats.

These should return 200 and not affect downstream LoadTable state."""
from __future__ import annotations


def _make_table(http_client, catalog_name, ns):
    http_client.post(
        f"/v1/{catalog_name}/namespaces/{ns}/tables",
        json={
            "name": "t",
            "schema": {
                "type": "struct",
                "schema-id": 0,
                "fields": [{"id": 1, "name": "id", "type": "long", "required": True}],
            },
        },
    ).raise_for_status()


def test_assign_uuid_accepted(http_client, catalog_name, namespace):
    _make_table(http_client, catalog_name, namespace)
    pre_uuid = http_client.get(
        f"/v1/{catalog_name}/namespaces/{namespace}/tables/t"
    ).json()["metadata"]["table-uuid"]

    r = http_client.post(
        f"/v1/{catalog_name}/namespaces/{namespace}/tables/t",
        json={
            "requirements": [],
            "updates": [
                {
                    "action": "assign-uuid",
                    "uuid": "00000000-0000-0000-0000-000000000001",
                }
            ],
        },
    )
    assert r.status_code == 200, r.text

    post_uuid = http_client.get(
        f"/v1/{catalog_name}/namespaces/{namespace}/tables/t"
    ).json()["metadata"]["table-uuid"]
    # README says: "we derive UUID + synthesise stats from DuckLake"
    # so the UUID we send should be ignored.
    assert post_uuid == pre_uuid


def test_add_statistics_accepted(http_client, catalog_name, namespace):
    _make_table(http_client, catalog_name, namespace)
    r = http_client.post(
        f"/v1/{catalog_name}/namespaces/{namespace}/tables/t",
        json={
            "requirements": [],
            "updates": [
                {
                    "action": "add-statistics",
                    "statistics": {
                        "snapshot-id": 1,
                        "statistics-path": "s3://lakehouse/nowhere",
                        "file-size-in-bytes": 100,
                        "file-footer-size-in-bytes": 10,
                        "blob-metadata": [],
                    },
                }
            ],
        },
    )
    assert r.status_code == 200, r.text


def test_remove_statistics_accepted(http_client, catalog_name, namespace):
    _make_table(http_client, catalog_name, namespace)
    r = http_client.post(
        f"/v1/{catalog_name}/namespaces/{namespace}/tables/t",
        json={
            "requirements": [],
            "updates": [
                {"action": "remove-statistics", "snapshot-id": 1}
            ],
        },
    )
    assert r.status_code == 200, r.text


def test_combined_noops_in_one_commit(http_client, catalog_name, namespace):
    _make_table(http_client, catalog_name, namespace)
    r = http_client.post(
        f"/v1/{catalog_name}/namespaces/{namespace}/tables/t",
        json={
            "requirements": [],
            "updates": [
                {
                    "action": "assign-uuid",
                    "uuid": "00000000-0000-0000-0000-000000000099",
                },
                {
                    "action": "add-statistics",
                    "statistics": {
                        "snapshot-id": 1,
                        "statistics-path": "s3://lakehouse/nowhere",
                        "file-size-in-bytes": 0,
                        "file-footer-size-in-bytes": 0,
                        "blob-metadata": [],
                    },
                },
                {"action": "remove-statistics", "snapshot-id": 1},
            ],
        },
    )
    assert r.status_code == 200, r.text

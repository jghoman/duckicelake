"""404 surface — every resource lookup that should return 404 on
absence does so cleanly."""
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


# ---- namespaces --------------------------------------------------------


def test_get_missing_namespace(http_client, catalog_name):
    r = http_client.get(f"/v1/{catalog_name}/namespaces/does_not_exist")
    assert r.status_code == 404


def test_head_missing_namespace(http_client, catalog_name):
    r = http_client.head(f"/v1/{catalog_name}/namespaces/does_not_exist")
    assert r.status_code == 404


def test_drop_missing_namespace(http_client, catalog_name):
    r = http_client.delete(f"/v1/{catalog_name}/namespaces/does_not_exist")
    assert r.status_code == 404


def test_list_tables_missing_namespace(http_client, catalog_name):
    r = http_client.get(f"/v1/{catalog_name}/namespaces/does_not_exist/tables")
    assert r.status_code == 404


def test_create_table_in_missing_namespace(http_client, catalog_name):
    r = http_client.post(
        f"/v1/{catalog_name}/namespaces/does_not_exist/tables",
        json=_table_body("t"),
    )
    assert r.status_code == 404


# ---- tables ------------------------------------------------------------


def test_get_missing_table(http_client, catalog_name, namespace):
    r = http_client.get(f"/v1/{catalog_name}/namespaces/{namespace}/tables/missing")
    assert r.status_code == 404


def test_head_missing_table(http_client, catalog_name, namespace):
    r = http_client.head(f"/v1/{catalog_name}/namespaces/{namespace}/tables/missing")
    assert r.status_code == 404


def test_drop_missing_table(http_client, catalog_name, namespace):
    r = http_client.delete(f"/v1/{catalog_name}/namespaces/{namespace}/tables/missing")
    assert r.status_code == 404


import pytest


@pytest.mark.regression
def test_load_table_at_missing_snapshot_silently_ignored(
    http_client, catalog_name, namespace
):
    """Bug: `?snapshot-id=N` to a snapshot that doesn't exist returns
    200 with the current snapshot, not a 400/404. README says the
    param "pins a historical snapshot for time-travel"; the proxy
    silently ignores garbage values. See RESULTS.md.

    Pins current behavior so the fix is loud."""
    http_client.post(
        f"/v1/{catalog_name}/namespaces/{namespace}/tables",
        json=_table_body("t"),
    ).raise_for_status()
    r = http_client.get(
        f"/v1/{catalog_name}/namespaces/{namespace}/tables/t",
        params={"snapshot-id": "999999999999"},
    )
    assert r.status_code == 200, (
        "?snapshot-id pinning now rejects bad ids — update RESULTS.md "
        "and flip this assertion to expect 400/404."
    )
    snap_id = r.json()["metadata"].get("current-snapshot-id")
    assert snap_id is not None and snap_id != 999999999999


# ---- rename ------------------------------------------------------------


def test_rename_missing_source(http_client, catalog_name, namespace):
    r = http_client.post(
        f"/v1/{catalog_name}/tables/rename",
        json={
            "source": {"namespace": [namespace], "name": "no_such_source"},
            "destination": {"namespace": [namespace], "name": "anywhere"},
        },
    )
    assert r.status_code == 404

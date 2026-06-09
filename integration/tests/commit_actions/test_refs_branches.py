"""`set-snapshot-ref` with `type=branch` on a non-main name.

DuckLake has no branching. The proxy accepts these as **read-only**
pointers via a sidecar row. Writes targeting a non-main branch 501.
This file verifies both halves."""
from __future__ import annotations

import pytest

from _lib.factories import basic_arrow_rows, basic_schema


pytestmark = pytest.mark.client_pyiceberg


def _set_branch(http_client, catalog_name, ns, table, ref, snap_id):
    return http_client.post(
        f"/v1/{catalog_name}/namespaces/{ns}/tables/{table}",
        json={
            "requirements": [],
            "updates": [
                {
                    "action": "set-snapshot-ref",
                    "ref-name": ref,
                    "type": "branch",
                    "snapshot-id": snap_id,
                }
            ],
        },
    )


def test_create_read_only_branch(pyiceberg, http_client, catalog_name, namespace):
    table = pyiceberg.create_table(f"{namespace}.t", schema=basic_schema())
    table.append(basic_arrow_rows([1, 2]))
    snap = pyiceberg.load_table(f"{namespace}.t").current_snapshot().snapshot_id

    r = _set_branch(http_client, catalog_name, namespace, "t", "release", snap)
    assert r.status_code == 200, r.text

    refs = pyiceberg.load_table(f"{namespace}.t").metadata.refs
    assert "release" in refs
    assert refs["release"].snapshot_id == snap
    assert refs["release"].snapshot_ref_type == "branch"


def test_write_to_non_main_branch_returns_501(
    pyiceberg, http_client, catalog_name, namespace
):
    table = pyiceberg.create_table(f"{namespace}.t", schema=basic_schema())
    table.append(basic_arrow_rows([1]))
    snap = pyiceberg.load_table(f"{namespace}.t").current_snapshot().snapshot_id

    _set_branch(http_client, catalog_name, namespace, "t", "feature", snap).raise_for_status()

    # Try to add a snapshot targeting `feature`. Per README's blocked
    # list, this must 501.
    r = http_client.post(
        f"/v1/{catalog_name}/namespaces/{namespace}/tables/t",
        json={
            "requirements": [],
            "updates": [
                {
                    "action": "add-snapshot",
                    "snapshot": {
                        "snapshot-id": 999999,
                        "parent-snapshot-id": snap,
                        "sequence-number": 999,
                        "timestamp-ms": 0,
                        "manifest-list": "s3://lakehouse/nowhere.avro",
                        "summary": {"operation": "append"},
                        "schema-id": 0,
                    },
                },
                {"action": "set-snapshot-ref", "ref-name": "feature", "snapshot-id": 999999, "type": "branch"},
            ],
        },
    )
    assert r.status_code == 501, r.text


def test_main_branch_always_present_and_tracks_head(pyiceberg, namespace):
    table = pyiceberg.create_table(f"{namespace}.t", schema=basic_schema())
    for batch in ([1], [2], [3]):
        table.append(basic_arrow_rows(batch))

    fresh = pyiceberg.load_table(f"{namespace}.t")
    refs = fresh.metadata.refs
    assert "main" in refs
    assert refs["main"].snapshot_id == fresh.current_snapshot().snapshot_id

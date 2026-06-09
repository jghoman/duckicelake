"""`set-snapshot-ref` with `type=tag` and `remove-snapshot-ref`.

DuckLake has no native ref concept; the proxy stores tags as
`(name, snapshot_id, ref_type='tag')` rows in
`duckicelake_table_tag` and inlines them into `metadata.refs[]`."""
from __future__ import annotations

import pytest

from _lib.factories import basic_arrow_rows, basic_schema


pytestmark = pytest.mark.client_pyiceberg


def _set_tag(http_client, catalog_name, ns, table, ref, snap_id):
    return http_client.post(
        f"/v1/{catalog_name}/namespaces/{ns}/tables/{table}",
        json={
            "requirements": [],
            "updates": [
                {
                    "action": "set-snapshot-ref",
                    "ref-name": ref,
                    "type": "tag",
                    "snapshot-id": snap_id,
                }
            ],
        },
    )


def _remove_ref(http_client, catalog_name, ns, table, ref):
    return http_client.post(
        f"/v1/{catalog_name}/namespaces/{ns}/tables/{table}",
        json={
            "requirements": [],
            "updates": [{"action": "remove-snapshot-ref", "ref-name": ref}],
        },
    )


def test_create_tag(pyiceberg, http_client, catalog_name, namespace):
    table = pyiceberg.create_table(f"{namespace}.t", schema=basic_schema())
    table.append(basic_arrow_rows([1, 2]))
    fresh = pyiceberg.load_table(f"{namespace}.t")
    snap_id = fresh.current_snapshot().snapshot_id

    r = _set_tag(http_client, catalog_name, namespace, "t", "v1.0", snap_id)
    assert r.status_code == 200, r.text

    refreshed = pyiceberg.load_table(f"{namespace}.t")
    refs = refreshed.metadata.refs
    assert "v1.0" in refs
    assert refs["v1.0"].snapshot_id == snap_id
    assert refs["v1.0"].snapshot_ref_type == "tag"


def test_multiple_tags_on_different_snapshots(
    pyiceberg, http_client, catalog_name, namespace
):
    table = pyiceberg.create_table(f"{namespace}.t", schema=basic_schema())

    table.append(basic_arrow_rows([1]))
    fresh = pyiceberg.load_table(f"{namespace}.t")
    snap_a = fresh.current_snapshot().snapshot_id

    table.append(basic_arrow_rows([2]))
    fresh = pyiceberg.load_table(f"{namespace}.t")
    snap_b = fresh.current_snapshot().snapshot_id

    _set_tag(http_client, catalog_name, namespace, "t", "a", snap_a).raise_for_status()
    _set_tag(http_client, catalog_name, namespace, "t", "b", snap_b).raise_for_status()

    refreshed = pyiceberg.load_table(f"{namespace}.t")
    refs = refreshed.metadata.refs
    assert refs["a"].snapshot_id == snap_a
    assert refs["b"].snapshot_id == snap_b


def test_remove_tag(pyiceberg, http_client, catalog_name, namespace):
    table = pyiceberg.create_table(f"{namespace}.t", schema=basic_schema())
    table.append(basic_arrow_rows([1]))
    snap = pyiceberg.load_table(f"{namespace}.t").current_snapshot().snapshot_id
    _set_tag(http_client, catalog_name, namespace, "t", "temp", snap).raise_for_status()
    assert "temp" in pyiceberg.load_table(f"{namespace}.t").metadata.refs

    _remove_ref(http_client, catalog_name, namespace, "t", "temp").raise_for_status()
    assert "temp" not in pyiceberg.load_table(f"{namespace}.t").metadata.refs


def test_main_ref_is_present(pyiceberg, namespace):
    """`main` is the implicit ref that always tracks DuckLake HEAD.
    It must always be in `refs[]` whether or not the user has tagged
    anything."""
    pyiceberg.create_table(f"{namespace}.t", schema=basic_schema())
    refs = pyiceberg.load_table(f"{namespace}.t").metadata.refs
    assert "main" in refs
    assert refs["main"].snapshot_ref_type == "branch"

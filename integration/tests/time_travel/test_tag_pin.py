"""Time-travel via tags + read-only branches.

Tags + read-only branches are stored in the sidecar
`duckicelake_table_tag` table and inlined into `refs[]`. PyIceberg
exposes tag-based reading via `Table.scan(ref=...)` in modern
versions; we also verify the metadata.refs map is consistent."""
from __future__ import annotations

import pytest

from _lib.factories import basic_arrow_rows, basic_schema


pytestmark = pytest.mark.client_pyiceberg


def _set_tag(http_client, catalog_name, ns, table, name, snap_id):
    return http_client.post(
        f"/v1/{catalog_name}/namespaces/{ns}/tables/{table}",
        json={
            "requirements": [],
            "updates": [
                {
                    "action": "set-snapshot-ref",
                    "ref-name": name,
                    "type": "tag",
                    "snapshot-id": snap_id,
                }
            ],
        },
    )


def test_tag_refs_round_trip(pyiceberg, http_client, catalog_name, namespace):
    table = pyiceberg.create_table(f"{namespace}.t", schema=basic_schema())
    table.append(basic_arrow_rows([1, 2]))
    snap_a = pyiceberg.load_table(f"{namespace}.t").current_snapshot().snapshot_id

    _set_tag(http_client, catalog_name, namespace, "t", "release-1", snap_a).raise_for_status()

    table.append(basic_arrow_rows([3, 4]))

    fresh = pyiceberg.load_table(f"{namespace}.t")
    refs = fresh.metadata.refs
    assert refs["release-1"].snapshot_id == snap_a
    assert refs["main"].snapshot_id == fresh.current_snapshot().snapshot_id
    assert refs["release-1"].snapshot_id != refs["main"].snapshot_id


def test_tag_persists_across_loads(pyiceberg, http_client, catalog_name, namespace):
    table = pyiceberg.create_table(f"{namespace}.t", schema=basic_schema())
    table.append(basic_arrow_rows([42]))
    snap = pyiceberg.load_table(f"{namespace}.t").current_snapshot().snapshot_id
    _set_tag(http_client, catalog_name, namespace, "t", "pinned", snap).raise_for_status()

    for _ in range(3):
        # Re-load multiple times to ensure the tag survives cache hits / refreshes.
        fresh = pyiceberg.load_table(f"{namespace}.t")
        assert "pinned" in fresh.metadata.refs
        assert fresh.metadata.refs["pinned"].snapshot_id == snap


def test_scan_at_tagged_snapshot(pyiceberg, http_client, catalog_name, namespace):
    table = pyiceberg.create_table(f"{namespace}.t", schema=basic_schema())
    table.append(basic_arrow_rows([1, 2]))
    snap = pyiceberg.load_table(f"{namespace}.t").current_snapshot().snapshot_id
    _set_tag(http_client, catalog_name, namespace, "t", "v1", snap).raise_for_status()

    table.append(basic_arrow_rows([3, 4]))

    fresh = pyiceberg.load_table(f"{namespace}.t")
    rows_at_tag = fresh.scan(snapshot_id=fresh.metadata.refs["v1"].snapshot_id).to_arrow()
    assert sorted(rows_at_tag.column("id").to_pylist()) == [1, 2]


def test_remove_tag_then_main_unaffected(
    pyiceberg, http_client, catalog_name, namespace
):
    table = pyiceberg.create_table(f"{namespace}.t", schema=basic_schema())
    table.append(basic_arrow_rows([1]))
    snap = pyiceberg.load_table(f"{namespace}.t").current_snapshot().snapshot_id
    _set_tag(http_client, catalog_name, namespace, "t", "temp", snap).raise_for_status()

    http_client.post(
        f"/v1/{catalog_name}/namespaces/{namespace}/tables/t",
        json={
            "requirements": [],
            "updates": [{"action": "remove-snapshot-ref", "ref-name": "temp"}],
        },
    ).raise_for_status()

    fresh = pyiceberg.load_table(f"{namespace}.t")
    assert "temp" not in fresh.metadata.refs
    assert "main" in fresh.metadata.refs
    assert fresh.current_snapshot().snapshot_id == snap

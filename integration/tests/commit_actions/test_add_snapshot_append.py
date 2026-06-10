"""`add-snapshot` action with operation=append. PyIceberg's
`table.append(rows)` translates to a commit-table body with
`add-snapshot` + add-data-files."""
from __future__ import annotations

import pytest

from _lib.factories import basic_arrow_rows, basic_schema


pytestmark = pytest.mark.client_pyiceberg


def test_single_append_records_summary(pyiceberg, namespace):
    table = pyiceberg.create_table(f"{namespace}.t", schema=basic_schema())
    pre = table.current_snapshot()

    table.append(basic_arrow_rows([1, 2, 3]))
    fresh = pyiceberg.load_table(f"{namespace}.t")
    snap = fresh.current_snapshot()

    assert snap.snapshot_id != pre.snapshot_id
    assert snap.summary.operation.value == "append"
    assert int(snap.summary["added-records"]) == 3
    assert int(snap.summary["added-data-files"]) >= 1


def test_multiple_appends_chain_snapshots(pyiceberg, namespace):
    table = pyiceberg.create_table(f"{namespace}.t", schema=basic_schema())
    create_snap = table.current_snapshot().snapshot_id

    for batch in ([1], [2], [3]):
        table.append(basic_arrow_rows(batch))

    fresh = pyiceberg.load_table(f"{namespace}.t")
    snap_log = fresh.metadata.snapshot_log
    assert len(snap_log) >= 4  # create + 3 appends
    ids = [s.snapshot_id for s in snap_log]
    assert create_snap in ids
    assert len(set(ids)) == len(ids), "snapshot ids must be unique in the log"


def test_parent_snapshot_chain_is_linear(pyiceberg, namespace):
    table = pyiceberg.create_table(f"{namespace}.t", schema=basic_schema())
    for batch in ([1], [2], [3]):
        table.append(basic_arrow_rows(batch))

    fresh = pyiceberg.load_table(f"{namespace}.t")
    snaps = {s.snapshot_id: s for s in fresh.metadata.snapshots}
    # Every snapshot's parent (if set) must point to a known earlier
    # snapshot in the same metadata doc.
    for sid, s in snaps.items():
        if s.parent_snapshot_id is not None:
            assert s.parent_snapshot_id in snaps, (
                f"snapshot {sid} has parent {s.parent_snapshot_id} that "
                "is not in the metadata's snapshots[]"
            )


def test_append_empty_arrow_table_no_new_snapshot(pyiceberg, namespace):
    """Appending an empty arrow table should either no-op (no new
    snapshot) or produce a snapshot with added-records=0. Either is
    spec-acceptable; pin whichever the proxy does so a change is
    deliberate."""
    import pyarrow as pa

    table = pyiceberg.create_table(f"{namespace}.t", schema=basic_schema())
    pre_id = table.current_snapshot().snapshot_id
    empty = pa.Table.from_pydict(
        {"id": [], "v": []},
        schema=pa.schema(
            [pa.field("id", pa.int32(), nullable=False), pa.field("v", pa.string())]
        ),
    )
    table.append(empty)
    fresh = pyiceberg.load_table(f"{namespace}.t")
    post = fresh.current_snapshot()
    if post.snapshot_id == pre_id:
        # No-op path — fine.
        return
    assert int(post.summary["added-records"]) == 0

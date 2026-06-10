"""Time-travel via `?snapshot-id=N`.

Negative behavior (`?snapshot-id=` to a non-existent id) lives in
`negative/test_not_found.py` and is xfailed as a regression. This
file covers the positive path."""
from __future__ import annotations

import pytest

from _lib.factories import basic_arrow_rows, basic_schema


pytestmark = pytest.mark.client_pyiceberg


def _snapshots(http_client, catalog_name, ns, table):
    md = http_client.get(
        f"/v1/{catalog_name}/namespaces/{ns}/tables/{table}"
    ).json()["metadata"]
    return md["snapshots"]


@pytest.mark.xfail(
    reason=(
        "Behavior (NOT a duckicelake bug — confirmed by baseline "
        "differential against tabulario/iceberg-rest): "
        "server-side `?snapshot-id=N` is ignored by BOTH duckicelake "
        "AND the reference REST impl. Spec apparently permits the "
        "server to ignore the hint and let the client filter the "
        "inline metadata.snapshots[] array client-side, which is what "
        "PyIceberg's `Table.scan(snapshot_id=N)` does. The xfail "
        "remains as a regression pin in case duckicelake later goes "
        "out of its way to implement the hint. See RESULTS.md."
    ),
    strict=True,
)
def test_load_at_first_data_snapshot(pyiceberg, http_client, catalog_name, namespace):
    table = pyiceberg.create_table(f"{namespace}.t", schema=basic_schema())
    table.append(basic_arrow_rows([1, 2]))
    first_snap = pyiceberg.load_table(f"{namespace}.t").current_snapshot().snapshot_id

    table.append(basic_arrow_rows([3, 4]))

    r = http_client.get(
        f"/v1/{catalog_name}/namespaces/{namespace}/tables/t",
        params={"snapshot-id": first_snap},
    )
    assert r.status_code == 200, r.text
    md = r.json()["metadata"]
    assert md["current-snapshot-id"] == first_snap


def test_pyiceberg_scan_at_snapshot(pyiceberg, namespace):
    table = pyiceberg.create_table(f"{namespace}.t", schema=basic_schema())
    table.append(basic_arrow_rows([1, 2]))
    first_snap = pyiceberg.load_table(f"{namespace}.t").current_snapshot().snapshot_id

    table.append(basic_arrow_rows([3, 4]))
    table.append(basic_arrow_rows([5, 6]))

    fresh = pyiceberg.load_table(f"{namespace}.t")
    rows_at_first = fresh.scan(snapshot_id=first_snap).to_arrow()
    assert sorted(rows_at_first.column("id").to_pylist()) == [1, 2]


def test_snapshot_log_advances_each_commit(pyiceberg, namespace):
    table = pyiceberg.create_table(f"{namespace}.t", schema=basic_schema())
    log_len_initial = len(pyiceberg.load_table(f"{namespace}.t").metadata.snapshot_log)

    for batch in ([1], [2], [3]):
        table.append(basic_arrow_rows(batch))

    fresh = pyiceberg.load_table(f"{namespace}.t")
    assert len(fresh.metadata.snapshot_log) == log_len_initial + 3


def test_metadata_log_records_versions(pyiceberg, namespace):
    table = pyiceberg.create_table(f"{namespace}.t", schema=basic_schema())
    table.append(basic_arrow_rows([1, 2]))
    table.append(basic_arrow_rows([3, 4]))

    fresh = pyiceberg.load_table(f"{namespace}.t")
    # metadata-log carries the path to each prior vN.metadata.json. The
    # only invariant we hold is "at least one entry" and "each entry
    # references a .metadata.json under metadata/".
    log = fresh.metadata.metadata_log
    assert len(log) >= 1
    for entry in log:
        assert "metadata/" in entry.metadata_file
        assert entry.metadata_file.endswith(".metadata.json")


def test_pre_data_snapshot_scan_returns_zero_rows(pyiceberg, namespace):
    """The schema-only snapshot from CREATE TABLE has no data files.
    Scanning at that snapshot must return zero rows."""
    table = pyiceberg.create_table(f"{namespace}.t", schema=basic_schema())
    pre = table.current_snapshot().snapshot_id
    table.append(basic_arrow_rows([1, 2, 3]))

    fresh = pyiceberg.load_table(f"{namespace}.t")
    rows = fresh.scan(snapshot_id=pre).to_arrow()
    assert rows.num_rows == 0

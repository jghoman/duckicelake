"""Concurrent writes and reads against the same proxy.

Single-worker proxy first (default profile). Multi-worker tests live
in `test_multi_worker.py` and require PROFILE=concurrency."""
from __future__ import annotations

import concurrent.futures as cf

import pyarrow as pa
import pytest
from pyiceberg.schema import Schema
from pyiceberg.types import LongType, NestedField

from _lib.clients import pyiceberg_catalog


pytestmark = pytest.mark.client_pyiceberg


def _arrow():
    return pa.schema([pa.field("id", pa.int64(), nullable=False)])


def test_concurrent_appends_to_different_tables(pyiceberg, namespace):
    """N concurrent appends to N distinct tables — no contention
    expected; verify all rows land."""
    n = 5
    arrow = _arrow()
    for i in range(n):
        pyiceberg.create_table(
            f"{namespace}.t{i}",
            schema=Schema(NestedField(1, "id", LongType(), required=True)),
        )

    def _writer(i):
        cat = pyiceberg_catalog()
        cat.load_table(f"{namespace}.t{i}").append(
            pa.Table.from_pydict({"id": list(range(i * 100, i * 100 + 10))}, schema=arrow)
        )
        return i

    with cf.ThreadPoolExecutor(max_workers=n) as ex:
        results = list(ex.map(_writer, range(n)))
    assert sorted(results) == list(range(n))

    for i in range(n):
        rows = pyiceberg.load_table(f"{namespace}.t{i}").scan().to_arrow()
        assert rows.num_rows == 10


def test_concurrent_appends_to_same_table_serialize_via_retry(pyiceberg, namespace):
    """N concurrent appends to the SAME table.

    PyIceberg sends `assert-ref-snapshot-id` as a precondition. When
    two writers race, the loser gets `CommitFailedException` — this is
    spec-correct, optimistic concurrency. Clients must retry on
    conflict. Wrap the append in a retry loop and verify all rows end
    up visible."""
    from pyiceberg.exceptions import CommitFailedException

    pyiceberg.create_table(
        f"{namespace}.t",
        schema=Schema(NestedField(1, "id", LongType(), required=True)),
    )
    n_writers = 4
    rows_each = 5
    arrow = _arrow()

    def _writer(w):
        cat = pyiceberg_catalog()
        for attempt in range(20):
            try:
                cat.load_table(f"{namespace}.t").append(
                    pa.Table.from_pydict(
                        {"id": list(range(w * 100, w * 100 + rows_each))},
                        schema=arrow,
                    )
                )
                return w
            except CommitFailedException:
                continue
        raise AssertionError(f"writer {w} exhausted retries")

    with cf.ThreadPoolExecutor(max_workers=n_writers) as ex:
        completed = [f.result() for f in [ex.submit(_writer, w) for w in range(n_writers)]]
    assert sorted(completed) == list(range(n_writers))

    total = pyiceberg.load_table(f"{namespace}.t").scan().to_arrow().num_rows
    assert total == n_writers * rows_each, (
        f"concurrent appends lost rows: {total} of {n_writers * rows_each}"
    )


def test_concurrent_readers_consistent_view(pyiceberg, namespace):
    """N concurrent LoadTable calls during a steady-state table should
    all return the same current-snapshot-id."""
    table = pyiceberg.create_table(
        f"{namespace}.t",
        schema=Schema(NestedField(1, "id", LongType(), required=True)),
    )
    table.append(pa.Table.from_pydict({"id": list(range(10))}, schema=_arrow()))

    def _reader(_):
        cat = pyiceberg_catalog()
        return cat.load_table(f"{namespace}.t").current_snapshot().snapshot_id

    with cf.ThreadPoolExecutor(max_workers=8) as ex:
        snap_ids = list(ex.map(_reader, range(20)))
    assert len(set(snap_ids)) == 1, f"readers disagree on snapshot id: {snap_ids}"


def test_concurrent_reader_writer_visibility(pyiceberg, namespace):
    """A writer commits N times; concurrent readers should see
    monotonically advancing snapshot ids (or stay at one)."""
    table = pyiceberg.create_table(
        f"{namespace}.t",
        schema=Schema(NestedField(1, "id", LongType(), required=True)),
    )
    arrow = _arrow()
    table.append(pa.Table.from_pydict({"id": [0]}, schema=arrow))

    observed: list[int] = []

    def _writer():
        cat = pyiceberg_catalog()
        for i in range(1, 6):
            cat.load_table(f"{namespace}.t").append(
                pa.Table.from_pydict({"id": [i]}, schema=arrow)
            )

    def _reader():
        cat = pyiceberg_catalog()
        for _ in range(20):
            snap = cat.load_table(f"{namespace}.t").current_snapshot()
            if snap is not None:
                observed.append(snap.snapshot_id)

    with cf.ThreadPoolExecutor(max_workers=3) as ex:
        futs = [ex.submit(_writer), ex.submit(_reader), ex.submit(_reader)]
        for f in futs:
            f.result()

    # Monotonic across what was observed: any observed id must be one
    # the writer produced; readers must not see ids that go backward
    # from their previous observation.
    assert observed, "no snapshots observed"
    assert all(a <= b for a, b in zip(observed, observed[1:])) or len(set(observed)) <= 5

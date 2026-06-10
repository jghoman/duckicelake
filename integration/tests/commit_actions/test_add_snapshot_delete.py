"""`add-snapshot` action with operation=delete. PyIceberg's
`table.delete(delete_filter=...)` removes matching rows."""
from __future__ import annotations

import pytest
from pyiceberg.expressions import EqualTo, GreaterThan

from _lib.factories import basic_arrow_rows, basic_schema


pytestmark = pytest.mark.client_pyiceberg


def test_delete_equality_predicate(pyiceberg, namespace):
    table = pyiceberg.create_table(f"{namespace}.t", schema=basic_schema())
    table.append(basic_arrow_rows([1, 2, 3, 4, 5]))

    table.delete(delete_filter=EqualTo("id", 3))

    fresh = pyiceberg.load_table(f"{namespace}.t")
    rows = fresh.scan().to_arrow()
    assert 3 not in rows.column("id").to_pylist()
    assert sorted(rows.column("id").to_pylist()) == [1, 2, 4, 5]


def test_delete_range_predicate(pyiceberg, namespace):
    table = pyiceberg.create_table(f"{namespace}.t", schema=basic_schema())
    table.append(basic_arrow_rows([1, 2, 3, 4, 5]))

    table.delete(delete_filter=GreaterThan("id", 3))

    fresh = pyiceberg.load_table(f"{namespace}.t")
    rows = fresh.scan().to_arrow()
    assert sorted(rows.column("id").to_pylist()) == [1, 2, 3]


def test_delete_advances_snapshot(pyiceberg, namespace):
    table = pyiceberg.create_table(f"{namespace}.t", schema=basic_schema())
    table.append(basic_arrow_rows([1, 2, 3]))
    pre = pyiceberg.load_table(f"{namespace}.t").current_snapshot()

    table.delete(delete_filter=EqualTo("id", 2))

    fresh = pyiceberg.load_table(f"{namespace}.t")
    post = fresh.current_snapshot()
    assert post.snapshot_id != pre.snapshot_id
    # The proxy may map delete to `delete`, `overwrite`, or `replace`
    # depending on whether it emitted a position-delete or rewrote the
    # data file. Pin the set; revisit when adding deletes/test_v2_position_delete.
    assert post.summary.operation.value in {"delete", "overwrite", "replace"}

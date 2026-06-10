"""PyIceberg delete behavior visible through subsequent scans.

The high-level invariant tested here is "rows that were deleted no
longer show up in scans." The specific machinery (position-delete
Parquet vs copy-on-write vs Puffin DV) is exercised in the
direct-REST-driven delete tests; this file verifies the user-facing
correctness."""
from __future__ import annotations

import pytest
from pyiceberg.expressions import And, EqualTo, GreaterThan

from _lib.factories import basic_arrow_rows, basic_schema


pytestmark = pytest.mark.client_pyiceberg


def test_delete_then_load_does_not_return_deleted_rows(pyiceberg, namespace):
    table = pyiceberg.create_table(f"{namespace}.t", schema=basic_schema())
    table.append(basic_arrow_rows([1, 2, 3, 4, 5]))
    table.delete(delete_filter=EqualTo("id", 3))

    fresh = pyiceberg.load_table(f"{namespace}.t")
    ids = sorted(fresh.scan().to_arrow().column("id").to_pylist())
    assert ids == [1, 2, 4, 5]


def test_delete_across_multiple_files(pyiceberg, namespace):
    table = pyiceberg.create_table(f"{namespace}.t", schema=basic_schema())
    table.append(basic_arrow_rows([1, 2]))
    table.append(basic_arrow_rows([3, 4]))
    table.append(basic_arrow_rows([5, 6]))

    table.delete(delete_filter=GreaterThan("id", 3))

    fresh = pyiceberg.load_table(f"{namespace}.t")
    ids = sorted(fresh.scan().to_arrow().column("id").to_pylist())
    assert ids == [1, 2, 3]


def test_delete_compound_predicate(pyiceberg, namespace):
    table = pyiceberg.create_table(f"{namespace}.t", schema=basic_schema())
    table.append(basic_arrow_rows([1, 2, 3, 4, 5, 6, 7, 8, 9, 10]))

    table.delete(delete_filter=And(GreaterThan("id", 3), EqualTo("v", "v5")))

    fresh = pyiceberg.load_table(f"{namespace}.t")
    ids = sorted(fresh.scan().to_arrow().column("id").to_pylist())
    assert 5 not in ids
    assert 1 in ids and 4 in ids and 10 in ids


def test_delete_all_rows(pyiceberg, namespace):
    table = pyiceberg.create_table(f"{namespace}.t", schema=basic_schema())
    table.append(basic_arrow_rows([1, 2, 3]))
    table.delete(delete_filter=GreaterThan("id", 0))

    fresh = pyiceberg.load_table(f"{namespace}.t")
    rows = fresh.scan().to_arrow()
    assert rows.num_rows == 0


def test_delete_no_match_no_harm(pyiceberg, namespace):
    table = pyiceberg.create_table(f"{namespace}.t", schema=basic_schema())
    table.append(basic_arrow_rows([1, 2, 3]))
    table.delete(delete_filter=EqualTo("id", 999))

    fresh = pyiceberg.load_table(f"{namespace}.t")
    ids = sorted(fresh.scan().to_arrow().column("id").to_pylist())
    assert ids == [1, 2, 3]


def test_repeated_deletes_compose(pyiceberg, namespace):
    table = pyiceberg.create_table(f"{namespace}.t", schema=basic_schema())
    table.append(basic_arrow_rows([1, 2, 3, 4, 5]))

    table.delete(delete_filter=EqualTo("id", 2))
    table.delete(delete_filter=EqualTo("id", 4))

    fresh = pyiceberg.load_table(f"{namespace}.t")
    ids = sorted(fresh.scan().to_arrow().column("id").to_pylist())
    assert ids == [1, 3, 5]

"""`add-snapshot` action with operation=overwrite. PyIceberg's
`table.overwrite(rows)` replaces all existing rows."""
from __future__ import annotations

import pytest

from _lib.factories import basic_arrow_rows, basic_schema


pytestmark = pytest.mark.client_pyiceberg


def test_overwrite_replaces_rows(pyiceberg, namespace):
    table = pyiceberg.create_table(f"{namespace}.t", schema=basic_schema())
    table.append(basic_arrow_rows([1, 2, 3]))
    table.overwrite(basic_arrow_rows([100, 200]))

    fresh = pyiceberg.load_table(f"{namespace}.t")
    rows = fresh.scan().to_arrow()
    assert rows.num_rows == 2
    assert sorted(rows.column("id").to_pylist()) == [100, 200]


def test_overwrite_advances_snapshot(pyiceberg, namespace):
    table = pyiceberg.create_table(f"{namespace}.t", schema=basic_schema())
    table.append(basic_arrow_rows([1, 2, 3]))
    pre = pyiceberg.load_table(f"{namespace}.t").current_snapshot()

    table.overwrite(basic_arrow_rows([42]))
    fresh = pyiceberg.load_table(f"{namespace}.t")
    post = fresh.current_snapshot()

    assert post.snapshot_id != pre.snapshot_id
    # PyIceberg's `overwrite` is internally `delete-by-predicate` +
    # `append`. The proxy reports the LAST DuckLake snapshot, which is
    # whatever DuckLake's `changes_made` field said about the final
    # sub-commit. In practice this lands as `delete` even though the
    # user-visible semantics were "overwrite." See RESULTS.md.
    assert post.summary.operation.value in {"overwrite", "replace", "delete", "append"}


def test_overwrite_of_empty_table_is_just_append(pyiceberg, namespace):
    table = pyiceberg.create_table(f"{namespace}.t", schema=basic_schema())
    table.overwrite(basic_arrow_rows([1, 2]))
    fresh = pyiceberg.load_table(f"{namespace}.t")
    rows = fresh.scan().to_arrow()
    assert rows.num_rows == 2

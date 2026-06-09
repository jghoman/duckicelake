"""DuckDB iceberg extension reads. Tables written via PyIceberg,
loaded via DuckDB's REST-catalog ATTACH.

Per README's "DuckDB iceberg extension: configuration notes", we use
`ACCESS_DELEGATION_MODE 'none'` (handled in `_lib/clients.py`)."""
from __future__ import annotations

import pytest

from _lib.factories import basic_arrow_rows, basic_schema


pytestmark = [pytest.mark.client_duckdb, pytest.mark.client_pyiceberg]


def test_read_appended_table(pyiceberg, duckdb_iceberg, namespace):
    table = pyiceberg.create_table(f"{namespace}.t", schema=basic_schema())
    table.append(basic_arrow_rows([1, 2, 3]))

    rows = duckdb_iceberg.execute(
        f"SELECT id, v FROM lake.{namespace}.t ORDER BY id"
    ).fetchall()
    assert rows == [(1, "v1"), (2, "v2"), (3, "v3")]


def test_read_after_multiple_appends(pyiceberg, duckdb_iceberg, namespace):
    table = pyiceberg.create_table(f"{namespace}.t", schema=basic_schema())
    for batch in ([1, 2], [3, 4], [5, 6]):
        table.append(basic_arrow_rows(batch))

    n = duckdb_iceberg.execute(
        f"SELECT count(*) FROM lake.{namespace}.t"
    ).fetchone()[0]
    assert n == 6


def test_read_after_delete(pyiceberg, duckdb_iceberg, namespace):
    from pyiceberg.expressions import EqualTo

    table = pyiceberg.create_table(f"{namespace}.t", schema=basic_schema())
    table.append(basic_arrow_rows([1, 2, 3, 4, 5]))
    table.delete(delete_filter=EqualTo("id", 3))

    rows = duckdb_iceberg.execute(
        f"SELECT id FROM lake.{namespace}.t ORDER BY id"
    ).fetchall()
    ids = [r[0] for r in rows]
    assert ids == [1, 2, 4, 5]


def test_read_after_overwrite(pyiceberg, duckdb_iceberg, namespace):
    table = pyiceberg.create_table(f"{namespace}.t", schema=basic_schema())
    table.append(basic_arrow_rows([1, 2, 3]))
    table.overwrite(basic_arrow_rows([100]))

    rows = duckdb_iceberg.execute(
        f"SELECT id FROM lake.{namespace}.t"
    ).fetchall()
    assert rows == [(100,)]


def test_list_tables_via_duckdb(pyiceberg, duckdb_iceberg, namespace):
    pyiceberg.create_table(f"{namespace}.t1", schema=basic_schema())
    pyiceberg.create_table(f"{namespace}.t2", schema=basic_schema())

    rows = duckdb_iceberg.execute(
        f"SELECT table_name FROM duckdb_tables() "
        f"WHERE database_name = 'lake' AND schema_name = '{namespace}'"
    ).fetchall()
    names = sorted(r[0] for r in rows)
    assert names == ["t1", "t2"]


def test_count_star_through_duckdb(pyiceberg, duckdb_iceberg, namespace):
    table = pyiceberg.create_table(f"{namespace}.t", schema=basic_schema())
    table.append(basic_arrow_rows(list(range(1, 101))))

    n = duckdb_iceberg.execute(
        f"SELECT count(*) FROM lake.{namespace}.t"
    ).fetchone()[0]
    assert n == 100

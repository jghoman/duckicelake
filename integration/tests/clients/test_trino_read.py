"""Trino reads of tables written via PyIceberg.

Trino's Iceberg connector goes through `org.apache.iceberg.rest` —
i.e. the spec-current Iceberg Java client. Catches differences
between what PyIceberg consumes from the proxy and what Java consumers
expect."""
from __future__ import annotations

import pytest

from _lib.factories import basic_arrow_rows, basic_schema


pytestmark = [pytest.mark.client_trino, pytest.mark.client_pyiceberg]


def _fetch_all(trino_client, sql):
    cur = trino_client.cursor()
    cur.execute(sql)
    return cur.fetchall()


def test_trino_sees_namespace(pyiceberg, trino_client, namespace):
    pyiceberg.create_table(f"{namespace}.t", schema=basic_schema())
    rows = _fetch_all(trino_client, "SHOW SCHEMAS FROM iceberg")
    schemas = [r[0] for r in rows]
    assert namespace in schemas


def test_trino_lists_tables(pyiceberg, trino_client, namespace):
    pyiceberg.create_table(f"{namespace}.t1", schema=basic_schema())
    pyiceberg.create_table(f"{namespace}.t2", schema=basic_schema())

    rows = _fetch_all(trino_client, f"SHOW TABLES FROM iceberg.{namespace}")
    names = sorted(r[0] for r in rows)
    assert names == ["t1", "t2"]


@pytest.mark.regression
@pytest.mark.xfail(
    reason=(
        "Bug: Trino can list tables but cannot read them. Root cause: "
        "proxy's view-not-found 404 returns error type "
        "`NoSuchNamespaceException` (should be `NoSuchViewException`). "
        "Trino's iceberg-rest connector, on a SELECT, calls the view "
        "endpoint first to disambiguate view-vs-table; the "
        "NoSuchNamespaceException response makes it report that the "
        "*namespace* doesn't exist and bail. See RESULTS.md."
    ),
    strict=True,
)
def test_trino_reads_appended_rows(pyiceberg, trino_client, namespace):
    table = pyiceberg.create_table(f"{namespace}.t", schema=basic_schema())
    table.append(basic_arrow_rows([1, 2, 3]))

    rows = _fetch_all(
        trino_client, f"SELECT id, v FROM iceberg.{namespace}.t ORDER BY id"
    )
    assert rows == [(1, "v1"), (2, "v2"), (3, "v3")]


@pytest.mark.regression
@pytest.mark.xfail(reason="Same root cause: NoSuchViewException type", strict=True)
def test_trino_count_after_multiple_appends(pyiceberg, trino_client, namespace):
    table = pyiceberg.create_table(f"{namespace}.t", schema=basic_schema())
    for batch in ([1, 2], [3, 4], [5, 6, 7]):
        table.append(basic_arrow_rows(batch))

    rows = _fetch_all(trino_client, f"SELECT count(*) FROM iceberg.{namespace}.t")
    assert rows[0][0] == 7


@pytest.mark.regression
@pytest.mark.xfail(reason="Same root cause: NoSuchViewException type", strict=True)
def test_trino_reads_after_delete(pyiceberg, trino_client, namespace):
    from pyiceberg.expressions import EqualTo

    table = pyiceberg.create_table(f"{namespace}.t", schema=basic_schema())
    table.append(basic_arrow_rows([1, 2, 3, 4, 5]))
    table.delete(delete_filter=EqualTo("id", 3))

    rows = _fetch_all(
        trino_client, f"SELECT id FROM iceberg.{namespace}.t ORDER BY id"
    )
    ids = [r[0] for r in rows]
    assert ids == [1, 2, 4, 5]


@pytest.mark.regression
@pytest.mark.xfail(reason="Same root cause: NoSuchViewException type", strict=True)
def test_trino_reads_after_overwrite(pyiceberg, trino_client, namespace):
    table = pyiceberg.create_table(f"{namespace}.t", schema=basic_schema())
    table.append(basic_arrow_rows([1, 2, 3]))
    table.overwrite(basic_arrow_rows([100, 200]))

    rows = _fetch_all(
        trino_client, f"SELECT id FROM iceberg.{namespace}.t ORDER BY id"
    )
    ids = [r[0] for r in rows]
    assert ids == [100, 200]


@pytest.mark.regression
@pytest.mark.xfail(reason="Same root cause: NoSuchViewException type", strict=True)
def test_trino_describe_table(pyiceberg, trino_client, namespace):
    pyiceberg.create_table(f"{namespace}.t", schema=basic_schema())
    rows = _fetch_all(trino_client, f"DESCRIBE iceberg.{namespace}.t")
    names = sorted(r[0] for r in rows)
    assert names == ["id", "v"]


@pytest.mark.regression
@pytest.mark.xfail(reason="Same root cause: NoSuchViewException type", strict=True)
def test_trino_aggregates(pyiceberg, trino_client, namespace):
    table = pyiceberg.create_table(f"{namespace}.t", schema=basic_schema())
    table.append(basic_arrow_rows([1, 2, 3, 4, 5]))

    rows = _fetch_all(
        trino_client,
        f"SELECT count(*), sum(id), min(id), max(id) FROM iceberg.{namespace}.t",
    )
    assert rows[0] == (5, 15, 1, 5)

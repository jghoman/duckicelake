"""DuckLake-direct write path: a DuckDB session ATTACHes the DuckLake
catalog bypassing the REST proxy entirely, INSERTs rows, and we verify
that an Iceberg REST reader subsequently sees them.

This is the "hybrid write model" headline from the README. The
LISTEN/NOTIFY path is what makes this work: the proxy listens for
new DuckLake snapshots and materialises Iceberg metadata on S3 so
the next LoadTable sees the writes."""
from __future__ import annotations

import time

import pyarrow as pa
import pytest
from pyiceberg.schema import Schema
from pyiceberg.types import IntegerType, LongType, NestedField, StringType

from _lib.factories import basic_arrow_rows, basic_schema


pytestmark = [pytest.mark.client_pyiceberg, pytest.mark.client_duckdb]


def _wait_for_visibility(catalog, ident, expected_count, *, timeout_s=10.0):
    """Poll LoadTable until rows match expected. Returns final row count."""
    deadline = time.monotonic() + timeout_s
    last = None
    while time.monotonic() < deadline:
        try:
            t = catalog.load_table(ident)
            snap = t.current_snapshot()
            if snap is None:
                last = 0
            else:
                last = t.scan().to_arrow().num_rows
            if last == expected_count:
                return last
        except Exception:
            pass
        time.sleep(0.2)
    return last


def test_rest_write_visible_via_rest(pyiceberg, namespace):
    """Sanity: REST write → REST read."""
    table = pyiceberg.create_table(f"{namespace}.t", schema=basic_schema())
    table.append(basic_arrow_rows([1, 2, 3]))
    fresh = pyiceberg.load_table(f"{namespace}.t")
    assert fresh.scan().to_arrow().num_rows == 3


def test_ducklake_direct_insert_visible_via_rest_load_table(
    pyiceberg, duckdb_ducklake_no_inlining, namespace
):
    """The headline test: a DuckLake-direct INSERT becomes visible to an
    Iceberg REST reader within the SLO (~1s per README, we allow ~10s
    here to absorb CI jitter).

    Uses `duckdb_ducklake_no_inlining` — the proxy's recommended
    ATTACH that disables data inlining. Inlining-on case is exercised
    in `test_ducklake_direct_small_insert_inlining_sharp_edge`."""
    # Create the table via REST first so the schema exists.
    pyiceberg.create_table(
        f"{namespace}.t",
        schema=Schema(
            NestedField(1, "id", IntegerType(), required=True),
            NestedField(2, "v", StringType(), required=False),
        ),
    )

    # Insert via DuckLake direct. Schema name + table name come from
    # the namespace + 't'. DuckLake stores tables under `lake.<ns>.t`.
    duckdb_ducklake_no_inlining.execute(
        f'INSERT INTO lake."{namespace}".t VALUES '
        f"(1, 'a'), (2, 'b'), (3, 'c'), (4, 'd'), (5, 'e'), "
        f"(6, 'f'), (7, 'g'), (8, 'h'), (9, 'i'), (10, 'j')"
    )

    rows = _wait_for_visibility(pyiceberg, f"{namespace}.t", 10, timeout_s=10.0)
    assert rows == 10, (
        f"DuckLake-direct INSERT did not become visible via REST within "
        f"timeout — got {rows} rows, expected 10."
    )


@pytest.mark.regression
def test_ducklake_direct_small_insert_inlining_sharp_edge(
    pyiceberg, duckdb_ducklake, namespace
):
    """summary.md sharp edge: a tiny INSERT may be inlined by DuckLake
    into the catalog tables rather than written as a Parquet file. The
    proxy's materialise path walks `ducklake_data_file` and sees
    nothing, so the rows are invisible to Iceberg readers until
    DuckLake later flushes.

    With duckicelake's recommended ATTACH (`DATA_INLINING_ROW_LIMIT 0`),
    this doesn't happen. But the `duckdb_ducklake` factory deliberately
    uses defaults to exercise it.

    Pin the *current* behavior: a 2-row insert may not be visible
    promptly. When the proxy gains an inlined-data projection (or
    DuckLake stops inlining by default), this test flips."""
    pyiceberg.create_table(
        f"{namespace}.t",
        schema=Schema(NestedField(1, "id", LongType(), required=True)),
    )

    duckdb_ducklake.execute(
        f"INSERT INTO lake.\"{namespace}\".t VALUES (1), (2)"
    )

    rows = _wait_for_visibility(pyiceberg, f"{namespace}.t", 2, timeout_s=3.0)
    # We can't strictly assert it's invisible — small inserts MAY still
    # produce a Parquet file depending on DuckLake's exact threshold.
    # Pin whichever the proxy does today and surface a behavior change.
    if rows == 2:
        # Inlining didn't kick in (or DuckLake changed defaults). Note
        # in the test record that this is the OK case for now.
        return
    # Otherwise, the rows are stuck in `ducklake_inlined_data_*` and
    # invisible to Iceberg. Record the finding.
    pytest.xfail(
        f"Inlining sharp edge confirmed: {rows} rows visible via REST "
        f"after a small DuckLake-direct INSERT (expected 2)."
    )


def test_interleaved_rest_and_ducklake_direct_writes(
    pyiceberg, duckdb_ducklake_no_inlining, namespace
):
    """Mix the two write paths. End state: union of both sets of rows,
    visible from REST."""
    table = pyiceberg.create_table(
        f"{namespace}.t",
        schema=Schema(NestedField(1, "id", LongType(), required=True)),
    )

    arrow_schema = pa.schema([pa.field("id", pa.int64(), nullable=False)])
    table.append(pa.Table.from_pydict({"id": list(range(1, 21))}, schema=arrow_schema))

    duckdb_ducklake_no_inlining.execute(
        f"INSERT INTO lake.\"{namespace}\".t SELECT range FROM range(21, 41)"
    )

    rows = _wait_for_visibility(pyiceberg, f"{namespace}.t", 40, timeout_s=10.0)
    assert rows == 40, f"interleaved writes — got {rows}, expected 40"

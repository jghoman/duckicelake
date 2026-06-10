"""End-to-end partition pruning verification.

Setup: create a partitioned table, write data such that each partition
value lands in a separate file. Query with a partition predicate.
Assert that `scan().plan_files()` returns *fewer* files than the
unfiltered scan.

If the proxy's per-file partition values in the manifest are correct,
PyIceberg's scan planner will prune. If they're wrong (or missing),
the planner reads everything."""
from __future__ import annotations

import datetime as _dt

import pyarrow as pa
import pytest
from pyiceberg.expressions import EqualTo, GreaterThanOrEqual
from pyiceberg.schema import Schema
from pyiceberg.types import (
    LongType,
    NestedField,
    StringType,
    TimestampType,
)


pytestmark = pytest.mark.client_pyiceberg


def _set_partition_spec(http_client, catalog_name, ns, table, fields):
    """Use direct REST with the old action name (see RESULTS.md for
    `add-spec` vs `add-partition-spec` drift)."""
    return http_client.post(
        f"/v1/{catalog_name}/namespaces/{ns}/tables/{table}",
        json={
            "requirements": [],
            "updates": [
                {
                    "action": "add-partition-spec",
                    "spec": {"spec-id": 1, "fields": fields},
                },
                {"action": "set-default-spec", "spec-id": 1},
            ],
        },
    )


def test_identity_partition_prunes(pyiceberg, http_client, catalog_name, namespace):
    schema = Schema(
        NestedField(1, "id", LongType(), required=True),
        NestedField(2, "country", StringType(), required=False),
    )
    pyiceberg.create_table(f"{namespace}.t", schema=schema)
    _set_partition_spec(
        http_client, catalog_name, namespace, "t",
        [{"name": "country", "source-id": 2,
          "field-id": 1000, "transform": "identity"}],
    ).raise_for_status()

    table = pyiceberg.load_table(f"{namespace}.t")
    arrow_schema = pa.schema([
        pa.field("id", pa.int64(), nullable=False),
        pa.field("country", pa.string(), nullable=True),
    ])
    for country in ("US", "CA", "MX"):
        table.append(
            pa.Table.from_pydict(
                {"id": [1, 2, 3], "country": [country] * 3},
                schema=arrow_schema,
            )
        )

    fresh = pyiceberg.load_table(f"{namespace}.t")
    all_files = list(fresh.scan().plan_files())
    pruned = list(fresh.scan(row_filter=EqualTo("country", "US")).plan_files())

    assert len(all_files) >= 3
    assert len(pruned) < len(all_files), (
        f"no pruning happened: scan with country=US planned "
        f"{len(pruned)} files out of {len(all_files)}"
    )
    # Strictly: pruned should be exactly the US partition (1 file in
    # the simple case where each append produced one file).
    assert len(pruned) == 1


@pytest.mark.regression
@pytest.mark.xfail(
    reason=(
        "Bug under investigation: writing a `day`-partitioned table "
        "produces `Invalid partition value` error on commit. PyIceberg "
        "writes the file under `ts_day=2026-06-01/` (ISO date form) but "
        "Iceberg spec stores `day` as int days-since-epoch; the proxy "
        "may be validating wrong. Needs baseline differential. See "
        "RESULTS.md."
    ),
    strict=True,
)
def test_day_partition_prunes(pyiceberg, http_client, catalog_name, namespace):
    schema = Schema(
        NestedField(1, "id", LongType(), required=True),
        NestedField(2, "ts", TimestampType(), required=False),
    )
    pyiceberg.create_table(f"{namespace}.t", schema=schema)
    _set_partition_spec(
        http_client, catalog_name, namespace, "t",
        [{"name": "ts_day", "source-id": 2,
          "field-id": 1000, "transform": "day"}],
    ).raise_for_status()

    table = pyiceberg.load_table(f"{namespace}.t")
    arrow_schema = pa.schema([
        pa.field("id", pa.int64(), nullable=False),
        pa.field("ts", pa.timestamp("us"), nullable=True),
    ])
    for day in (1, 2, 3, 4, 5):
        ts = _dt.datetime(2026, 6, day, 12, 0, 0)
        table.append(
            pa.Table.from_pydict(
                {"id": [day], "ts": [ts]}, schema=arrow_schema,
            )
        )

    fresh = pyiceberg.load_table(f"{namespace}.t")
    all_files = list(fresh.scan().plan_files())
    cutoff = _dt.datetime(2026, 6, 4)
    pruned = list(
        fresh.scan(row_filter=GreaterThanOrEqual("ts", cutoff)).plan_files()
    )

    assert len(all_files) >= 5
    assert len(pruned) < len(all_files), (
        f"no pruning on day partition: planned {len(pruned)} of "
        f"{len(all_files)}"
    )
    assert len(pruned) == 2  # days 4 and 5


@pytest.mark.regression
@pytest.mark.xfail(
    reason=(
        "Bug under investigation: writing a `bucket`-partitioned table "
        "produces the same `Invalid partition value` shape as the "
        "day-partition case. Needs baseline differential. See RESULTS.md."
    ),
    strict=True,
)
def test_bucket_partition_prunes(pyiceberg, http_client, catalog_name, namespace):
    schema = Schema(
        NestedField(1, "id", LongType(), required=True),
        NestedField(2, "country", StringType(), required=False),
    )
    pyiceberg.create_table(f"{namespace}.t", schema=schema)
    _set_partition_spec(
        http_client, catalog_name, namespace, "t",
        [{"name": "country_bucket", "source-id": 2,
          "field-id": 1000, "transform": "bucket[4]"}],
    ).raise_for_status()

    table = pyiceberg.load_table(f"{namespace}.t")
    arrow_schema = pa.schema([
        pa.field("id", pa.int64(), nullable=False),
        pa.field("country", pa.string(), nullable=True),
    ])
    for cc in ("US", "CA", "MX", "DE", "FR", "BR", "ES", "IT"):
        table.append(
            pa.Table.from_pydict(
                {"id": [1], "country": [cc]}, schema=arrow_schema,
            )
        )

    fresh = pyiceberg.load_table(f"{namespace}.t")
    all_files = list(fresh.scan().plan_files())
    pruned = list(fresh.scan(row_filter=EqualTo("country", "US")).plan_files())

    assert len(all_files) >= 4
    # Pruning on a bucket value: at most files in the bucket containing "US"
    assert len(pruned) < len(all_files)


def test_no_filter_reads_everything(pyiceberg, http_client, catalog_name, namespace):
    """Without a row filter, the planner should hit every partition."""
    schema = Schema(
        NestedField(1, "id", LongType(), required=True),
        NestedField(2, "country", StringType(), required=False),
    )
    pyiceberg.create_table(f"{namespace}.t", schema=schema)
    _set_partition_spec(
        http_client, catalog_name, namespace, "t",
        [{"name": "country", "source-id": 2,
          "field-id": 1000, "transform": "identity"}],
    ).raise_for_status()

    table = pyiceberg.load_table(f"{namespace}.t")
    arrow_schema = pa.schema([
        pa.field("id", pa.int64(), nullable=False),
        pa.field("country", pa.string(), nullable=True),
    ])
    for cc in ("A", "B", "C"):
        table.append(pa.Table.from_pydict({"id": [1], "country": [cc]}, schema=arrow_schema))

    fresh = pyiceberg.load_table(f"{namespace}.t")
    files = list(fresh.scan().plan_files())
    assert len(files) == 3


def test_partition_filter_correctness(pyiceberg, http_client, catalog_name, namespace):
    """Pruning is correct only if the rows that come out match the
    filter. Verify the planner doesn't skip files it should have read."""
    schema = Schema(
        NestedField(1, "id", LongType(), required=True),
        NestedField(2, "country", StringType(), required=False),
    )
    pyiceberg.create_table(f"{namespace}.t", schema=schema)
    _set_partition_spec(
        http_client, catalog_name, namespace, "t",
        [{"name": "country", "source-id": 2,
          "field-id": 1000, "transform": "identity"}],
    ).raise_for_status()

    table = pyiceberg.load_table(f"{namespace}.t")
    arrow_schema = pa.schema([
        pa.field("id", pa.int64(), nullable=False),
        pa.field("country", pa.string(), nullable=True),
    ])
    for cc, ids in (("US", [1, 2]), ("CA", [3]), ("MX", [4, 5, 6])):
        table.append(
            pa.Table.from_pydict(
                {"id": ids, "country": [cc] * len(ids)},
                schema=arrow_schema,
            )
        )

    fresh = pyiceberg.load_table(f"{namespace}.t")
    rows = fresh.scan(row_filter=EqualTo("country", "MX")).to_arrow()
    assert sorted(rows.column("id").to_pylist()) == [4, 5, 6]

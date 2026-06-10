"""Small helpers for building tables with known shape.

Use these to keep individual tests focused on what they're verifying
rather than on setup boilerplate. Reach for inline construction when
the test needs a non-standard shape.
"""
from __future__ import annotations

import pyarrow as pa
from pyiceberg.schema import Schema
from pyiceberg.types import (
    IntegerType,
    LongType,
    NestedField,
    StringType,
    TimestampType,
)


def basic_schema() -> Schema:
    """Two columns: required `id: int`, optional `v: string`."""
    return Schema(
        NestedField(1, "id", IntegerType(), required=True),
        NestedField(2, "v", StringType(), required=False),
    )


def basic_arrow_schema() -> pa.Schema:
    return pa.schema(
        [
            pa.field("id", pa.int32(), nullable=False),
            pa.field("v", pa.string(), nullable=True),
        ]
    )


def basic_arrow_rows(ids: list[int], vs: list[str | None] | None = None) -> pa.Table:
    if vs is None:
        vs = [f"v{i}" for i in ids]
    return pa.Table.from_pydict({"id": ids, "v": vs}, schema=basic_arrow_schema())


def partitioned_schema() -> Schema:
    """For partition / pruning tests."""
    return Schema(
        NestedField(1, "id", LongType(), required=True),
        NestedField(2, "country", StringType(), required=False),
        NestedField(3, "ts", TimestampType(), required=False),
    )


def partitioned_arrow_schema() -> pa.Schema:
    return pa.schema(
        [
            pa.field("id", pa.int64(), nullable=False),
            pa.field("country", pa.string(), nullable=True),
            pa.field("ts", pa.timestamp("us"), nullable=True),
        ]
    )

"""Positive round-trip of nested-type schemas against the baseline
reference catalog.

Why this exists: every nested-type test against duckicelake xfails on
LoadTable because the response carries `"type": "list"` (bare string)
instead of the spec nested-type object — so we never reach the
scan-back step. This file proves that "if the schema were serialized
correctly, the write→scan round-trip would work end-to-end."

If these pass against baseline but fail against duckicelake, the
duckicelake bug is squarely in serialisation. If these fail against
baseline too, the finding is broader than we thought."""
from __future__ import annotations

import secrets

import pyarrow as pa
import pytest
from pyiceberg.schema import Schema
from pyiceberg.types import (
    IntegerType,
    ListType,
    LongType,
    MapType,
    NestedField,
    StringType,
    StructType,
)


def _ns(catalog, prefix="diffnest"):
    ns = f"{prefix}_{secrets.token_hex(3)}"
    catalog.create_namespace(ns)
    return ns


def _teardown(catalog, ns):
    try:
        for ident in catalog.list_tables(ns):
            try:
                catalog.drop_table(ident)
            except Exception:
                pass
        catalog.drop_namespace(ns)
    except Exception:
        pass


def test_baseline_list_of_int_roundtrip(baseline_pyiceberg):
    ns = _ns(baseline_pyiceberg)
    try:
        schema = Schema(
            NestedField(
                1, "tags",
                ListType(element_id=2, element_type=IntegerType(), element_required=False),
                required=False,
            ),
        )
        table = baseline_pyiceberg.create_table(f"{ns}.t", schema=schema)
        arrow_schema = pa.schema([
            pa.field("tags", pa.list_(pa.int32()), nullable=True),
        ])
        rows = pa.Table.from_pydict(
            {"tags": [[1, 2, 3], [], [9, 99]]},
            schema=arrow_schema,
        )
        table.append(rows)

        fresh = baseline_pyiceberg.load_table(f"{ns}.t")
        out = fresh.scan().to_arrow().column("tags").to_pylist()
        assert out == [[1, 2, 3], [], [9, 99]]
    finally:
        _teardown(baseline_pyiceberg, ns)


def test_baseline_list_of_string_roundtrip(baseline_pyiceberg):
    ns = _ns(baseline_pyiceberg)
    try:
        schema = Schema(
            NestedField(
                1, "labels",
                ListType(element_id=2, element_type=StringType(), element_required=False),
                required=False,
            ),
        )
        table = baseline_pyiceberg.create_table(f"{ns}.t", schema=schema)
        arrow_schema = pa.schema([
            pa.field("labels", pa.list_(pa.string()), nullable=True),
        ])
        rows = pa.Table.from_pydict({"labels": [["a", "b"], ["c"]]}, schema=arrow_schema)
        table.append(rows)

        fresh = baseline_pyiceberg.load_table(f"{ns}.t")
        out = fresh.scan().to_arrow().column("labels").to_pylist()
        assert out == [["a", "b"], ["c"]]
    finally:
        _teardown(baseline_pyiceberg, ns)


def test_baseline_struct_roundtrip(baseline_pyiceberg):
    ns = _ns(baseline_pyiceberg)
    try:
        schema = Schema(
            NestedField(
                1, "addr",
                StructType(
                    NestedField(2, "city", StringType(), required=False),
                    NestedField(3, "zip", IntegerType(), required=False),
                ),
                required=False,
            ),
        )
        table = baseline_pyiceberg.create_table(f"{ns}.t", schema=schema)
        arrow_schema = pa.schema([
            pa.field(
                "addr",
                pa.struct([
                    pa.field("city", pa.string(), nullable=True),
                    pa.field("zip", pa.int32(), nullable=True),
                ]),
                nullable=True,
            ),
        ])
        rows = pa.Table.from_pydict(
            {"addr": [
                {"city": "SF", "zip": 94110},
                {"city": "NYC", "zip": 10001},
            ]},
            schema=arrow_schema,
        )
        table.append(rows)

        fresh = baseline_pyiceberg.load_table(f"{ns}.t")
        out = fresh.scan().to_arrow().column("addr").to_pylist()
        assert out == [
            {"city": "SF", "zip": 94110},
            {"city": "NYC", "zip": 10001},
        ]
    finally:
        _teardown(baseline_pyiceberg, ns)


def test_baseline_map_string_long_roundtrip(baseline_pyiceberg):
    ns = _ns(baseline_pyiceberg)
    try:
        schema = Schema(
            NestedField(
                1, "props",
                MapType(
                    key_id=2, key_type=StringType(),
                    value_id=3, value_type=LongType(),
                    value_required=False,
                ),
                required=False,
            ),
        )
        table = baseline_pyiceberg.create_table(f"{ns}.t", schema=schema)
        arrow_schema = pa.schema([
            pa.field("props", pa.map_(pa.string(), pa.int64()), nullable=True),
        ])
        rows = pa.Table.from_pydict(
            {"props": [[("a", 1), ("b", 2)], [("k", 42)]]},
            schema=arrow_schema,
        )
        table.append(rows)

        fresh = baseline_pyiceberg.load_table(f"{ns}.t")
        out = fresh.scan().to_arrow().column("props").to_pylist()
        assert out == [[("a", 1), ("b", 2)], [("k", 42)]]
    finally:
        _teardown(baseline_pyiceberg, ns)

"""Nested type round-trip: struct, list, map."""
from __future__ import annotations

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


_XFAIL_REASON = (
    "Bug: proxy returns nested-type fields with `type` as a bare string "
    "(e.g. `\"type\": \"list\"`) instead of the Iceberg-spec nested-type "
    "object. PyIceberg's strict validator rejects every LoadTable. "
    "Affects ALL nested types: struct, list, map. See RESULTS.md."
)


pytestmark = [
    pytest.mark.client_pyiceberg,
    pytest.mark.regression,
    pytest.mark.xfail(reason=_XFAIL_REASON, strict=True, raises=Exception),
]


def test_struct(pyiceberg, namespace):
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
    table = pyiceberg.create_table(f"{namespace}.t", schema=schema)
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
    fresh = pyiceberg.load_table(f"{namespace}.t")
    out = fresh.scan().to_arrow().column("addr").to_pylist()
    assert out == [
        {"city": "SF", "zip": 94110},
        {"city": "NYC", "zip": 10001},
    ]


def test_list_of_ints(pyiceberg, namespace):
    schema = Schema(
        NestedField(
            1, "tags",
            ListType(element_id=2, element_type=IntegerType(), element_required=False),
            required=False,
        ),
    )
    table = pyiceberg.create_table(f"{namespace}.t", schema=schema)
    arrow_schema = pa.schema([
        pa.field("tags", pa.list_(pa.int32()), nullable=True),
    ])
    rows = pa.Table.from_pydict(
        {"tags": [[1, 2, 3], [], [9]]},
        schema=arrow_schema,
    )
    table.append(rows)
    fresh = pyiceberg.load_table(f"{namespace}.t")
    out = fresh.scan().to_arrow().column("tags").to_pylist()
    assert out == [[1, 2, 3], [], [9]]


def test_list_of_strings(pyiceberg, namespace):
    schema = Schema(
        NestedField(
            1, "labels",
            ListType(element_id=2, element_type=StringType(), element_required=False),
            required=False,
        ),
    )
    table = pyiceberg.create_table(f"{namespace}.t", schema=schema)
    arrow_schema = pa.schema([
        pa.field("labels", pa.list_(pa.string()), nullable=True),
    ])
    rows = pa.Table.from_pydict(
        {"labels": [["a", "b"], ["c"]]},
        schema=arrow_schema,
    )
    table.append(rows)
    fresh = pyiceberg.load_table(f"{namespace}.t")
    out = fresh.scan().to_arrow().column("labels").to_pylist()
    assert out == [["a", "b"], ["c"]]


def test_map_string_long(pyiceberg, namespace):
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
    table = pyiceberg.create_table(f"{namespace}.t", schema=schema)
    arrow_schema = pa.schema([
        pa.field("props", pa.map_(pa.string(), pa.int64()), nullable=True),
    ])
    rows = pa.Table.from_pydict(
        {"props": [
            [("a", 1), ("b", 2)],
            [("k", 42)],
        ]},
        schema=arrow_schema,
    )
    table.append(rows)
    fresh = pyiceberg.load_table(f"{namespace}.t")
    out = fresh.scan().to_arrow().column("props").to_pylist()
    assert out == [[("a", 1), ("b", 2)], [("k", 42)]]


def test_struct_in_list(pyiceberg, namespace):
    """List of structs — common shape for repeated records."""
    schema = Schema(
        NestedField(
            1, "items",
            ListType(
                element_id=2,
                element_type=StructType(
                    NestedField(3, "id", IntegerType(), required=False),
                    NestedField(4, "name", StringType(), required=False),
                ),
                element_required=False,
            ),
            required=False,
        ),
    )
    table = pyiceberg.create_table(f"{namespace}.t", schema=schema)
    arrow_schema = pa.schema([
        pa.field(
            "items",
            pa.list_(pa.struct([
                pa.field("id", pa.int32(), nullable=True),
                pa.field("name", pa.string(), nullable=True),
            ])),
            nullable=True,
        ),
    ])
    rows = pa.Table.from_pydict(
        {"items": [
            [{"id": 1, "name": "a"}, {"id": 2, "name": "b"}],
            [],
        ]},
        schema=arrow_schema,
    )
    table.append(rows)
    fresh = pyiceberg.load_table(f"{namespace}.t")
    out = fresh.scan().to_arrow().column("items").to_pylist()
    assert out == [
        [{"id": 1, "name": "a"}, {"id": 2, "name": "b"}],
        [],
    ]

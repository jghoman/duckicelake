"""Primitive type write→read round-trip via PyIceberg.

One test per Iceberg primitive type. Each test:
  1. Creates a table with the type as the column type.
  2. Appends a known set of values (including edge cases).
  3. Scans back via PyIceberg.
  4. Asserts the values come back byte-for-byte equal."""
from __future__ import annotations

import datetime as _dt
import decimal as _dec
import uuid as _uuid

import pyarrow as pa
import pytest
from pyiceberg.schema import Schema
from pyiceberg.types import (
    BinaryType,
    BooleanType,
    DateType,
    DecimalType,
    DoubleType,
    FixedType,
    FloatType,
    IntegerType,
    LongType,
    NestedField,
    StringType,
    TimestampType,
    TimestamptzType,
    TimeType,
    UUIDType,
)


pytestmark = pytest.mark.client_pyiceberg


def _table_with(pyiceberg, ident, iceberg_type, *, required=True):
    return pyiceberg.create_table(
        ident,
        schema=Schema(NestedField(1, "v", iceberg_type, required=required)),
    )


def _roundtrip(pyiceberg, table_ident, arrow_field, values):
    """Write `values` into the table, scan back, return the pylist."""
    schema = pa.schema([arrow_field])
    rows = pa.Table.from_pydict({arrow_field.name: values}, schema=schema)
    pyiceberg.load_table(table_ident).append(rows)
    fresh = pyiceberg.load_table(table_ident)
    return fresh.scan().to_arrow().column(arrow_field.name).to_pylist()


def test_boolean(pyiceberg, namespace):
    _table_with(pyiceberg, f"{namespace}.t", BooleanType())
    out = _roundtrip(
        pyiceberg, f"{namespace}.t",
        pa.field("v", pa.bool_(), nullable=False),
        [True, False, True],
    )
    assert out == [True, False, True]


def test_int(pyiceberg, namespace):
    _table_with(pyiceberg, f"{namespace}.t", IntegerType())
    out = _roundtrip(
        pyiceberg, f"{namespace}.t",
        pa.field("v", pa.int32(), nullable=False),
        [-(2**31), -1, 0, 1, 2**31 - 1],
    )
    assert out == [-(2**31), -1, 0, 1, 2**31 - 1]


def test_long(pyiceberg, namespace):
    _table_with(pyiceberg, f"{namespace}.t", LongType())
    out = _roundtrip(
        pyiceberg, f"{namespace}.t",
        pa.field("v", pa.int64(), nullable=False),
        [-(2**63), -1, 0, 1, 2**63 - 1],
    )
    assert out == [-(2**63), -1, 0, 1, 2**63 - 1]


def test_float(pyiceberg, namespace):
    _table_with(pyiceberg, f"{namespace}.t", FloatType())
    out = _roundtrip(
        pyiceberg, f"{namespace}.t",
        pa.field("v", pa.float32(), nullable=False),
        [0.0, 1.5, -1.5, 1e6],
    )
    assert out == pytest.approx([0.0, 1.5, -1.5, 1e6])


def test_double(pyiceberg, namespace):
    _table_with(pyiceberg, f"{namespace}.t", DoubleType())
    out = _roundtrip(
        pyiceberg, f"{namespace}.t",
        pa.field("v", pa.float64(), nullable=False),
        [0.0, 1.5, -1.5, 1.23456789012345e10],
    )
    assert out == pytest.approx([0.0, 1.5, -1.5, 1.23456789012345e10])


@pytest.mark.parametrize("precision,scale", [(9, 2), (18, 6), (38, 10)])
def test_decimal(pyiceberg, namespace, precision, scale):
    _table_with(pyiceberg, f"{namespace}.t", DecimalType(precision, scale))
    values = [
        _dec.Decimal("0.00"),
        _dec.Decimal("123.45"),
        _dec.Decimal("-999.99"),
    ]
    # Scale values to fit the test's precision/scale.
    quant = _dec.Decimal(10) ** -scale
    values = [v.quantize(quant) for v in values]
    out = _roundtrip(
        pyiceberg, f"{namespace}.t",
        pa.field("v", pa.decimal128(precision, scale), nullable=False),
        values,
    )
    assert out == values


def test_date(pyiceberg, namespace):
    _table_with(pyiceberg, f"{namespace}.t", DateType())
    values = [
        _dt.date(1970, 1, 1),
        _dt.date(2026, 6, 9),
        _dt.date(9999, 12, 31),
    ]
    out = _roundtrip(
        pyiceberg, f"{namespace}.t",
        pa.field("v", pa.date32(), nullable=False),
        values,
    )
    assert out == values


def test_time(pyiceberg, namespace):
    _table_with(pyiceberg, f"{namespace}.t", TimeType())
    values = [_dt.time(0, 0, 0), _dt.time(12, 34, 56), _dt.time(23, 59, 59, 999999)]
    out = _roundtrip(
        pyiceberg, f"{namespace}.t",
        pa.field("v", pa.time64("us"), nullable=False),
        values,
    )
    assert out == values


def test_timestamp(pyiceberg, namespace):
    _table_with(pyiceberg, f"{namespace}.t", TimestampType())
    values = [
        _dt.datetime(1970, 1, 1, 0, 0, 0),
        _dt.datetime(2026, 6, 9, 12, 30, 45, 123456),
    ]
    out = _roundtrip(
        pyiceberg, f"{namespace}.t",
        pa.field("v", pa.timestamp("us"), nullable=False),
        values,
    )
    assert out == values


def test_timestamptz(pyiceberg, namespace):
    _table_with(pyiceberg, f"{namespace}.t", TimestamptzType())
    values = [
        _dt.datetime(1970, 1, 1, 0, 0, 0, tzinfo=_dt.timezone.utc),
        _dt.datetime(2026, 6, 9, 12, 30, 45, 123456, tzinfo=_dt.timezone.utc),
    ]
    out = _roundtrip(
        pyiceberg, f"{namespace}.t",
        pa.field("v", pa.timestamp("us", tz="UTC"), nullable=False),
        values,
    )
    assert out == values


def test_string(pyiceberg, namespace):
    _table_with(pyiceberg, f"{namespace}.t", StringType())
    values = ["", "hello", "iceberg ❄️", "中文", "👋🌍"]
    out = _roundtrip(
        pyiceberg, f"{namespace}.t",
        pa.field("v", pa.string(), nullable=False),
        values,
    )
    assert out == values


def test_binary(pyiceberg, namespace):
    _table_with(pyiceberg, f"{namespace}.t", BinaryType())
    values = [b"", b"\x00", b"\x00\x01\x02", b"\xff" * 32]
    out = _roundtrip(
        pyiceberg, f"{namespace}.t",
        pa.field("v", pa.binary(), nullable=False),
        values,
    )
    assert out == values


@pytest.mark.regression
@pytest.mark.xfail(
    reason=(
        "PyIceberg UUIDType write path mismatches the natural "
        "`pa.binary(16)` arrow form. The proxy correctly reports "
        "`type: uuid` in the schema; the write-side conversion is "
        "where it breaks. Probably a PyIceberg writer quirk rather "
        "than a proxy bug, but pin the current failure shape so any "
        "future fix surfaces. See RESULTS.md."
    ),
    strict=True,
    raises=Exception,
)
def test_uuid(pyiceberg, namespace):
    _table_with(pyiceberg, f"{namespace}.t", UUIDType())
    values = [
        _uuid.UUID("00000000-0000-0000-0000-000000000000"),
        _uuid.UUID("12345678-1234-5678-1234-567812345678"),
        _uuid.uuid4(),
    ]
    out = _roundtrip(
        pyiceberg, f"{namespace}.t",
        pa.field("v", pa.binary(16), nullable=False),
        [v.bytes for v in values],
    )
    assert [_uuid.UUID(bytes=b) for b in out] == values


@pytest.mark.regression
@pytest.mark.xfail(
    reason=(
        "Proxy collapses `FixedType(N)` to plain `binary`, losing the "
        "fixed-length constraint. Verified by direct httpx: schema "
        "after CREATE returns `type: binary`, not `type: fixed[16]`. "
        "Real type-translation bug in the proxy. See RESULTS.md."
    ),
    strict=True,
    raises=Exception,
)
def test_fixed_16(pyiceberg, namespace):
    _table_with(pyiceberg, f"{namespace}.t", FixedType(16))
    values = [b"\x00" * 16, b"\xff" * 16, b"hello, fixed!!!!"]
    assert all(len(v) == 16 for v in values)
    out = _roundtrip(
        pyiceberg, f"{namespace}.t",
        pa.field("v", pa.binary(16), nullable=False),
        values,
    )
    assert out == values


def test_optional_with_nulls(pyiceberg, namespace):
    _table_with(pyiceberg, f"{namespace}.t", LongType(), required=False)
    schema = pa.schema([pa.field("v", pa.int64(), nullable=True)])
    rows = pa.Table.from_pydict({"v": [1, None, 3, None, 5]}, schema=schema)
    pyiceberg.load_table(f"{namespace}.t").append(rows)
    fresh = pyiceberg.load_table(f"{namespace}.t")
    out = fresh.scan().to_arrow().column("v").to_pylist()
    assert out == [1, None, 3, None, 5]

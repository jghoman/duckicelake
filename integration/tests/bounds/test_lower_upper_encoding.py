"""Hex-level verification of Iceberg-spec `lower_bounds` / `upper_bounds`
binary encoding per primitive type.

Encoding rules (Iceberg spec):
- int        : 4 bytes  little-endian, two's complement
- long       : 8 bytes  little-endian, two's complement
- float      : 4 bytes  little-endian, IEEE 754
- double     : 8 bytes  little-endian, IEEE 754
- date       : 4 bytes  little-endian, days since 1970-01-01
- timestamp  : 8 bytes  little-endian, microseconds since 1970-01-01
- timestamptz: same as timestamp (timezone is metadata, not value)
- string     : UTF-8 raw bytes
- decimal    : minimal-length big-endian two's complement
- uuid       : 16 bytes big-endian
- bool       : 1 byte (0x00 / 0x01)

Per-file bounds live in the data manifest. We read them via the
PyIceberg-loaded table's `inspect.files()` view, which decodes the
manifest and surfaces `lower_bounds` / `upper_bounds` as dict[int, bytes]
keyed on field-id."""
from __future__ import annotations

import datetime as _dt
import struct

import pyarrow as pa
import pytest
from pyiceberg.schema import Schema
from pyiceberg.types import (
    DateType,
    DoubleType,
    FloatType,
    IntegerType,
    LongType,
    NestedField,
    StringType,
    TimestampType,
)


pytestmark = pytest.mark.client_pyiceberg


def _make_table(pyiceberg, ident, iceberg_type):
    return pyiceberg.create_table(
        ident,
        schema=Schema(NestedField(1, "v", iceberg_type, required=False)),
    )


def _bounds(pyiceberg, ident):
    """Return (lower, upper) bound bytes for field-id 1 of the single
    data file."""
    table = pyiceberg.load_table(ident)
    files_table = table.inspect.files().to_pylist()
    assert len(files_table) >= 1
    f = files_table[0]
    lower = dict(f["lower_bounds"]).get(1)
    upper = dict(f["upper_bounds"]).get(1)
    assert lower is not None and upper is not None
    return lower, upper


def test_int_bounds_little_endian(pyiceberg, namespace):
    _make_table(pyiceberg, f"{namespace}.t", IntegerType())
    pyiceberg.load_table(f"{namespace}.t").append(
        pa.Table.from_pydict(
            {"v": [-1, 42, 1000]},
            schema=pa.schema([pa.field("v", pa.int32(), nullable=True)]),
        )
    )
    lo, hi = _bounds(pyiceberg, f"{namespace}.t")
    assert lo == struct.pack("<i", -1)
    assert hi == struct.pack("<i", 1000)


def test_long_bounds_little_endian(pyiceberg, namespace):
    _make_table(pyiceberg, f"{namespace}.t", LongType())
    pyiceberg.load_table(f"{namespace}.t").append(
        pa.Table.from_pydict(
            {"v": [-(2**40), 0, 2**40]},
            schema=pa.schema([pa.field("v", pa.int64(), nullable=True)]),
        )
    )
    lo, hi = _bounds(pyiceberg, f"{namespace}.t")
    assert lo == struct.pack("<q", -(2**40))
    assert hi == struct.pack("<q", 2**40)


def test_float_bounds_ieee_754_le(pyiceberg, namespace):
    _make_table(pyiceberg, f"{namespace}.t", FloatType())
    pyiceberg.load_table(f"{namespace}.t").append(
        pa.Table.from_pydict(
            {"v": [-1.5, 0.0, 1.5]},
            schema=pa.schema([pa.field("v", pa.float32(), nullable=True)]),
        )
    )
    lo, hi = _bounds(pyiceberg, f"{namespace}.t")
    assert lo == struct.pack("<f", -1.5)
    assert hi == struct.pack("<f", 1.5)


def test_double_bounds_ieee_754_le(pyiceberg, namespace):
    _make_table(pyiceberg, f"{namespace}.t", DoubleType())
    pyiceberg.load_table(f"{namespace}.t").append(
        pa.Table.from_pydict(
            {"v": [-1.25, 0.0, 1.25]},
            schema=pa.schema([pa.field("v", pa.float64(), nullable=True)]),
        )
    )
    lo, hi = _bounds(pyiceberg, f"{namespace}.t")
    assert lo == struct.pack("<d", -1.25)
    assert hi == struct.pack("<d", 1.25)


def test_string_bounds_utf8(pyiceberg, namespace):
    _make_table(pyiceberg, f"{namespace}.t", StringType())
    pyiceberg.load_table(f"{namespace}.t").append(
        pa.Table.from_pydict(
            {"v": ["alpha", "beta", "gamma"]},
            schema=pa.schema([pa.field("v", pa.string(), nullable=True)]),
        )
    )
    lo, hi = _bounds(pyiceberg, f"{namespace}.t")
    # Spec: raw UTF-8. Iceberg truncates long strings for bounds; the
    # short values here should round-trip exactly.
    assert lo == b"alpha"
    assert hi == b"gamma"


def test_date_bounds_days_since_epoch_le(pyiceberg, namespace):
    _make_table(pyiceberg, f"{namespace}.t", DateType())
    epoch = _dt.date(1970, 1, 1)
    dates = [_dt.date(2026, 6, 9), _dt.date(2000, 1, 1)]
    pyiceberg.load_table(f"{namespace}.t").append(
        pa.Table.from_pydict(
            {"v": dates},
            schema=pa.schema([pa.field("v", pa.date32(), nullable=True)]),
        )
    )
    lo, hi = _bounds(pyiceberg, f"{namespace}.t")
    days_lo = (min(dates) - epoch).days
    days_hi = (max(dates) - epoch).days
    assert lo == struct.pack("<i", days_lo)
    assert hi == struct.pack("<i", days_hi)


def test_timestamp_bounds_micros_le(pyiceberg, namespace):
    _make_table(pyiceberg, f"{namespace}.t", TimestampType())
    a = _dt.datetime(2020, 1, 1, 0, 0, 0)
    b = _dt.datetime(2026, 6, 9, 12, 30, 45, 123456)
    pyiceberg.load_table(f"{namespace}.t").append(
        pa.Table.from_pydict(
            {"v": [a, b]},
            schema=pa.schema([pa.field("v", pa.timestamp("us"), nullable=True)]),
        )
    )
    lo, hi = _bounds(pyiceberg, f"{namespace}.t")
    epoch = _dt.datetime(1970, 1, 1)
    micros = lambda d: int((d - epoch).total_seconds() * 1_000_000) + (d.microsecond - int(d.microsecond))
    # The +micros include sub-second already; use a direct delta in micros.
    def to_micros(d):
        delta = d - epoch
        return delta.days * 86_400_000_000 + delta.seconds * 1_000_000 + delta.microseconds
    assert lo == struct.pack("<q", to_micros(a))
    assert hi == struct.pack("<q", to_micros(b))

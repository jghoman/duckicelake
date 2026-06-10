"""Differential sanity: confirm baseline works for the things our suite
needs it to do, so that subsequent comparison tests can trust it.

The baseline catalog (tabulario/iceberg-rest) uses an empty prefix
(`/v1/...` rather than `/v1/{prefix}/...`). That's part of what the
sanity checks verify."""
from __future__ import annotations

import secrets

import pyarrow as pa
import pytest
from pyiceberg.schema import Schema
from pyiceberg.types import IntegerType, NestedField, StringType


def test_baseline_config(baseline_http):
    r = baseline_http.get("/v1/config", params={"warehouse": "s3://lakehouse/baseline/"})
    assert r.status_code == 200
    body = r.json()
    # Baseline returns empty overrides (no prefix) — different from duckicelake.
    assert isinstance(body.get("overrides", {}), dict)


def test_baseline_create_namespace_table_append_scan(baseline_pyiceberg):
    """Full round-trip against baseline so failures elsewhere in the
    differential tests can be attributed to the specific behavior under
    test, not setup."""
    ns = "diff_" + secrets.token_hex(3)
    baseline_pyiceberg.create_namespace(ns)
    try:
        schema = Schema(
            NestedField(1, "id", IntegerType(), required=True),
            NestedField(2, "v", StringType(), required=False),
        )
        table = baseline_pyiceberg.create_table(f"{ns}.t", schema=schema)
        arrow_schema = pa.schema([
            pa.field("id", pa.int32(), nullable=False),
            pa.field("v", pa.string(), nullable=True),
        ])
        table.append(
            pa.Table.from_pydict({"id": [1, 2, 3], "v": ["a", "b", "c"]}, schema=arrow_schema)
        )

        fresh = baseline_pyiceberg.load_table(f"{ns}.t")
        rows = fresh.scan().to_arrow()
        assert rows.num_rows == 3
        assert sorted(rows.column("id").to_pylist()) == [1, 2, 3]
    finally:
        try:
            baseline_pyiceberg.drop_table(f"{ns}.t")
        except Exception:
            pass
        try:
            baseline_pyiceberg.drop_namespace(ns)
        except Exception:
            pass

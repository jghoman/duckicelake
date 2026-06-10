"""Phase 0 smoke. Exercises the minimal CRUD + read round-trip we want
green before any deeper coverage is meaningful.

Path:
    REST /v1/config            — proxy alive, prefix configured
    PyIceberg create_table     — REST CreateTable
    PyIceberg append           — REST commit-table with add-snapshot
    PyIceberg load_table.scan  — REST LoadTable + S3 manifest/Parquet reads
"""
from __future__ import annotations

import pyarrow as pa
import pytest
from pyiceberg.schema import Schema
from pyiceberg.types import IntegerType, NestedField, StringType


pytestmark = pytest.mark.client_pyiceberg


def test_config_returns_prefix(http_client, catalog_name):
    r = http_client.get(f"/v1/config?warehouse={catalog_name}")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body.get("overrides", {}).get("prefix") == catalog_name


def test_create_append_scan_roundtrip(pyiceberg, namespace):
    schema = Schema(
        NestedField(1, "id", IntegerType(), required=True),
        NestedField(2, "name", StringType(), required=False),
    )
    ident = f"{namespace}.users"

    table = pyiceberg.create_table(ident, schema=schema)
    # DuckLake emits a schema-only snapshot on CREATE TABLE, so a fresh
    # table already has a current_snapshot — it just carries no data
    # files (see notify.py:73-75 for the "schema-only" terminology).
    pre_snap = table.current_snapshot()
    assert pre_snap is not None
    assert int(pre_snap.summary["added-data-files"]) == 0

    arrow_schema = pa.schema(
        [
            pa.field("id", pa.int32(), nullable=False),
            pa.field("name", pa.string(), nullable=True),
        ]
    )
    rows = pa.Table.from_pydict(
        {"id": [1, 2, 3], "name": ["a", "b", "c"]}, schema=arrow_schema
    )
    table.append(rows)

    fresh = pyiceberg.load_table(ident)
    post_snap = fresh.current_snapshot()
    assert post_snap is not None
    assert post_snap.snapshot_id != pre_snap.snapshot_id, "append should advance current-snapshot"
    assert int(post_snap.summary["added-records"]) == 3

    scanned = fresh.scan().to_arrow()
    assert scanned.num_rows == 3
    ids = sorted(scanned.column("id").to_pylist())
    assert ids == [1, 2, 3]
    names = sorted(scanned.column("name").to_pylist())
    assert names == ["a", "b", "c"]

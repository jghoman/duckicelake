"""Admin endpoints. Currently just `compact`; expand as the surface
grows."""
from __future__ import annotations

import pyarrow as pa
import pytest


pytestmark = pytest.mark.client_pyiceberg


def _table_body(name: str) -> dict:
    return {
        "name": name,
        "schema": {
            "type": "struct",
            "schema-id": 0,
            "fields": [{"id": 1, "name": "id", "type": "int", "required": True}],
        },
    }


def test_compact_empty_table_idempotent(http_client, catalog_name, namespace):
    http_client.post(
        f"/v1/{catalog_name}/namespaces/{namespace}/tables",
        json=_table_body("t"),
    ).raise_for_status()

    url = f"/v1/{catalog_name}/admin/namespaces/{namespace}/tables/t/compact"
    r1 = http_client.post(url)
    assert r1.status_code in (200, 204), r1.text
    r2 = http_client.post(url)
    assert r2.status_code in (200, 204), r2.text


def test_compact_returns_ok_after_writes(http_client, pyiceberg, namespace, catalog_name):
    from pyiceberg.schema import Schema
    from pyiceberg.types import IntegerType, NestedField

    table = pyiceberg.create_table(
        f"{namespace}.t",
        schema=Schema(NestedField(1, "id", IntegerType(), required=True)),
    )
    arrow_schema = pa.schema([pa.field("id", pa.int32(), nullable=False)])
    for batch in ([1, 2], [3, 4], [5, 6]):
        table.append(pa.Table.from_pydict({"id": batch}, schema=arrow_schema))

    r = http_client.post(
        f"/v1/{catalog_name}/admin/namespaces/{namespace}/tables/t/compact"
    )
    assert r.status_code in (200, 204), r.text

    # Surface check: table is still loadable. Deeper "post-compact scan
    # returns the same rows" check belongs in commit_actions/ where the
    # post-compact path-scheme finding (see RESULTS.md) is investigated.
    assert http_client.head(
        f"/v1/{catalog_name}/namespaces/{namespace}/tables/t"
    ).status_code in (200, 204)


def test_compact_idempotent_after_writes(pyiceberg, http_client, namespace, catalog_name):
    """Multiple compact calls on the same table must all return 200.
    README says compact is cron-safe; verify the idempotence claim."""
    from pyiceberg.schema import Schema
    from pyiceberg.types import IntegerType, NestedField

    table = pyiceberg.create_table(
        f"{namespace}.t",
        schema=Schema(NestedField(1, "id", IntegerType(), required=True)),
    )
    arrow_schema = pa.schema([pa.field("id", pa.int32(), nullable=False)])
    for batch in ([1, 2], [3, 4]):
        table.append(pa.Table.from_pydict({"id": batch}, schema=arrow_schema))

    url = f"/v1/{catalog_name}/admin/namespaces/{namespace}/tables/t/compact"
    for _ in range(3):
        r = http_client.post(url)
        assert r.status_code in (200, 204), r.text


def test_compact_then_loadtable_still_works(pyiceberg, http_client, namespace, catalog_name):
    """Even though scan-after-compact is broken (see other test), a
    bare LoadTable after compact must still return valid metadata."""
    from pyiceberg.schema import Schema
    from pyiceberg.types import IntegerType, NestedField

    table = pyiceberg.create_table(
        f"{namespace}.t",
        schema=Schema(NestedField(1, "id", IntegerType(), required=True)),
    )
    arrow_schema = pa.schema([pa.field("id", pa.int32(), nullable=False)])
    for batch in ([1, 2], [3, 4]):
        table.append(pa.Table.from_pydict({"id": batch}, schema=arrow_schema))

    http_client.post(
        f"/v1/{catalog_name}/admin/namespaces/{namespace}/tables/t/compact"
    ).raise_for_status()

    r = http_client.get(f"/v1/{catalog_name}/namespaces/{namespace}/tables/t")
    assert r.status_code == 200, r.text
    md = r.json()["metadata"]
    assert md["current-snapshot-id"] is not None


def test_compact_advances_snapshot(pyiceberg, http_client, namespace, catalog_name):
    """Compact registers new files via DuckLake → produces a DuckLake
    snapshot → proxy materialises it as a new Iceberg snapshot. So
    current-snapshot-id must advance after compact."""
    from pyiceberg.schema import Schema
    from pyiceberg.types import IntegerType, NestedField

    table = pyiceberg.create_table(
        f"{namespace}.t",
        schema=Schema(NestedField(1, "id", IntegerType(), required=True)),
    )
    arrow_schema = pa.schema([pa.field("id", pa.int32(), nullable=False)])
    for batch in ([1, 2], [3, 4], [5, 6]):
        table.append(pa.Table.from_pydict({"id": batch}, schema=arrow_schema))

    pre = pyiceberg.load_table(f"{namespace}.t").current_snapshot().snapshot_id
    http_client.post(
        f"/v1/{catalog_name}/admin/namespaces/{namespace}/tables/t/compact"
    ).raise_for_status()
    post = pyiceberg.load_table(f"{namespace}.t").current_snapshot().snapshot_id

    assert post != pre, "compact should produce a new snapshot when rewriting files"


@pytest.mark.regression
@pytest.mark.xfail(
    reason=(
        "Confirmed bug: after the admin/compact endpoint runs DuckLake's "
        "ducklake_merge_adjacent_files, the rewritten files are recorded "
        "with a bucket-rooted path (no `s3://` scheme). The proxy emits "
        "them verbatim into the manifest, and PyArrow's filesystem "
        "dispatch routes them to the local filesystem. Pre-compact "
        "appends are fine — verified separately. See RESULTS.md."
    ),
    strict=True,
)
def test_compact_then_scan_finds_files(pyiceberg, http_client, namespace, catalog_name):
    from pyiceberg.schema import Schema
    from pyiceberg.types import IntegerType, NestedField

    table = pyiceberg.create_table(
        f"{namespace}.t",
        schema=Schema(NestedField(1, "id", IntegerType(), required=True)),
    )
    arrow_schema = pa.schema([pa.field("id", pa.int32(), nullable=False)])
    for batch in ([1, 2], [3, 4], [5, 6]):
        table.append(pa.Table.from_pydict({"id": batch}, schema=arrow_schema))

    http_client.post(
        f"/v1/{catalog_name}/admin/namespaces/{namespace}/tables/t/compact"
    ).raise_for_status()

    fresh = pyiceberg.load_table(f"{namespace}.t")
    # If this raises FileNotFoundError on a `lakehouse/...` path, the
    # finding is confirmed.
    rows = fresh.scan().to_arrow()
    assert rows.num_rows == 6
    assert sorted(rows.column("id").to_pylist()) == [1, 2, 3, 4, 5, 6]

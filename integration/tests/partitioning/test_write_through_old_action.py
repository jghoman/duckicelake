"""End-to-end partitioned-write tests using the proxy's
**accepted** action name `add-partition-spec` (not PyIceberg's current
`add-spec`).

The pushdown tests in `test_partition_pushdown.py` use PyIceberg's
`update_spec()` API, which the proxy rejects (501 'Unknown commit
update: add-spec'). The day/bucket failures in that file are
xfailed-transitive on the `add-spec` finding.

This file proves separately whether the underlying day/bucket write
paths work *when given a valid spec*. If they fail here too, the
day/bucket finding is independent of `add-spec`. If they pass, the
finding is purely transitive."""
from __future__ import annotations

import datetime as _dt

import pyarrow as pa
import pytest
from pyiceberg.expressions import EqualTo, GreaterThanOrEqual


pytestmark = pytest.mark.client_pyiceberg


def _make_table(http_client, catalog_name, ns, *, with_ts=False, with_country=False):
    fields = [{"id": 1, "name": "id", "type": "long", "required": True}]
    if with_country:
        fields.append({"id": 2, "name": "country", "type": "string", "required": False})
    if with_ts:
        fields.append({"id": 3, "name": "ts", "type": "timestamp", "required": False})
    http_client.post(
        f"/v1/{catalog_name}/namespaces/{ns}/tables",
        json={
            "name": "t",
            "schema": {"type": "struct", "schema-id": 0, "fields": fields},
        },
    ).raise_for_status()


def _set_spec(http_client, catalog_name, ns, fields):
    return http_client.post(
        f"/v1/{catalog_name}/namespaces/{ns}/tables/t",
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


# ---- identity (known-good baseline within this file) -------------------


def test_identity_write_and_prune(pyiceberg, http_client, catalog_name, namespace):
    _make_table(http_client, catalog_name, namespace, with_country=True)
    _set_spec(
        http_client, catalog_name, namespace,
        [{"name": "country", "source-id": 2, "field-id": 1000, "transform": "identity"}],
    ).raise_for_status()

    table = pyiceberg.load_table(f"{namespace}.t")
    arrow_schema = pa.schema([
        pa.field("id", pa.int64(), nullable=False),
        pa.field("country", pa.string(), nullable=True),
    ])
    for c in ("US", "CA", "MX"):
        table.append(pa.Table.from_pydict({"id": [1], "country": [c]}, schema=arrow_schema))

    fresh = pyiceberg.load_table(f"{namespace}.t")
    pruned = list(fresh.scan(row_filter=EqualTo("country", "US")).plan_files())
    all_files = list(fresh.scan().plan_files())
    assert len(pruned) == 1
    assert len(all_files) >= 3


# ---- day partition write through the old action name -------------------


@pytest.mark.regression
@pytest.mark.xfail(
    reason=(
        "Bug confirmed independent of `add-spec`: even with the proxy-"
        "accepted `add-partition-spec` action name, a day-partitioned "
        "write fails 'Invalid partition value'. This is a real "
        "transform-handling bug — not transitive on the action-name "
        "rejection. PyIceberg writes the day partition path as ISO "
        "date but the proxy expects int days-since-epoch."
    ),
    strict=True,
)
def test_day_write_via_old_action_name(pyiceberg, http_client, catalog_name, namespace):
    _make_table(http_client, catalog_name, namespace, with_ts=True)
    _set_spec(
        http_client, catalog_name, namespace,
        [{"name": "ts_day", "source-id": 3, "field-id": 1000, "transform": "day"}],
    ).raise_for_status()

    table = pyiceberg.load_table(f"{namespace}.t")
    arrow_schema = pa.schema([
        pa.field("id", pa.int64(), nullable=False),
        pa.field("ts", pa.timestamp("us"), nullable=True),
    ])
    table.append(pa.Table.from_pydict(
        {"id": [1], "ts": [_dt.datetime(2026, 6, 9, 12, 0, 0)]}, schema=arrow_schema,
    ))

    # If we reach here, the write succeeded.
    fresh = pyiceberg.load_table(f"{namespace}.t")
    rows = fresh.scan().to_arrow()
    assert rows.num_rows == 1


# ---- bucket partition write through the old action name ----------------


@pytest.mark.regression
@pytest.mark.xfail(
    reason=(
        "Bug confirmed independent of `add-spec`: even with the proxy-"
        "accepted `add-partition-spec` action name, a bucket-partitioned "
        "write fails. Real transform-handling bug, not transitive."
    ),
    strict=True,
)
def test_bucket_write_via_old_action_name(pyiceberg, http_client, catalog_name, namespace):
    _make_table(http_client, catalog_name, namespace, with_country=True)
    _set_spec(
        http_client, catalog_name, namespace,
        [{"name": "country_bucket", "source-id": 2, "field-id": 1000, "transform": "bucket[4]"}],
    ).raise_for_status()

    table = pyiceberg.load_table(f"{namespace}.t")
    arrow_schema = pa.schema([
        pa.field("id", pa.int64(), nullable=False),
        pa.field("country", pa.string(), nullable=True),
    ])
    for cc in ("US", "CA", "MX", "DE"):
        table.append(pa.Table.from_pydict({"id": [1], "country": [cc]}, schema=arrow_schema))

    fresh = pyiceberg.load_table(f"{namespace}.t")
    rows = fresh.scan().to_arrow()
    assert rows.num_rows == 4


# ---- truncate partition write (works) ----------------------------------


def test_truncate_write_via_old_action_name(pyiceberg, http_client, catalog_name, namespace):
    """Surprisingly, truncate works — unlike day and bucket. So the
    transform-handling bug is specific to value computations that don't
    pass through DuckLake natively (day = days-since-epoch computation,
    bucket = murmur3 hash), not to all non-identity transforms."""
    _make_table(http_client, catalog_name, namespace, with_country=True)
    _set_spec(
        http_client, catalog_name, namespace,
        [{"name": "country_trunc", "source-id": 2, "field-id": 1000, "transform": "truncate[2]"}],
    ).raise_for_status()

    table = pyiceberg.load_table(f"{namespace}.t")
    arrow_schema = pa.schema([
        pa.field("id", pa.int64(), nullable=False),
        pa.field("country", pa.string(), nullable=True),
    ])
    table.append(pa.Table.from_pydict({"id": [1], "country": ["USA"]}, schema=arrow_schema))
    fresh = pyiceberg.load_table(f"{namespace}.t")
    assert fresh.scan().to_arrow().num_rows == 1

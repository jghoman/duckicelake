"""Differential attribution for the remaining 🟡 client-only findings."""
from __future__ import annotations

import datetime as _dt
import secrets
import uuid as _uuid

import httpx
import pyarrow as pa
import pytest
from pyiceberg.schema import Schema
from pyiceberg.transforms import BucketTransform, DayTransform
from pyiceberg.types import (
    LongType,
    NestedField,
    StringType,
    TimestampType,
    UUIDType,
)


# Helpers ----------------------------------------------------------------


def _ns_setup(catalog, prefix="diff"):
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


# Findings ---------------------------------------------------------------


@pytest.mark.xfail(
    reason=(
        "BASELINE-CONFIRMED duckicelake bug: writing to table B leaves "
        "B's sort-order with entries from earlier sort-order writes on "
        "table A. Baseline correctly scopes sort-orders per table. See "
        "RESULTS.md."
    ),
    strict=True,
)
def test_sort_order_leak_attribution(http_client, baseline_http, catalog_name):
    """For each of duckicelake and baseline:
        1. Create namespace A, table A, set sort-order on column id (asc).
        2. Create namespace B, table B, set sort-order on its only column (desc).
        3. LoadTable B; count fields in its order-id=1 sort-order.
    Spec-correct: 1 field. Buggy: >= 2."""

    def _scenario(http, prefix):
        nsa = "diffsoa_" + secrets.token_hex(3)
        nsb = "diffsob_" + secrets.token_hex(3)
        base_a = f"/v1/{prefix}/namespaces" if prefix else "/v1/namespaces"
        for ns in (nsa, nsb):
            http.post(base_a, json={"namespace": [ns], "properties": {}}).raise_for_status()

        body = lambda: {
            "name": "t",
            "schema": {
                "type": "struct", "schema-id": 0,
                "fields": [{"id": 1, "name": "id", "type": "long", "required": True}],
            },
        }
        path_t = lambda ns, suffix="": (
            f"/v1/{prefix}/namespaces/{ns}/tables{suffix}" if prefix
            else f"/v1/namespaces/{ns}/tables{suffix}"
        )
        http.post(path_t(nsa), json=body()).raise_for_status()
        http.post(path_t(nsb), json=body()).raise_for_status()

        def _set_so(ns, direction):
            return http.post(path_t(ns, "/t"), json={
                "requirements": [],
                "updates": [
                    {"action": "add-sort-order", "sort-order": {
                        "order-id": 1, "fields": [{
                            "source-id": 1, "transform": "identity",
                            "direction": direction, "null-order": "nulls-last",
                        }],
                    }},
                    {"action": "set-default-sort-order", "sort-order-id": 1},
                ],
            })

        try:
            _set_so(nsa, "asc").raise_for_status()
            _set_so(nsb, "desc").raise_for_status()
            md = http.get(path_t(nsb, "/t")).json()["metadata"]
            so = next(s for s in md["sort-orders"] if s["order-id"] == 1)
            return len(so["fields"])
        finally:
            for ns in (nsa, nsb):
                try:
                    http.delete(path_t(ns, "/t"), params={"purgeRequested": "true"})
                except Exception:
                    pass
                try:
                    http.delete(f"/v1/{prefix}/namespaces/{ns}" if prefix else f"/v1/namespaces/{ns}")
                except Exception:
                    pass

    d_count = _scenario(http_client, catalog_name)
    b_count = _scenario(baseline_http, "")
    print(f"\n[ATTR] sort-order leak: duckicelake B has {d_count} fields, baseline B has {b_count} fields")
    assert d_count == 1 and b_count == 1, (
        f"Confirmed leak: duckicelake_count={d_count}, baseline_count={b_count} "
        "(spec: both should be 1)"
    )


@pytest.mark.xfail(
    reason=(
        "BASELINE-CONFIRMED duckicelake bug: spec forbids format-version "
        "downgrade. duckicelake silently accepts v3→v2 with 200. Baseline "
        "rejects with 4xx. See RESULTS.md."
    ),
    strict=True,
)
def test_format_downgrade_attribution(http_client, baseline_http, catalog_name):
    """Try upgrade to v3 then attempt downgrade to v2 on both impls."""

    def _scenario(http, prefix):
        ns = "diff_fmt_" + secrets.token_hex(3)
        base_ns = f"/v1/{prefix}/namespaces" if prefix else "/v1/namespaces"
        http.post(base_ns, json={"namespace": [ns], "properties": {}}).raise_for_status()
        body = {
            "name": "t",
            "schema": {
                "type": "struct", "schema-id": 0,
                "fields": [{"id": 1, "name": "id", "type": "long", "required": True}],
            },
        }
        path_t = lambda suffix="": (
            f"/v1/{prefix}/namespaces/{ns}/tables{suffix}" if prefix
            else f"/v1/namespaces/{ns}/tables{suffix}"
        )
        try:
            http.post(path_t(), json=body).raise_for_status()
            # Upgrade to v3
            r3 = http.post(path_t("/t"), json={
                "requirements": [],
                "updates": [{"action": "upgrade-format-version", "format-version": 3}],
            })
            upgraded_ok = r3.status_code == 200
            # Attempt downgrade
            r2 = http.post(path_t("/t"), json={
                "requirements": [],
                "updates": [{"action": "upgrade-format-version", "format-version": 2}],
            })
            return upgraded_ok, r2.status_code
        finally:
            try:
                http.delete(path_t("/t"), params={"purgeRequested": "true"})
            except Exception:
                pass
            try:
                http.delete(f"/v1/{prefix}/namespaces/{ns}" if prefix else f"/v1/namespaces/{ns}")
            except Exception:
                pass

    d_upgraded, d_status = _scenario(http_client, catalog_name)
    b_upgraded, b_status = _scenario(baseline_http, "")
    print(
        f"\n[ATTR] v3→v2 downgrade: duckicelake upgrade_ok={d_upgraded} "
        f"downgrade_status={d_status} | baseline upgrade_ok={b_upgraded} "
        f"downgrade_status={b_status}"
    )

    if not b_upgraded:
        pytest.skip(
            "Baseline doesn't accept v3 upgrade in this configuration — "
            "can't compare downgrade behavior. Re-run when baseline v3 is "
            "available."
        )
    # Baseline supports v3. Spec: downgrade must be rejected (4xx).
    assert d_status >= 400, (
        f"Confirmed duckicelake bug: baseline_downgrade_status={b_status} "
        f"(4xx as expected); duckicelake_downgrade_status={d_status}."
    )


@pytest.mark.xfail(
    reason=(
        "BASELINE-CONFIRMED duckicelake bug: PyIceberg's current vocab "
        "uses action name `add-spec`. Baseline accepts it; duckicelake "
        "rejects with 501 'Unknown commit update: add-spec'. See "
        "RESULTS.md."
    ),
    strict=True,
)
def test_add_spec_action_name_attribution(http_client, baseline_http, catalog_name):
    """Send the spec-current `add-spec` action against both impls and
    compare status codes."""

    def _scenario(http, prefix):
        ns = "diff_addspec_" + secrets.token_hex(3)
        base_ns = f"/v1/{prefix}/namespaces" if prefix else "/v1/namespaces"
        http.post(base_ns, json={"namespace": [ns], "properties": {}}).raise_for_status()
        path_t = lambda suffix="": (
            f"/v1/{prefix}/namespaces/{ns}/tables{suffix}" if prefix
            else f"/v1/namespaces/{ns}/tables{suffix}"
        )
        body = {
            "name": "t",
            "schema": {
                "type": "struct", "schema-id": 0,
                "fields": [
                    {"id": 1, "name": "id", "type": "long", "required": True},
                    {"id": 2, "name": "c", "type": "string", "required": False},
                ],
            },
        }
        try:
            http.post(path_t(), json=body).raise_for_status()
            # PyIceberg-current shape: `add-spec` with `spec` payload.
            r = http.post(path_t("/t"), json={
                "requirements": [],
                "updates": [{
                    "action": "add-spec",
                    "spec": {
                        "spec-id": 1,
                        "fields": [{
                            "name": "c", "source-id": 2,
                            "field-id": 1000, "transform": "identity",
                        }],
                    },
                }],
            })
            return r.status_code
        finally:
            try:
                http.delete(path_t("/t"), params={"purgeRequested": "true"})
            except Exception:
                pass
            try:
                http.delete(f"/v1/{prefix}/namespaces/{ns}" if prefix else f"/v1/namespaces/{ns}")
            except Exception:
                pass

    d_status = _scenario(http_client, catalog_name)
    b_status = _scenario(baseline_http, "")
    print(f"\n[ATTR] add-spec action: duckicelake={d_status} baseline={b_status}")
    assert d_status == 200, (
        f"Confirmed duckicelake bug: baseline accepts add-spec ({b_status}); "
        f"duckicelake rejects ({d_status})."
    )


def test_uuid_type_attribution(pyiceberg, baseline_pyiceberg):
    """RESULTS.md said UUID write-path failure was likely a PyIceberg
    quirk. Verify against baseline."""
    def _scenario(catalog):
        ns = _ns_setup(catalog, "diff_uuid")
        try:
            schema = Schema(NestedField(1, "v", UUIDType(), required=False))
            catalog.create_table(f"{ns}.t", schema=schema)
            table = catalog.load_table(f"{ns}.t")
            values = [_uuid.UUID("12345678-1234-5678-1234-567812345678").bytes]
            try:
                table.append(
                    pa.Table.from_pydict(
                        {"v": values},
                        schema=pa.schema([pa.field("v", pa.binary(16), nullable=True)]),
                    )
                )
                return "OK"
            except Exception as e:
                return f"FAIL: {type(e).__name__}: {str(e)[:120]}"
        finally:
            _teardown(catalog, ns)

    d = _scenario(pyiceberg)
    b = _scenario(baseline_pyiceberg)
    print(f"\n[ATTR] UUID write: duckicelake={d} baseline={b}")
    if d == "OK" and b == "OK":
        pytest.skip("Both write UUIDs fine — original finding was wrong, remove pin")
    if d != "OK" and b != "OK":
        pytest.skip(
            f"Both fail — PyIceberg-side quirk, not a duckicelake bug. "
            f"d={d}, b={b}"
        )
    if d != "OK" and b == "OK":
        pytest.fail(
            f"Confirmed duckicelake bug: baseline writes UUID fine; "
            f"duckicelake fails. d={d}, b={b}"
        )


@pytest.mark.skip(
    reason=(
        "Transitive on the `add-spec` bug: PyIceberg's `update_spec` "
        "issues `add-spec`, which duckicelake rejects 501 before we can "
        "get to the partition write. The original 'Invalid partition "
        "value' finding in partitioning/test_partition_pushdown.py was "
        "downstream of the same upstream bug, observed via the older "
        "`add-partition-spec` path. Re-run once `add-spec` aliasing is "
        "added to the proxy dispatcher."
    )
)
def test_day_partition_write_attribution(pyiceberg, baseline_pyiceberg):
    """RESULTS.md: day-partitioned writes fail 'Invalid partition value'
    on duckicelake. Does baseline accept the same shape?"""
    def _scenario(catalog):
        ns = _ns_setup(catalog, "diff_day")
        try:
            schema = Schema(
                NestedField(1, "id", LongType(), required=True),
                NestedField(2, "ts", TimestampType(), required=False),
            )
            table = catalog.create_table(
                f"{ns}.t", schema=schema,
                partition_spec=catalog.create_table.__defaults__[0] if False else None,
            )
            with table.update_spec() as us:
                us.add_field("ts", DayTransform(), partition_field_name="ts_day")
            table = catalog.load_table(f"{ns}.t")
            try:
                table.append(
                    pa.Table.from_pydict(
                        {"id": [1], "ts": [_dt.datetime(2026, 6, 1, 12, 0, 0)]},
                        schema=pa.schema([
                            pa.field("id", pa.int64(), nullable=False),
                            pa.field("ts", pa.timestamp("us"), nullable=True),
                        ]),
                    )
                )
                return "OK"
            except Exception as e:
                return f"FAIL: {type(e).__name__}: {str(e)[:120]}"
        finally:
            _teardown(catalog, ns)

    d = _scenario(pyiceberg)
    b = _scenario(baseline_pyiceberg)
    print(f"\n[ATTR] day-partition write: duckicelake={d} baseline={b}")
    if d == b == "OK":
        pytest.skip("Both work — remove finding")
    if d != "OK" and b != "OK":
        pytest.skip(
            f"Both fail — PyIceberg / spec interop issue, not duckicelake-only. "
            f"d={d}, b={b}"
        )
    if d != "OK" and b == "OK":
        pytest.fail(
            f"Confirmed duckicelake bug: baseline writes day-partition fine; "
            f"duckicelake fails. d={d}, b={b}"
        )


@pytest.mark.skip(reason="Same transitive cause as day-partition; see above.")
def test_bucket_partition_write_attribution(pyiceberg, baseline_pyiceberg):
    """Same shape as day-partition: does the bucket-partition write
    succeed on baseline?"""
    def _scenario(catalog):
        ns = _ns_setup(catalog, "diff_buck")
        try:
            schema = Schema(
                NestedField(1, "id", LongType(), required=True),
                NestedField(2, "country", StringType(), required=False),
            )
            table = catalog.create_table(f"{ns}.t", schema=schema)
            with table.update_spec() as us:
                us.add_field(
                    "country", BucketTransform(num_buckets=4),
                    partition_field_name="country_bucket",
                )
            table = catalog.load_table(f"{ns}.t")
            try:
                table.append(
                    pa.Table.from_pydict(
                        {"id": [1], "country": ["US"]},
                        schema=pa.schema([
                            pa.field("id", pa.int64(), nullable=False),
                            pa.field("country", pa.string(), nullable=True),
                        ]),
                    )
                )
                return "OK"
            except Exception as e:
                return f"FAIL: {type(e).__name__}: {str(e)[:120]}"
        finally:
            _teardown(catalog, ns)

    d = _scenario(pyiceberg)
    b = _scenario(baseline_pyiceberg)
    print(f"\n[ATTR] bucket-partition write: duckicelake={d} baseline={b}")
    if d == b == "OK":
        pytest.skip("Both work — remove finding")
    if d != "OK" and b != "OK":
        pytest.skip(
            f"Both fail — not duckicelake-only. d={d}, b={b}"
        )
    if d != "OK" and b == "OK":
        pytest.fail(
            f"Confirmed duckicelake bug: baseline writes bucket-partition fine; "
            f"duckicelake fails. d={d}, b={b}"
        )

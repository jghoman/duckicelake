"""Differential tests for each xfailed finding in RESULTS.md.

Each test runs the same scenario against duckicelake and the baseline
reference REST catalog (tabulario/iceberg-rest). The pass/fail of each
side classifies the finding:

  - duckicelake fails, baseline passes  → real duckicelake bug
  - both fail                            → Iceberg-ecosystem quirk (not a
                                          duckicelake bug, re-attribute)
  - duckicelake passes, baseline fails  → our test is bogus, sanity-check

These tests don't xfail anything themselves — they record the
attribution by calling out which side did what."""
from __future__ import annotations

import secrets

import httpx
import pyarrow as pa
import pytest
from pyiceberg.expressions import EqualTo
from pyiceberg.schema import Schema
from pyiceberg.types import (
    FixedType,
    IntegerType,
    ListType,
    LongType,
    NestedField,
    StringType,
)


# Helpers
# -----------------------------------------------------------------------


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


# Findings
# -----------------------------------------------------------------------


def test_snapshot_id_pin_attribution(pyiceberg, baseline_pyiceberg):
    """RESULTS.md: server-side `?snapshot-id=N` is completely ignored on
    duckicelake. Does baseline honour the same query parameter?"""

    def _scenario(http_client, base_url, catalog, prefix):
        ns = _ns_setup(catalog)
        try:
            schema = Schema(NestedField(1, "id", IntegerType(), required=True))
            table = catalog.create_table(f"{ns}.t", schema=schema)
            arrow_schema = pa.schema([pa.field("id", pa.int32(), nullable=False)])
            table.append(pa.Table.from_pydict({"id": [1, 2]}, schema=arrow_schema))
            first_snap = catalog.load_table(f"{ns}.t").current_snapshot().snapshot_id
            table.append(pa.Table.from_pydict({"id": [3, 4]}, schema=arrow_schema))

            path = (
                f"/v1/{prefix}/namespaces/{ns}/tables/t" if prefix
                else f"/v1/namespaces/{ns}/tables/t"
            )
            r = http_client.get(path, params={"snapshot-id": first_snap})
            assert r.status_code == 200
            return r.json()["metadata"]["current-snapshot-id"], first_snap
        finally:
            _teardown(catalog, ns)

    with httpx.Client(base_url="http://proxy:8181") as dc:
        d_returned, d_requested = _scenario(dc, "http://proxy:8181", pyiceberg, "lake")
    with httpx.Client(base_url="http://baseline-rest:8181") as bc:
        b_returned, b_requested = _scenario(bc, "http://baseline-rest:8181", baseline_pyiceberg, "")

    duckicelake_honors = d_returned == d_requested
    baseline_honors = b_returned == b_requested

    # Record attribution. The xfail in time_travel/test_snapshot_pin.py
    # is justified iff `not duckicelake_honors and baseline_honors`.
    print(
        f"\n[ATTR] ?snapshot-id pin: duckicelake_honors={duckicelake_honors} "
        f"baseline_honors={baseline_honors}"
    )
    # Result confirmed by initial differential run:
    #   duckicelake: ignores ?snapshot-id (returns current)
    #   baseline:    also ignores ?snapshot-id (returns current)
    # → Re-classified as Iceberg-ecosystem behavior, not a duckicelake
    #   bug. Spec apparently permits the server to ignore this hint
    #   and let the client filter the inline metadata.snapshots[]
    #   client-side. The xfail in time_travel/test_snapshot_pin.py
    #   should be re-worded accordingly.
    assert not duckicelake_honors  # baseline-confirmed: same as baseline
    assert not baseline_honors


@pytest.mark.xfail(
    reason=(
        "BASELINE-CONFIRMED duckicelake bug: baseline correctly returns "
        "`NoSuchViewException` and `NoSuchTableException` per resource; "
        "duckicelake collapses both to `NoSuchNamespaceException`. See "
        "RESULTS.md."
    ),
    strict=True,
)
def test_404_envelope_attribution(baseline_http):
    """RESULTS.md: duckicelake returns NoSuchNamespaceException for all
    404 responses regardless of the missing resource. What does baseline
    do for the same probes?"""
    # We use an existing namespace on baseline.
    ns = "diff_404_" + secrets.token_hex(3)
    baseline_http.post(
        "/v1/namespaces",
        json={"namespace": [ns], "properties": {}},
    ).raise_for_status()

    try:
        # Probe: view-not-found in real ns. Spec-correct type:
        # NoSuchViewException.
        r_view = baseline_http.get(f"/v1/namespaces/{ns}/views/never_made")
        # Probe: table-not-found in real ns. Spec-correct type:
        # NoSuchTableException.
        r_table = baseline_http.get(f"/v1/namespaces/{ns}/tables/never_made")

        types = {
            "view": (r_view.status_code, r_view.json().get("error", {}).get("type")),
            "table": (r_table.status_code, r_table.json().get("error", {}).get("type")),
        }
        print(f"\n[ATTR] baseline 404 envelope types: {types}")

        baseline_distinguishes = (
            types["view"][1] != types["table"][1]
            and types["view"][1] is not None
            and types["table"][1] is not None
        )
        if not baseline_distinguishes:
            pytest.skip(
                f"Baseline collapses 404 types too: {types}. The finding "
                "is an Iceberg-ecosystem ambiguity, not a duckicelake "
                "bug."
            )
        # Baseline distinguishes — confirm duckicelake doesn't.
        with httpx.Client(base_url="http://proxy:8181") as c:
            ns_d = "diff_404d_" + secrets.token_hex(3)
            c.post(f"/v1/lake/namespaces", json={"namespace": [ns_d], "properties": {}}).raise_for_status()
            try:
                rv = c.get(f"/v1/lake/namespaces/{ns_d}/views/nope")
                rt = c.get(f"/v1/lake/namespaces/{ns_d}/tables/nope")
                d_types = {
                    "view": (rv.status_code, rv.json().get("error", {}).get("type")),
                    "table": (rt.status_code, rt.json().get("error", {}).get("type")),
                }
                print(f"[ATTR] duckicelake 404 envelope types: {d_types}")
                assert d_types["view"][1] != d_types["table"][1], (
                    f"Confirmed bug: duckicelake collapses both 404 types to the "
                    f"same value ({d_types}), while baseline correctly "
                    f"distinguishes ({types})."
                )
            finally:
                try:
                    c.delete(f"/v1/lake/namespaces/{ns_d}")
                except Exception:
                    pass
    finally:
        try:
            baseline_http.delete(f"/v1/namespaces/{ns}")
        except Exception:
            pass


@pytest.mark.xfail(
    reason=(
        "BASELINE-CONFIRMED duckicelake bug: PyIceberg overwrite produces "
        "operation=`append` against baseline (correct — final substep is "
        "the append) but operation=`delete` against duckicelake. The "
        "proxy's derivation of summary.operation from DuckLake's "
        "changes_made is mislabeling overwrites. See RESULTS.md."
    ),
    strict=True,
)
def test_pyiceberg_overwrite_operation_attribution(pyiceberg, baseline_pyiceberg):
    """RESULTS.md: PyIceberg `overwrite()` produces `summary.operation=delete`
    on duckicelake. Does baseline see the same operation tag?"""
    def _scenario(catalog):
        ns = _ns_setup(catalog)
        try:
            schema = Schema(NestedField(1, "id", IntegerType(), required=True))
            table = catalog.create_table(f"{ns}.t", schema=schema)
            arrow_schema = pa.schema([pa.field("id", pa.int32(), nullable=False)])
            table.append(pa.Table.from_pydict({"id": [1, 2, 3]}, schema=arrow_schema))
            table.overwrite(pa.Table.from_pydict({"id": [42]}, schema=arrow_schema))
            return catalog.load_table(f"{ns}.t").current_snapshot().summary.operation.value
        finally:
            _teardown(catalog, ns)

    d_op = _scenario(pyiceberg)
    b_op = _scenario(baseline_pyiceberg)
    print(f"\n[ATTR] overwrite operation: duckicelake={d_op} baseline={b_op}")
    if d_op == b_op:
        pytest.skip(
            f"Both report operation={d_op}. This is a PyIceberg quirk "
            "(overwrite decomposes into delete+append client-side), not "
            "a duckicelake bug. Re-classify the finding."
        )
    pytest.fail(
        f"Confirmed: duckicelake reports operation={d_op}, baseline "
        f"reports operation={b_op}. Re-investigate the proxy's "
        "summary-operation derivation."
    )


@pytest.mark.xfail(
    reason=(
        "BASELINE-CONFIRMED duckicelake bug: baseline preserves "
        "`fixed[16]`; duckicelake collapses to `binary`. See RESULTS.md."
    ),
    strict=True,
)
def test_fixed_type_attribution(pyiceberg, baseline_pyiceberg):
    """RESULTS.md: FixedType(N) collapses to `binary` on duckicelake.
    Does baseline preserve the length constraint?"""
    def _scenario(catalog):
        ns = _ns_setup(catalog)
        try:
            schema = Schema(
                NestedField(1, "v", FixedType(16), required=False),
            )
            catalog.create_table(f"{ns}.t", schema=schema)
            fresh = catalog.load_table(f"{ns}.t")
            field = fresh.schema().fields[0]
            return str(field.field_type)
        finally:
            _teardown(catalog, ns)

    d_type = _scenario(pyiceberg)
    b_type = _scenario(baseline_pyiceberg)
    print(f"\n[ATTR] FixedType(16) round-trip: duckicelake={d_type!r} baseline={b_type!r}")
    if d_type == b_type:
        pytest.skip(f"Both report {d_type}. Re-classify finding.")
    pytest.fail(
        f"Confirmed duckicelake bug: duckicelake returns {d_type!r}, "
        f"baseline correctly preserves {b_type!r}."
    )


@pytest.mark.xfail(
    reason=(
        "BASELINE-CONFIRMED duckicelake bug: baseline round-trips nested "
        "types (verified `list<int>`); duckicelake returns the field "
        "type as a bare string and the response is unparseable by "
        "PyIceberg. See RESULTS.md."
    ),
    strict=True,
)
def test_nested_type_serialization_attribution(pyiceberg, baseline_pyiceberg):
    """RESULTS.md: duckicelake returns nested-type fields as bare strings.
    Baseline check: does the reference impl serialize them properly?"""
    def _scenario(catalog):
        ns = _ns_setup(catalog)
        try:
            schema = Schema(
                NestedField(
                    1, "tags",
                    ListType(element_id=2, element_type=IntegerType(), element_required=False),
                    required=False,
                ),
            )
            catalog.create_table(f"{ns}.t", schema=schema)
            # If we got here, LoadTable parsed the schema successfully.
            fresh = catalog.load_table(f"{ns}.t")
            return f"OK: {fresh.schema().fields[0].field_type}"
        except Exception as e:
            return f"FAIL: {type(e).__name__}: {str(e)[:100]}"
        finally:
            _teardown(catalog, ns)

    d_result = _scenario(pyiceberg)
    b_result = _scenario(baseline_pyiceberg)
    print(f"\n[ATTR] nested type round-trip: duckicelake={d_result} baseline={b_result}")
    if d_result.startswith("FAIL") and b_result.startswith("FAIL"):
        pytest.skip(
            f"Both fail — Iceberg-ecosystem issue, not a duckicelake bug. "
            f"duckicelake: {d_result}, baseline: {b_result}"
        )
    if d_result.startswith("FAIL") and b_result.startswith("OK"):
        pytest.fail(
            f"Confirmed duckicelake bug: nested types broken end-to-end. "
            f"Baseline round-trips: {b_result}; duckicelake: {d_result}"
        )


@pytest.mark.xfail(
    reason=(
        "BASELINE-CONFIRMED duckicelake bug: baseline applies the "
        "int→long promotion as the spec mandates; duckicelake returns "
        "501. See RESULTS.md."
    ),
    strict=True,
)
def test_int_long_promotion_attribution(pyiceberg, baseline_pyiceberg):
    """RESULTS.md: int → long promotion returns 501 on duckicelake.
    Spec allows it. Does baseline allow it?"""
    from pyiceberg.types import LongType

    def _scenario(catalog):
        ns = _ns_setup(catalog)
        try:
            schema = Schema(NestedField(1, "id", IntegerType(), required=True))
            table = catalog.create_table(f"{ns}.t", schema=schema)
            with table.update_schema() as us:
                us.update_column("id", field_type=LongType())
            fresh = catalog.load_table(f"{ns}.t")
            t = fresh.schema().fields[0].field_type
            return f"OK: {t}"
        except Exception as e:
            return f"FAIL: {type(e).__name__}: {str(e)[:100]}"
        finally:
            _teardown(catalog, ns)

    d = _scenario(pyiceberg)
    b = _scenario(baseline_pyiceberg)
    print(f"\n[ATTR] int→long promotion: duckicelake={d} baseline={b}")
    if d.startswith("FAIL") and b.startswith("FAIL"):
        pytest.skip(f"Both fail — possibly PyIceberg-side. duckicelake: {d}, baseline: {b}")
    if d.startswith("FAIL") and b.startswith("OK"):
        pytest.fail(
            f"Confirmed duckicelake bug: int→long is spec-allowed but "
            f"duckicelake rejects. duckicelake: {d}, baseline: {b}"
        )


@pytest.mark.xfail(
    reason=(
        "BASELINE-CONFIRMED duckicelake bug: baseline applies the "
        "rename and the new field name appears in subsequent LoadTable "
        "responses; duckicelake silently drops the action. See RESULTS.md."
    ),
    strict=True,
)
def test_rename_column_attribution(pyiceberg, baseline_pyiceberg):
    """RESULTS.md: rename-column commit accepted on duckicelake but not
    applied. Does baseline apply it?"""
    def _scenario(catalog):
        ns = _ns_setup(catalog)
        try:
            schema = Schema(
                NestedField(1, "id", IntegerType(), required=True),
                NestedField(2, "v", StringType(), required=False),
            )
            table = catalog.create_table(f"{ns}.t", schema=schema)
            with table.update_schema() as us:
                us.rename_column("v", "value")
            fresh = catalog.load_table(f"{ns}.t")
            return [f.name for f in fresh.schema().fields]
        finally:
            _teardown(catalog, ns)

    d = _scenario(pyiceberg)
    b = _scenario(baseline_pyiceberg)
    print(f"\n[ATTR] rename-column field names: duckicelake={d} baseline={b}")
    if "value" in d and "value" in b:
        pytest.skip("Both rename successfully — re-classify the finding.")
    if "value" not in d and "value" in b:
        pytest.fail(
            f"Confirmed duckicelake bug: rename silently dropped. "
            f"duckicelake fields: {d}, baseline fields: {b}"
        )
    if "value" not in d and "value" not in b:
        pytest.skip(f"Both fail to apply rename — PyIceberg or spec issue. d={d} b={b}")

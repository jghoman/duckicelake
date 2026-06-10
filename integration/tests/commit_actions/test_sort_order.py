"""`add-sort-order` + `set-default-sort-order`.

Phase 2 found a severe bug: sort-order fields **leak across tables**
in the proxy. A `LoadTable` response for a freshly-created table can
include sort-order fields written by prior commits on *other* tables.
See `tests/regressions/test_sort_order_leak.py` and RESULTS.md.

Until the leakage is fixed, this file pins the action as accepted and
the response shape as documented; deeper field-by-field assertions
are unreliable and live in the regression suite."""
from __future__ import annotations

import pytest


def _make_table(http_client, catalog_name, ns):
    http_client.post(
        f"/v1/{catalog_name}/namespaces/{ns}/tables",
        json={
            "name": "t",
            "schema": {
                "type": "struct",
                "schema-id": 0,
                "fields": [
                    {"id": 1, "name": "id", "type": "long", "required": True},
                    {"id": 2, "name": "ts", "type": "timestamp", "required": False},
                ],
            },
        },
    ).raise_for_status()


def _add_sort_order(http_client, catalog_name, ns, fields):
    return http_client.post(
        f"/v1/{catalog_name}/namespaces/{ns}/tables/t",
        json={
            "requirements": [],
            "updates": [
                {
                    "action": "add-sort-order",
                    "sort-order": {"order-id": 1, "fields": fields},
                },
                {"action": "set-default-sort-order", "sort-order-id": 1},
            ],
        },
    )


def test_add_sort_order_accepted(http_client, catalog_name, namespace):
    """Action accepted with 200 — the bare minimum."""
    _make_table(http_client, catalog_name, namespace)
    r = _add_sort_order(
        http_client, catalog_name, namespace,
        [{
            "source-id": 2, "transform": "identity",
            "direction": "asc", "null-order": "nulls-last",
        }],
    )
    assert r.status_code == 200, r.text


def test_default_sort_order_id_advances(http_client, catalog_name, namespace):
    """Default sort-order id moves to the new one regardless of the
    cross-table content leakage."""
    _make_table(http_client, catalog_name, namespace)
    _add_sort_order(
        http_client, catalog_name, namespace,
        [{
            "source-id": 2, "transform": "identity",
            "direction": "asc", "null-order": "nulls-last",
        }],
    ).raise_for_status()
    md = http_client.get(
        f"/v1/{catalog_name}/namespaces/{namespace}/tables/t"
    ).json()["metadata"]
    assert md["default-sort-order-id"] == 1


@pytest.mark.regression
@pytest.mark.xfail(
    reason=(
        "BASELINE-CONFIRMED duckicelake bug: `add-sort-order` on table B "
        "returns a sort-order containing fields from earlier writes on "
        "*other* tables. Baseline scopes per-table correctly (1 field); "
        "duckicelake leaks (≥2). When the leak is fixed, this xfail "
        "flips to XPASS and CI surfaces the change. See RESULTS.md."
    ),
    strict=True,
)
def test_sort_order_leaks_fields_across_tables(
    http_client, catalog_name, namespace, unique_name
):
    """Steps:
      1. Make table A; add a sort-order with one field (source-id 1 asc).
      2. Make table B in a *different* namespace; add a sort-order with
         one field (source-id 1 desc).
      3. LoadTable B — assert sort-order has EXACTLY 1 field (spec-correct
         behavior). The xfail records that today it has >=2."""
    ns_a = unique_name()
    http_client.post(
        f"/v1/{catalog_name}/namespaces",
        json={"namespace": [ns_a], "properties": {}},
    ).raise_for_status()
    http_client.post(
        f"/v1/{catalog_name}/namespaces/{ns_a}/tables",
        json={
            "name": "ta",
            "schema": {
                "type": "struct", "schema-id": 0,
                "fields": [{"id": 1, "name": "id", "type": "long", "required": True}],
            },
        },
    ).raise_for_status()
    http_client.post(
        f"/v1/{catalog_name}/namespaces/{ns_a}/tables/ta",
        json={
            "requirements": [],
            "updates": [
                {"action": "add-sort-order", "sort-order": {
                    "order-id": 1,
                    "fields": [{
                        "source-id": 1, "transform": "identity",
                        "direction": "asc", "null-order": "nulls-last",
                    }],
                }},
                {"action": "set-default-sort-order", "sort-order-id": 1},
            ],
        },
    ).raise_for_status()

    _make_table(http_client, catalog_name, namespace)
    http_client.post(
        f"/v1/{catalog_name}/namespaces/{namespace}/tables/t",
        json={
            "requirements": [],
            "updates": [
                {"action": "add-sort-order", "sort-order": {
                    "order-id": 1,
                    "fields": [{
                        "source-id": 1, "transform": "identity",
                        "direction": "desc", "null-order": "nulls-first",
                    }],
                }},
                {"action": "set-default-sort-order", "sort-order-id": 1},
            ],
        },
    ).raise_for_status()

    md = http_client.get(
        f"/v1/{catalog_name}/namespaces/{namespace}/tables/t"
    ).json()["metadata"]
    so = next(s for s in md["sort-orders"] if s["order-id"] == 1)
    # Spec-correct: B's sort-order should have exactly one field (the
    # one we just set). xfail records the current broken behavior
    # (>=2 because of cross-table leakage).
    assert len(so["fields"]) == 1, (
        f"Sort-order leakage still present: B has {len(so['fields'])} fields"
    )

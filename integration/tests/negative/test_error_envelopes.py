"""Spec-compliance audit for 4xx/5xx error envelope shape.

The Iceberg REST spec defines the error envelope as:

    {"error": {"message": "...", "type": "<ExceptionClassName>",
               "code": <http-status-int>}}

Spec-conformant clients (Trino, Spark, iceberg-core consumers) parse
this `error.type` field to drive behavior — see the Trino "View does
not exist" misdispatch in RESULTS.md.

This file systematically walks the error-returning paths and asserts:
  1. The response body parses as JSON.
  2. There's an `error` object at the top level (not FastAPI's `detail`).
  3. `error.type` matches the Iceberg-spec exception type for the
     resource being looked up.

Result of running this audit (committed state):
  ✓ Namespace 404s: correct envelope + type.
  ✓ 409 conflicts: correct envelope + type.
  ✓ 501 unimplemented: correct envelope + type.
  ✗ Table 404: envelope OK but type is NoSuchNamespaceException
    (should be NoSuchTableException).
  ✗ View 404: envelope OK but type is NoSuchNamespaceException
    (should be NoSuchViewException) — root cause of Trino read break.
  ✗ Pydantic 422: returns FastAPI's `{detail: [...]}` envelope, not
    Iceberg spec."""
from __future__ import annotations

import pytest


def _table_body(name: str) -> dict:
    return {
        "name": name,
        "schema": {
            "type": "struct", "schema-id": 0,
            "fields": [{"id": 1, "name": "id", "type": "long", "required": True}],
        },
    }


def _assert_iceberg_error(r, *, expected_type: str | None, expected_code: int):
    """Assert the response carries the Iceberg-spec error envelope shape
    and (optionally) the expected exception type."""
    assert r.status_code == expected_code, (
        f"Expected {expected_code}, got {r.status_code}. Body: {r.text}"
    )
    try:
        body = r.json()
    except Exception as e:
        pytest.fail(f"Response body is not JSON: {e}. Body: {r.text!r}")

    assert "error" in body, (
        f"Response missing top-level `error` object. Body: {body}"
    )
    err = body["error"]
    assert isinstance(err, dict), f"`error` must be an object, got {type(err)}"
    assert "message" in err, f"Missing `error.message`. Body: {body}"
    assert "type" in err, f"Missing `error.type`. Body: {body}"
    assert "code" in err, f"Missing `error.code`. Body: {body}"
    assert err["code"] == expected_code, (
        f"`error.code` ({err['code']}) doesn't match status ({expected_code})"
    )
    if expected_type is not None:
        assert err["type"] == expected_type, (
            f"`error.type` is {err['type']!r}, expected {expected_type!r}. "
            f"Body: {body}"
        )


# ---- Correct behavior: namespace ---------------------------------------


def test_missing_namespace_GET_envelope(http_client, catalog_name):
    r = http_client.get(f"/v1/{catalog_name}/namespaces/never_existed")
    _assert_iceberg_error(
        r, expected_type="NoSuchNamespaceException", expected_code=404
    )


def test_missing_namespace_DELETE_envelope(http_client, catalog_name):
    r = http_client.delete(f"/v1/{catalog_name}/namespaces/never_existed")
    _assert_iceberg_error(
        r, expected_type="NoSuchNamespaceException", expected_code=404
    )


def test_list_tables_in_missing_namespace_envelope(http_client, catalog_name):
    r = http_client.get(f"/v1/{catalog_name}/namespaces/never_existed/tables")
    _assert_iceberg_error(
        r, expected_type="NoSuchNamespaceException", expected_code=404
    )


# ---- Bug: table 404 has wrong exception type ---------------------------


@pytest.mark.regression
@pytest.mark.xfail(
    reason=(
        "BASELINE-CONFIRMED duckicelake bug: missing-table 404 returns "
        "type `NoSuchNamespaceException`; spec mandates "
        "`NoSuchTableException`. Envelope shape is correct; only the "
        "type field is wrong. See RESULTS.md."
    ),
    strict=True,
)
def test_missing_table_GET_envelope(http_client, catalog_name, namespace):
    r = http_client.get(f"/v1/{catalog_name}/namespaces/{namespace}/tables/never_made")
    _assert_iceberg_error(
        r, expected_type="NoSuchTableException", expected_code=404
    )


@pytest.mark.regression
@pytest.mark.xfail(reason="Same wrong type as GET; see above.", strict=True)
def test_missing_table_DELETE_envelope(http_client, catalog_name, namespace):
    r = http_client.delete(f"/v1/{catalog_name}/namespaces/{namespace}/tables/never_made")
    _assert_iceberg_error(
        r, expected_type="NoSuchTableException", expected_code=404
    )


# ---- Bug: view 404 has wrong exception type (Trino's blocker) ----------


@pytest.mark.regression
@pytest.mark.xfail(
    reason=(
        "BASELINE-CONFIRMED duckicelake bug: missing-view 404 returns "
        "type `NoSuchNamespaceException`; spec mandates "
        "`NoSuchViewException`. This is the root cause of Trino's "
        "inability to SELECT from duckicelake tables (Trino calls the "
        "view endpoint first and bails on what it interprets as 'the "
        "namespace doesn't exist')."
    ),
    strict=True,
)
def test_missing_view_GET_envelope(http_client, catalog_name, namespace):
    r = http_client.get(f"/v1/{catalog_name}/namespaces/{namespace}/views/never_made")
    _assert_iceberg_error(
        r, expected_type="NoSuchViewException", expected_code=404
    )


# ---- Correct behavior: 409 conflict ------------------------------------


def test_duplicate_namespace_envelope(http_client, catalog_name, namespace):
    r = http_client.post(
        f"/v1/{catalog_name}/namespaces",
        json={"namespace": [namespace], "properties": {}},
    )
    _assert_iceberg_error(
        r, expected_type="AlreadyExistsException", expected_code=409
    )


def test_duplicate_table_envelope(http_client, catalog_name, namespace):
    body = _table_body("t")
    http_client.post(
        f"/v1/{catalog_name}/namespaces/{namespace}/tables", json=body
    ).raise_for_status()
    r = http_client.post(
        f"/v1/{catalog_name}/namespaces/{namespace}/tables", json=body
    )
    _assert_iceberg_error(
        r, expected_type="AlreadyExistsException", expected_code=409
    )


# ---- Correct behavior: 501 unsupported ---------------------------------


def test_stage_create_envelope(http_client, catalog_name, namespace):
    r = http_client.post(
        f"/v1/{catalog_name}/namespaces/{namespace}/tables",
        json={"name": "s", "stage-create": True, **_table_body("s")},
    )
    _assert_iceberg_error(
        r, expected_type="NotImplementedException", expected_code=501
    )


# ---- Bug: pydantic 422 uses FastAPI's `detail` envelope ----------------


@pytest.mark.regression
@pytest.mark.xfail(
    reason=(
        "duckicelake bug: Pydantic 422s (missing required fields, "
        "wrong types) return FastAPI's `{\"detail\": [...]}` envelope "
        "instead of the Iceberg-spec `{\"error\": {...}}` envelope. "
        "Spec-conformant clients parse `error.type` to drive behavior; "
        "the bare `detail` shape is unparseable. Either add a "
        "RequestValidationError handler that converts to spec shape, "
        "or pre-validate request bodies and return 400 with the spec "
        "envelope."
    ),
    strict=True,
)
def test_missing_required_field_envelope(http_client, catalog_name):
    r = http_client.post(
        f"/v1/{catalog_name}/namespaces", json={"properties": {}}
    )
    assert r.status_code in (400, 422)
    _assert_iceberg_error(
        r, expected_type=None, expected_code=r.status_code
    )

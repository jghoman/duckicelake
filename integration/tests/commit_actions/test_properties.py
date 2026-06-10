"""`set-properties` and `remove-properties` commit actions. Properties
land in the sidecar `duckicelake_table_property` table; the proxy
inlines them on every LoadTable response."""
from __future__ import annotations

import pytest

from _lib.factories import basic_schema


pytestmark = pytest.mark.client_pyiceberg


def _set_props(http_client, catalog_name, ns, table, sets, removes=None):
    return http_client.post(
        f"/v1/{catalog_name}/namespaces/{ns}/tables/{table}",
        json={
            "requirements": [],
            "updates": (
                ([{"action": "set-properties", "updates": sets}] if sets else [])
                + (
                    [{"action": "remove-properties", "removals": removes}]
                    if removes
                    else []
                )
            ),
        },
    )


def test_set_properties_roundtrip(pyiceberg, http_client, catalog_name, namespace):
    pyiceberg.create_table(f"{namespace}.t", schema=basic_schema())
    r = _set_props(
        http_client, catalog_name, namespace, "t",
        {"owner": "qa", "format-version": "1"},
    )
    assert r.status_code == 200, r.text

    fresh = pyiceberg.load_table(f"{namespace}.t")
    props = fresh.properties
    assert props["owner"] == "qa"
    assert props["format-version"] == "1"


def test_remove_properties(pyiceberg, http_client, catalog_name, namespace):
    pyiceberg.create_table(f"{namespace}.t", schema=basic_schema())
    _set_props(
        http_client, catalog_name, namespace, "t", {"a": "1", "b": "2", "c": "3"}
    ).raise_for_status()
    _set_props(
        http_client, catalog_name, namespace, "t", None, removes=["b"]
    ).raise_for_status()

    fresh = pyiceberg.load_table(f"{namespace}.t")
    props = fresh.properties
    assert props.get("a") == "1"
    assert "b" not in props
    assert props.get("c") == "3"


def test_set_and_remove_in_one_commit(
    pyiceberg, http_client, catalog_name, namespace
):
    pyiceberg.create_table(f"{namespace}.t", schema=basic_schema())
    _set_props(
        http_client, catalog_name, namespace, "t", {"a": "1", "b": "2"}
    ).raise_for_status()
    _set_props(
        http_client, catalog_name, namespace, "t",
        {"a": "1new"}, removes=["b"],
    ).raise_for_status()

    fresh = pyiceberg.load_table(f"{namespace}.t")
    assert fresh.properties["a"] == "1new"
    assert "b" not in fresh.properties


def test_remove_unknown_property_is_safe(
    pyiceberg, http_client, catalog_name, namespace
):
    pyiceberg.create_table(f"{namespace}.t", schema=basic_schema())
    r = _set_props(
        http_client, catalog_name, namespace, "t", None, removes=["never_set"]
    )
    # Removing a key that doesn't exist should be a successful no-op
    # per Iceberg's idempotency expectations.
    assert r.status_code == 200, r.text


def test_property_overwrite(pyiceberg, http_client, catalog_name, namespace):
    pyiceberg.create_table(f"{namespace}.t", schema=basic_schema())
    _set_props(http_client, catalog_name, namespace, "t", {"k": "v1"}).raise_for_status()
    _set_props(http_client, catalog_name, namespace, "t", {"k": "v2"}).raise_for_status()
    fresh = pyiceberg.load_table(f"{namespace}.t")
    assert fresh.properties["k"] == "v2"

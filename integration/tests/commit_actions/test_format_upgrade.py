"""`upgrade-format-version` v2 → v3.

The proxy accepts the action and stores it in the sidecar
(`duckicelake.format-version` property). Subsequent materialise emits
v3-shape Avros — verified by the `format-version` field in the
LoadTable response.

This test exercises just the proxy's REST-side acceptance. Writes
against a v3 table via PyIceberg require the `pyiceberg_v3` shim and
live in v3-specific test files."""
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
                "fields": [{"id": 1, "name": "id", "type": "long", "required": True}],
            },
        },
    ).raise_for_status()


def _format_version(http_client, catalog_name, ns, table):
    return http_client.get(
        f"/v1/{catalog_name}/namespaces/{ns}/tables/{table}"
    ).json()["metadata"]["format-version"]


def test_table_defaults_to_v2(http_client, catalog_name, namespace):
    _make_table(http_client, catalog_name, namespace)
    assert _format_version(http_client, catalog_name, namespace, "t") == 2


@pytest.mark.v3
def test_upgrade_to_v3(http_client, catalog_name, namespace):
    _make_table(http_client, catalog_name, namespace)
    r = http_client.post(
        f"/v1/{catalog_name}/namespaces/{namespace}/tables/t",
        json={
            "requirements": [],
            "updates": [
                {"action": "upgrade-format-version", "format-version": 3}
            ],
        },
    )
    assert r.status_code == 200, r.text
    assert _format_version(http_client, catalog_name, namespace, "t") == 3


@pytest.mark.v3
def test_upgrade_v3_is_idempotent(http_client, catalog_name, namespace):
    _make_table(http_client, catalog_name, namespace)
    for _ in range(3):
        r = http_client.post(
            f"/v1/{catalog_name}/namespaces/{namespace}/tables/t",
            json={
                "requirements": [],
                "updates": [
                    {"action": "upgrade-format-version", "format-version": 3}
                ],
            },
        )
        assert r.status_code == 200, r.text
    assert _format_version(http_client, catalog_name, namespace, "t") == 3


@pytest.mark.regression
@pytest.mark.xfail(
    reason=(
        "Bug: Iceberg spec forbids format-version downgrade, but the "
        "proxy silently accepts v3 → v2 with 200 and updates the "
        "sidecar property accordingly. See RESULTS.md."
    ),
    strict=True,
)
def test_downgrade_v3_to_v2_rejected(http_client, catalog_name, namespace):
    """Iceberg spec forbids format-version downgrade. The proxy should
    reject the attempt with a 4xx."""
    _make_table(http_client, catalog_name, namespace)
    http_client.post(
        f"/v1/{catalog_name}/namespaces/{namespace}/tables/t",
        json={
            "requirements": [],
            "updates": [
                {"action": "upgrade-format-version", "format-version": 3}
            ],
        },
    ).raise_for_status()
    r = http_client.post(
        f"/v1/{catalog_name}/namespaces/{namespace}/tables/t",
        json={
            "requirements": [],
            "updates": [
                {"action": "upgrade-format-version", "format-version": 2}
            ],
        },
    )
    assert 400 <= r.status_code < 500, r.text


def test_upgrade_to_v4_rejected(http_client, catalog_name, namespace):
    """v4 doesn't exist yet; the proxy should refuse rather than silently
    accept."""
    _make_table(http_client, catalog_name, namespace)
    r = http_client.post(
        f"/v1/{catalog_name}/namespaces/{namespace}/tables/t",
        json={
            "requirements": [],
            "updates": [
                {"action": "upgrade-format-version", "format-version": 4}
            ],
        },
    )
    assert 400 <= r.status_code < 600, r.text

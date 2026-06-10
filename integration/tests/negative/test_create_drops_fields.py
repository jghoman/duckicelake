"""Regression tests for the CreateTableRequest field-drop bug surfaced
in summary.md: `partition-spec`, `write-order`, and `properties` are
silently ignored on `POST /v1/{prefix}/namespaces/{ns}/tables` instead
of either being persisted or rejected with a 4xx.

A spec-conformant client (Trino, Spark, sometimes PyIceberg) populates
these on create. The right answer is one of:
  1. Persist them as part of the create, like a single atomic commit.
  2. Reject the request with 4xx so the client falls back to the
     separate add-partition-spec / add-sort-order / set-properties
     actions.

Today's behavior is (3): accept and drop. These tests pin the current
behavior so when it changes (we fix it or upstream changes it), the
suite forces a deliberate decision.
"""
from __future__ import annotations

import pytest


def test_create_with_properties_persists_to_sidecar(
    http_client, catalog_name, namespace
):
    """summary.md §4 claimed `properties` were dropped on create. The
    behavior is actually correct — properties round-trip through a
    fresh LoadTable. Pin the positive case so a regression here is
    loud. See RESULTS.md."""
    create = http_client.post(
        f"/v1/{catalog_name}/namespaces/{namespace}/tables",
        json={
            "name": "t",
            "schema": {
                "type": "struct",
                "schema-id": 0,
                "fields": [{"id": 1, "name": "id", "type": "int", "required": True}],
            },
            "properties": {"owner": "qa", "purpose": "regression"},
        },
    )
    create.raise_for_status()
    assert create.json()["metadata"]["properties"].get("owner") == "qa"

    fresh = http_client.get(f"/v1/{catalog_name}/namespaces/{namespace}/tables/t")
    fresh.raise_for_status()
    props = fresh.json()["metadata"]["properties"]
    assert props["owner"] == "qa"
    assert props["purpose"] == "regression"


@pytest.mark.regression
def test_create_with_partition_spec_does_not_persist(
    http_client, catalog_name, namespace
):
    create = http_client.post(
        f"/v1/{catalog_name}/namespaces/{namespace}/tables",
        json={
            "name": "t",
            "schema": {
                "type": "struct",
                "schema-id": 0,
                "fields": [
                    {"id": 1, "name": "id", "type": "int", "required": True},
                    {"id": 2, "name": "country", "type": "string", "required": False},
                ],
            },
            "partition-spec": {
                "spec-id": 0,
                "fields": [
                    {
                        "name": "country",
                        "source-id": 2,
                        "field-id": 1000,
                        "transform": "identity",
                    }
                ],
            },
        },
    )
    create.raise_for_status()
    fresh = http_client.get(f"/v1/{catalog_name}/namespaces/{namespace}/tables/t")
    fresh.raise_for_status()
    specs = fresh.json()["metadata"].get("partition-specs", [])
    # Either no specs, or only the empty default spec — never the one
    # we asked for.
    has_country_partition = any(
        any(f.get("name") == "country" for f in s.get("fields", []))
        for s in specs
    )
    assert not has_country_partition, (
        "partition-spec from CreateTableRequest is now persisted — "
        "update summary.md and remove this regression pin."
    )

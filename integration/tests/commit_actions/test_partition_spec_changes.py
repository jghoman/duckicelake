"""Partition spec evolution via the `add-partition-spec` commit action.

PyIceberg's `update_spec()` API issues the **new-name** action
`add-spec`, which the proxy does not currently recognise (see
RESULTS.md). Bulk of these tests use direct REST with the **old-name**
`add-partition-spec`, which the proxy *does* implement and which the
README documents.

One PyIceberg-driven test is kept as an xfail regression pin so the
day the proxy accepts the new name, the suite goes loud.

`void` transform 501 is exercised separately in
`negative/test_unsupported.py`."""
from __future__ import annotations

import pytest


pytestmark = pytest.mark.client_pyiceberg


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
                    {"id": 2, "name": "country", "type": "string", "required": False},
                    {"id": 3, "name": "ts", "type": "timestamp", "required": False},
                ],
            },
        },
    ).raise_for_status()


def _add_spec(http_client, catalog_name, ns, fields):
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


def _spec_fields(http_client, catalog_name, ns):
    r = http_client.get(f"/v1/{catalog_name}/namespaces/{ns}/tables/t")
    r.raise_for_status()
    md = r.json()["metadata"]
    spec = next(s for s in md["partition-specs"] if s["spec-id"] == md["default-spec-id"])
    return spec["fields"]


# ----- supported transforms via direct REST ------------------------------


def test_identity_transform(http_client, catalog_name, namespace):
    _make_table(http_client, catalog_name, namespace)
    r = _add_spec(
        http_client, catalog_name, namespace,
        [{"name": "country", "source-id": 2, "field-id": 1000, "transform": "identity"}],
    )
    assert r.status_code == 200, r.text
    fields = _spec_fields(http_client, catalog_name, namespace)
    assert any(f["transform"] == "identity" for f in fields)


@pytest.mark.parametrize("granularity", ["year", "month", "day", "hour"])
def test_time_transforms(http_client, catalog_name, namespace, granularity):
    _make_table(http_client, catalog_name, namespace)
    r = _add_spec(
        http_client, catalog_name, namespace,
        [{
            "name": f"ts_{granularity}",
            "source-id": 3,
            "field-id": 1000,
            "transform": granularity,
        }],
    )
    assert r.status_code == 200, r.text
    fields = _spec_fields(http_client, catalog_name, namespace)
    assert any(f["transform"] == granularity for f in fields)


@pytest.mark.parametrize("n", [4, 16, 64])
def test_bucket_transform(http_client, catalog_name, namespace, n):
    _make_table(http_client, catalog_name, namespace)
    r = _add_spec(
        http_client, catalog_name, namespace,
        [{
            "name": f"country_bucket_{n}",
            "source-id": 2,
            "field-id": 1000,
            "transform": f"bucket[{n}]",
        }],
    )
    assert r.status_code == 200, r.text
    fields = _spec_fields(http_client, catalog_name, namespace)
    assert any(f["transform"] == f"bucket[{n}]" for f in fields)


@pytest.mark.parametrize("width", [4, 16])
def test_truncate_transform(http_client, catalog_name, namespace, width):
    _make_table(http_client, catalog_name, namespace)
    r = _add_spec(
        http_client, catalog_name, namespace,
        [{
            "name": f"country_trunc_{width}",
            "source-id": 2,
            "field-id": 1000,
            "transform": f"truncate[{width}]",
        }],
    )
    assert r.status_code == 200, r.text
    fields = _spec_fields(http_client, catalog_name, namespace)
    assert any(f["transform"] == f"truncate[{width}]" for f in fields)


def test_multi_field_spec(http_client, catalog_name, namespace):
    _make_table(http_client, catalog_name, namespace)
    r = _add_spec(
        http_client, catalog_name, namespace,
        [
            {"name": "country", "source-id": 2, "field-id": 1000, "transform": "identity"},
            {"name": "ts_day", "source-id": 3, "field-id": 1001, "transform": "day"},
        ],
    )
    assert r.status_code == 200, r.text
    fields = _spec_fields(http_client, catalog_name, namespace)
    assert len(fields) == 2


# ----- regression pin for the action-name bug ----------------------------


@pytest.mark.regression
@pytest.mark.xfail(
    reason=(
        "Bug: PyIceberg issues the spec-current action name `add-spec` "
        "but the proxy only recognises the older `add-partition-spec`. "
        "Direct REST with the old name works (verified). PyIceberg can't "
        "evolve partition specs end-to-end until both names are accepted. "
        "See RESULTS.md."
    ),
    strict=True,
    raises=NotImplementedError,
)
def test_pyiceberg_update_spec_uses_add_spec_name(pyiceberg, namespace):
    from pyiceberg.schema import Schema
    from pyiceberg.transforms import IdentityTransform
    from pyiceberg.types import LongType, NestedField, StringType

    table = pyiceberg.create_table(
        f"{namespace}.t",
        schema=Schema(
            NestedField(1, "id", LongType(), required=True),
            NestedField(2, "country", StringType(), required=False),
        ),
    )
    with table.update_spec() as us:
        us.add_field("country", IdentityTransform())

    fresh = pyiceberg.load_table(f"{namespace}.t")
    spec = next(
        s for s in fresh.metadata.partition_specs
        if s.spec_id == fresh.metadata.default_spec_id
    )
    assert any(isinstance(f.transform, IdentityTransform) for f in spec.fields)

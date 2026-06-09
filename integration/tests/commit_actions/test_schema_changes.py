"""`add-schema` + `set-current-schema` via PyIceberg's
`update_schema()` API."""
from __future__ import annotations

import pytest
from pyiceberg.types import IntegerType, LongType, StringType

from _lib.factories import basic_arrow_rows, basic_schema


pytestmark = pytest.mark.client_pyiceberg


def test_add_column(pyiceberg, namespace):
    table = pyiceberg.create_table(f"{namespace}.t", schema=basic_schema())
    table.append(basic_arrow_rows([1, 2]))

    with table.update_schema() as us:
        us.add_column("extra", IntegerType(), required=False)

    fresh = pyiceberg.load_table(f"{namespace}.t")
    field_names = [f.name for f in fresh.schema().fields]
    assert "extra" in field_names


def test_drop_column(pyiceberg, namespace):
    table = pyiceberg.create_table(f"{namespace}.t", schema=basic_schema())

    with table.update_schema() as us:
        us.delete_column("v")

    fresh = pyiceberg.load_table(f"{namespace}.t")
    field_names = [f.name for f in fresh.schema().fields]
    assert "v" not in field_names
    assert "id" in field_names


@pytest.mark.regression
@pytest.mark.xfail(
    reason=(
        "Bug: rename-column commit action accepted (200 OK) but not "
        "applied. Fresh LoadTable still shows the old field name. "
        "Iceberg spec allows rename freely. See RESULTS.md."
    ),
    strict=True,
)
def test_rename_column(pyiceberg, namespace):
    table = pyiceberg.create_table(f"{namespace}.t", schema=basic_schema())

    with table.update_schema() as us:
        us.rename_column("v", "value")

    fresh = pyiceberg.load_table(f"{namespace}.t")
    field_names = [f.name for f in fresh.schema().fields]
    assert "value" in field_names
    assert "v" not in field_names


@pytest.mark.regression
@pytest.mark.xfail(
    reason=(
        "Bug: spec-allowed int → long type promotion returns 501 "
        "(NotImplementedException). Spec lists this as a valid widening "
        "promotion. See RESULTS.md."
    ),
    strict=True,
    raises=NotImplementedError,
)
def test_promote_int_to_long(pyiceberg, namespace):
    """Iceberg-spec allowed type promotion: int → long."""
    table = pyiceberg.create_table(f"{namespace}.t", schema=basic_schema())

    with table.update_schema() as us:
        us.update_column("id", field_type=LongType())

    fresh = pyiceberg.load_table(f"{namespace}.t")
    id_field = next(f for f in fresh.schema().fields if f.name == "id")
    assert isinstance(id_field.field_type, LongType)


def test_schema_id_advances(pyiceberg, namespace):
    table = pyiceberg.create_table(f"{namespace}.t", schema=basic_schema())
    pre_schema_id = table.schema().schema_id

    with table.update_schema() as us:
        us.add_column("extra", StringType())

    fresh = pyiceberg.load_table(f"{namespace}.t")
    assert fresh.schema().schema_id != pre_schema_id


def test_schemas_history_preserved(pyiceberg, namespace):
    table = pyiceberg.create_table(f"{namespace}.t", schema=basic_schema())

    with table.update_schema() as us:
        us.add_column("a", StringType())
    with table.update_schema() as us:
        us.add_column("b", StringType())

    fresh = pyiceberg.load_table(f"{namespace}.t")
    # `schemas[]` must keep prior schemas, not just the current one.
    assert len(fresh.metadata.schemas) >= 2

"""
Bind the «Ставки» route points to `dict.routepoints`.

`l_rates.origin_point`/`destination_point` were nullable text placeholders that
the application always wrote as NULL. They become UUID references with FOREIGN
KEYs into `dict.routepoints`; the «name (code)» labels are resolved on every
read, exactly like the «Номенклатурная группа» reference in 0052.

Revision ID: 0054_logistics_routepoints
Revises: 0053_plan_aggregate_group_scope
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

from src.config import get_settings

revision: str = "0054_logistics_routepoints"
down_revision: str | None = "0053_plan_aggregate_group_scope"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_FK_ORIGIN = "l_rates_origin_point_id_fkey"
_FK_DESTINATION = "l_rates_destination_point_id_fkey"


def _require_routepoints() -> str:
    """Require the FK target to exist; fail loudly like 0035/0052."""
    schema = get_settings().logistics_dict_schema
    exists = (
        op.get_bind()
        .execute(sa.text("SELECT to_regclass(:name) IS NOT NULL").bindparams(name=f"{schema}.routepoints"))
        .scalar()
    )
    if not exists:
        message = (
            "Для колонок «Пункт отправления/назначения» требуется внешняя таблица "
            f"{schema}.routepoints. Загрузите справочники dict или укажите "
            "LOGISTICS_DICT_SCHEMA."
        )
        raise RuntimeError(message)
    return schema


def upgrade() -> None:
    schema = _require_routepoints()
    op.add_column(
        "l_rates",
        sa.Column(
            "origin_point_id",
            sa.Uuid(),
            nullable=True,
            comment="Пункт отправления (А) → dict.routepoints.id",
        ),
    )
    op.add_column(
        "l_rates",
        sa.Column(
            "destination_point_id",
            sa.Uuid(),
            nullable=True,
            comment="Пункт назначения (Б) → dict.routepoints.id",
        ),
    )
    # An operator may have filled the placeholders with a name or a code;
    # keep those rows attached to the matching route point.
    for old_column, new_column in (
        ("origin_point", "origin_point_id"),
        ("destination_point", "destination_point_id"),
    ):
        op.execute(
            sa.text(
                f"UPDATE l_rates r SET {new_column} = p.id FROM {schema}.routepoints p "  # noqa: S608 — schema is a trusted setting
                f"WHERE r.{new_column} IS NULL AND (r.{old_column} = p.name OR r.{old_column} = p.code)"
            )
        )
    op.drop_column("l_rates", "origin_point")
    op.drop_column("l_rates", "destination_point")
    op.create_foreign_key(
        _FK_ORIGIN,
        "l_rates",
        "routepoints",
        ["origin_point_id"],
        ["id"],
        referent_schema=schema,
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        _FK_DESTINATION,
        "l_rates",
        "routepoints",
        ["destination_point_id"],
        ["id"],
        referent_schema=schema,
        ondelete="RESTRICT",
    )


def downgrade() -> None:
    schema = get_settings().logistics_dict_schema
    op.drop_constraint(_FK_ORIGIN, "l_rates", type_="foreignkey")
    op.drop_constraint(_FK_DESTINATION, "l_rates", type_="foreignkey")
    op.add_column(
        "l_rates",
        sa.Column("origin_point", sa.Text(), nullable=True, comment="Пункт отправления (плейсхолдер)"),
    )
    op.add_column(
        "l_rates",
        sa.Column("destination_point", sa.Text(), nullable=True, comment="Пункт назначения (плейсхолдер)"),
    )
    op.execute(
        sa.text(
            f"UPDATE l_rates r SET origin_point = p.name FROM {schema}.routepoints p "  # noqa: S608 — schema is a trusted setting
            "WHERE r.origin_point IS NULL AND r.origin_point_id = p.id"
        )
    )
    op.execute(
        sa.text(
            f"UPDATE l_rates r SET destination_point = p.name FROM {schema}.routepoints p "  # noqa: S608 — schema is a trusted setting
            "WHERE r.destination_point IS NULL AND r.destination_point_id = p.id"
        )
    )
    op.drop_column("l_rates", "origin_point_id")
    op.drop_column("l_rates", "destination_point_id")

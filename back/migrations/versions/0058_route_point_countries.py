"""Derive route countries from external route points."""

import sqlalchemy as sa
from alembic import op

from src.config import get_settings
from src.external_dict import quote_schema

revision = "0058_route_point_countries"
down_revision = "0057_product_mappings"


def upgrade() -> None:
    op.drop_constraint("l_delivery_routes_country_from_id_fkey", "l_delivery_routes", type_="foreignkey")
    op.drop_constraint("l_delivery_routes_country_to_id_fkey", "l_delivery_routes", type_="foreignkey")
    op.drop_column("l_delivery_routes", "country_from_id")
    op.drop_column("l_delivery_routes", "country_to_id")


def downgrade() -> None:
    op.add_column("l_delivery_routes", sa.Column("country_from_id", sa.Uuid(), nullable=True))
    op.add_column("l_delivery_routes", sa.Column("country_to_id", sa.Uuid(), nullable=True))
    schema = quote_schema(get_settings().logistics_dict_schema)
    op.execute(
        sa.text(
            "UPDATE l_delivery_routes r SET country_from_id = "  # noqa: S608 — schema is validated and quoted
            f"(SELECT p.country_id FROM {schema}.routepoints p WHERE p.id = r.origin_point_id), "
            f"country_to_id = (SELECT p.country_id FROM {schema}.routepoints p WHERE p.id = r.destination_point_id)"
        )
    )
    op.alter_column(
        "l_delivery_routes", "country_from_id", nullable=False, comment="Страна отправления → dict.countries.id"
    )
    op.alter_column(
        "l_delivery_routes", "country_to_id", nullable=False, comment="Страна назначения → dict.countries.id"
    )
    for column in ("country_from_id", "country_to_id"):
        op.create_foreign_key(
            f"l_delivery_routes_{column}_fkey",
            "l_delivery_routes",
            "countries",
            [column],
            ["id"],
            referent_schema=get_settings().logistics_dict_schema,
            ondelete="RESTRICT",
        )

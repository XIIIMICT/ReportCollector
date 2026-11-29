"""
Persist the three dollar rates of «Ставки» next to their ruble sources.

The dollar cells used to be read-only and were derived on every read from the
rubles via the FX constant. They are now editable: the client sends whichever
currency the user typed and the server recomputes/stores the pair, so both
values must survive in `l_rates`. Existing rows are backfilled with the same
`rub / 83.90` conversion the read model used before this migration, rounded to
two places the same way (`ROUND_HALF_UP` for positive amounts).

`net_rate_usd` stays derived from the three stored dollar cells; no extra
column is added for it.

Revision ID: 0044_logistics_usd_rates
Revises: 0043_plan_work_code_revision
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0044_logistics_usd_rates"
down_revision: str | None = "0043_plan_work_code_revision"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_COLUMNS = (
    ("freight_rate_usd", "Ставка фрахта, дол./т"),
    ("ppr_rate_usd", "Ставка погрузочно-разгрузочных работ, дол./т"),
    ("delivery_rate_usd", "Отправка из пункта А до пункта Б, дол./т"),
)


def upgrade() -> None:
    for name, comment in _COLUMNS:
        op.add_column(
            "l_rates",
            sa.Column(name, sa.Numeric(18, 2), nullable=True, comment=comment),
        )
    op.execute(
        sa.text(
            "UPDATE l_rates SET "
            "freight_rate_usd = round(freight_rate_rub / 83.90, 2), "
            "ppr_rate_usd = round(ppr_rate_rub / 83.90, 2), "
            "delivery_rate_usd = round(delivery_rate_rub / 83.90, 2)"
        )
    )
    for name, _comment in _COLUMNS:
        op.alter_column("l_rates", name, existing_type=sa.Numeric(18, 2), nullable=False)


def downgrade() -> None:
    for name, _comment in reversed(_COLUMNS):
        op.drop_column("l_rates", name)

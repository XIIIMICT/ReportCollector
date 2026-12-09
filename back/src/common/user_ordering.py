"""
The one users-dictionary order: ФИО first, email second, id as a tiebreaker.

Every project's users grid, its Excel export and the shared add-user suggest
list must agree. An empty name falls back to the email, comparison is
case-insensitive, and the id makes the order deterministic when both match.
"""

from typing import Any

from sqlalchemy import func
from sqlmodel import col


def user_order_columns(name: Any, email: Any, id_column: Any) -> tuple[Any, ...]:  # noqa: ANN401
    """OrderBy expressions for a query selecting app users."""
    return (
        func.lower(func.coalesce(func.nullif(col(name), ""), col(email))),
        func.lower(func.coalesce(col(email), "")),
        col(id_column),
    )

"""Cross-worker transaction locks for edits and lifecycle transitions."""

from collections.abc import Callable
from functools import wraps
from hashlib import blake2b
from typing import Any

from sqlalchemy import text
from sqlmodel.ext.asyncio.session import AsyncSession

from src.observability import observe_phase


async def lock_project(session: AsyncSession, project: str, *, exclusive: bool = False) -> None:
    """
    Shared gate: edits, form-scoped undo, lease acquisition and imports coexist.

    A shared advisory lock is compatible with other shared locks; only an
    exclusive lock (dictionary writes, lifecycle transitions, row-add/delete)
    conflicts with it. Row-level locks carry edit exclusivity.
    """
    key = int.from_bytes(blake2b(project.encode(), digest_size=8).digest(), signed=True)
    function = "pg_advisory_xact_lock" if exclusive else "pg_advisory_xact_lock_shared"
    with observe_phase("database_lock", "project_exclusive" if exclusive else "project_shared"):
        await (await session.connection()).execute(text(f"SELECT {function}(:key)"), {"key": key})


async def lock_rows(session: AsyncSession, keys: list[str]) -> None:
    """Lock logical rows in stable order, including rows not yet inserted."""
    values = sorted({int.from_bytes(blake2b(value.encode(), digest_size=8).digest(), signed=True) for value in keys})
    if values:
        with observe_phase("database_lock", "rows"):
            await (await session.connection()).execute(
                text(
                    "WITH ordered AS MATERIALIZED ("
                    "SELECT key FROM unnest(CAST(:keys AS bigint[])) AS locks(key) ORDER BY key"
                    ") SELECT pg_advisory_xact_lock(key) FROM ordered"
                ),
                {"keys": values},
            )


def project_write(project: str, *, exclusive: bool = False) -> Callable:
    """Keep a lifecycle gate until the caller commits, including service callers."""

    def decorate(function: Callable) -> Callable:
        # The wrapper forwards whatever the decorated coroutine takes, so its own
        # signature cannot be narrower than `Any`.
        @wraps(function)
        async def wrapped(session: AsyncSession, *args: Any, **kwargs: Any) -> Any:  # noqa: ANN401
            await lock_project(session, project, exclusive=exclusive)
            return await function(session, *args, **kwargs)

        return wrapped

    return decorate

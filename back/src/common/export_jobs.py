"""
Shared export types and paths used by the durable export stack.

Full-table exports either render inline (≤ ``INLINE_EXPORT_MAX_ROWS``) or
become a durable query job managed by ``DurableExportManager``; the old
in-memory queue and its materialized table spec were retired because no
production caller remained. Keep the job DTOs, artifact paths and the
``GenerateCoroutine`` alias here as the single contract for that stack.
"""

import logging
import os
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Literal, Protocol

from pydantic import BaseModel

from src.config import get_settings

LOGGER = logging.getLogger("reportcollector.application")


def export_dir() -> Path:
    """Use EXPORT_DIR, or an exports directory on the existing persistent log volume."""
    configured = os.environ.get("EXPORT_DIR")
    base = Path(configured) if configured else Path(get_settings().log_file).resolve().parent / "exports"
    base.mkdir(parents=True, exist_ok=True)
    return base


def part_path(job_id: str) -> Path:
    """Return the growing file a job's generator writes (renamed to final on success)."""
    return export_dir() / f"{job_id}.part"


def final_path(job_id: str) -> Path:
    """Return the finished, downloadable file of a job."""
    return export_dir() / f"{job_id}.xlsx"


class ExportJobSpecLike(Protocol):
    """The three fields the manager reads from a project's spec."""

    @property
    def file_name(self) -> str: ...

    @property
    def total(self) -> int: ...

    @property
    def cache_key(self) -> str: ...


class ExportSpec(BaseModel):
    """Common fields of a serializable durable export specification."""

    file_name: str
    total: int
    cache_key: str


@dataclass(slots=True)
class ExportJob:
    id: str
    user_id: str
    spec: ExportJobSpecLike
    status: Literal["pending", "running", "done", "failed"] = "pending"
    progress: int = 0
    path: Path | None = None
    error: str | None = None
    created_at: float = field(default_factory=time.monotonic)
    # Final file size in bytes (known only once done; a live download that
    # streamed the growing file does not need it).
    size: int | None = None
    request_id: str | None = None
    artifact_key: str | None = None
    phase: str | None = None
    attempt: int = 0
    started_at: datetime | None = None
    heartbeat_at: datetime | None = None

    @property
    def file_id(self) -> str:
        """Durable jobs isolate every attempt; legacy jobs use their job ID."""
        return self.artifact_key or self.id


GenerateCoroutine = Callable[[ExportJob], Awaitable[None]]


class ExportJobRead(BaseModel):
    """The job status the front polls / downloads by."""

    id: str
    status: Literal["pending", "running", "done", "failed"]
    progress: int
    total: int
    fileName: str
    error: str | None = None
    phase: str | None = None
    attempt: int = 0
    startedAt: datetime | None = None
    heartbeatAt: datetime | None = None

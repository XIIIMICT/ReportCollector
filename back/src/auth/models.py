from datetime import UTC, datetime
from enum import StrEnum
from uuid import UUID, uuid4

from pydantic import EmailStr
from sqlalchemy import Boolean, Column, DateTime, ForeignKey, Index, Text, text
from sqlalchemy import Enum as SAEnum
from sqlmodel import Field, SQLModel

from src.common.audit import UpdaterDisplay, configure_updater
from src.common.data_catalog import apply_table_comments


def utc_now() -> datetime:
    return datetime.now(UTC)


class ProjectRole(StrEnum):
    """Fixed set of project roles. Hardcoded; the DB stores an enum."""

    ADMIN = "admin"
    REVIEWER = "reviewer"
    ASSET_WORKER = "asset_worker"
    # «Заблокирован»: the user sees the project in no list and opens nothing.
    # It replaces the old "no access" flag at the UI level; `UserRole.is_active`
    # stays as the derived access bit every resolver already reads.
    BLOCKED = "blocked"


class Theme(StrEnum):
    """UI theme. Stored as a DB enum (user_theme), not free text."""

    SYSTEM = "system"
    LIGHT = "light"
    DARK = "dark"


class User(SQLModel, table=True):
    __tablename__ = "app_users"

    id: UUID = Field(default_factory=uuid4, primary_key=True)
    oidc_sub: str | None = Field(default=None, sa_column=Column(Text, nullable=True))
    preferred_username: str | None = Field(default=None, sa_column=Column(Text, nullable=True))
    # EmailStr: the format is validated by pydantic on create/update.
    # Case is normalized separately (normalize_email) — addresses are case-insensitive.
    email: EmailStr | None = Field(default=None, sa_column=Column(Text, unique=True, index=True, nullable=True))
    name: str | None = Field(default=None, sa_column=Column(Text, nullable=True))
    email_verified: bool | None = Field(default=None, sa_column=Column(Boolean, nullable=True))
    password_hash: str | None = Field(default=None, sa_column=Column(Text, nullable=True))
    last_authenticated_at: datetime | None = Field(
        default=None, sa_column=Column(DateTime(timezone=True), nullable=True)
    )
    # Global account ban. Access to a specific project is determined by the
    # per-project is_active flag in UserRole.
    is_deleted: bool = Field(default=False, sa_column=Column(Boolean, nullable=False, server_default="false"))
    theme: Theme = Field(
        default=Theme.SYSTEM,
        sa_column=Column(
            SAEnum(Theme, name="user_theme", values_callable=lambda enum: [item.value for item in enum]),
            nullable=False,
            server_default="system",
        ),
    )
    created_at: datetime = Field(
        default_factory=utc_now, sa_column=Column(DateTime(timezone=True), nullable=False, server_default=text("now()"))
    )
    updated_at: datetime = Field(
        default_factory=utc_now, sa_column=Column(DateTime(timezone=True), nullable=False, server_default=text("now()"))
    )


class Project(SQLModel, table=True):
    __tablename__ = "projects"

    id: UUID = Field(default_factory=uuid4, primary_key=True)
    key: str = Field(sa_column=Column(Text, unique=True, index=True, nullable=False))
    name: str = Field(sa_column=Column(Text, nullable=False))
    created_at: datetime = Field(
        default_factory=utc_now, sa_column=Column(DateTime(timezone=True), nullable=False, server_default=text("now()"))
    )


class UserRole(UpdaterDisplay, table=True):
    """
    User-project link: per-project role and activation.

    A link with is_active=True grants the user access to the project.
    Provisioning creates links to all projects on first login (is_active=False);
    the project admin enables the flag — and the user can open the project.
    """

    __tablename__ = "user_roles"
    # The composite primary key leads with user_id; queries that list the users
    # of a project filter by project_id alone and need their own index.
    __table_args__ = (Index("ix_user_roles_project", "project_id"),)

    user_id: UUID = Field(
        sa_column=Column(ForeignKey("app_users.id", ondelete="CASCADE"), nullable=False, primary_key=True)
    )
    project_id: UUID = Field(
        sa_column=Column(ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, primary_key=True)
    )
    role: ProjectRole = Field(
        sa_column=Column(
            SAEnum(ProjectRole, name="rm_project_role", values_callable=lambda enum: [item.value for item in enum]),
            nullable=False,
        )
    )
    is_active: bool = Field(default=False, sa_column=Column(Boolean, nullable=False, server_default="false"))
    created_at: datetime = Field(
        default_factory=utc_now, sa_column=Column(DateTime(timezone=True), nullable=False, server_default=text("now()"))
    )
    updated_at: datetime = Field(
        default_factory=utc_now, sa_column=Column(DateTime(timezone=True), nullable=False, server_default=text("now()"))
    )
    updater_user_id: UUID | None = Field(default=None, foreign_key="app_users.id", ondelete="SET NULL")


for _model in (User, Project, UserRole):
    apply_table_comments(SQLModel.metadata.tables[_model.__tablename__])
    if "updater_user_id" in _model.model_fields:
        configure_updater(_model)

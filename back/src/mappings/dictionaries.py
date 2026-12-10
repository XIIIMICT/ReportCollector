"""
Read-only access to the corporate dictionaries of «Мэппинги».

The tables live in the external ``dict`` schema (``product_groups``, ``uom`` and
``orgs``). This module issues SELECTs only: no migration and no seeder creates
or writes them in production, and the API exposes no mutations for them.

A missing table is not an error for the dictionary grid: it returns a short
built-in list and marks the payload ``source="fallback"`` so the UI can warn
that the values are demo data. An existing but EMPTY table is a real empty
dictionary and returns no rows.
"""

import re
from typing import Literal
from uuid import UUID

from sqlalchemy import text
from sqlmodel.ext.asyncio.session import AsyncSession

from src.external_dict import read_organizations

from .constants import (
    FALLBACK_NOMENCLATURE_PRODUCTS,
    FALLBACK_ORGS,
    FALLBACK_PRODUCT_GROUPS,
    FALLBACK_PRODUCTS,
    FALLBACK_UOM,
    MAPPINGS_SOURCE_SCHEMA,
)
from .schemas import (
    MappingsAllowedUnitRead,
    MappingsDictionaryRead,
    MappingsNomenclatureRowRead,
    MappingsOrgRowRead,
    MappingsProductGroupRowRead,
    MappingsProductRowRead,
    MappingsUomRowRead,
)

_IDENTIFIER = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


def _qualified(schema: str, table: str) -> str:
    """Quote a schema-qualified table name (the schema is a trusted constant)."""
    if _IDENTIFIER.fullmatch(schema) is None or _IDENTIFIER.fullmatch(table) is None:
        message = f"Недопустимое имя таблицы: {schema}.{table}"
        raise ValueError(message)
    return f'"{schema}"."{table}"'


qualified_table = _qualified


async def relation_exists(session: AsyncSession, table: str) -> bool:
    """Whether ``dict.<table>`` exists; safe when the schema itself is absent."""
    name = f"{MAPPINGS_SOURCE_SCHEMA}.{table}"
    return bool(await session.scalar(text("SELECT to_regclass(:name) IS NOT NULL").bindparams(name=name)))


def _payload[T](rows: list[T], *, external: bool) -> MappingsDictionaryRead[T]:
    source: Literal["external", "fallback"] = "external" if external else "fallback"
    return MappingsDictionaryRead[T](source=source, rows=rows)


def deleted_label(name: str, deleted: bool) -> str:
    """Keep a soft-deleted reference visible but unmistakably marked."""
    return f"УДАЛЕНО: {name}" if deleted else name


# ─── Groups, units and organizations ─────────────────────────────────────────


async def read_product_groups(session: AsyncSession) -> MappingsDictionaryRead[MappingsProductGroupRowRead]:
    """Read the immutable product-group dictionary (demo rows when absent)."""
    if not await relation_exists(session, "product_groups"):
        return _payload(
            [
                MappingsProductGroupRowRead(id=f"fallback-product-group:{index}", code=code, name=name, parentId=None)
                for index, (code, name) in enumerate(FALLBACK_PRODUCT_GROUPS, start=1)
            ],
            external=False,
        )
    rows = (
        await session.exec(  # ty: ignore[no-matching-overload]
            text(
                f"SELECT id, code, name, is_hazardous, "  # noqa: S608 — whitelisted identifier
                f"btrim(tariff_nomenclature) AS tariff_nomenclature, "  # char(6) is blank-padded
                f"parent_id, created_at, updated_at "
                f"FROM {_qualified(MAPPINGS_SOURCE_SCHEMA, 'product_groups')} "
                "WHERE deleted_at IS NULL ORDER BY name"
            )
        )
    ).all()
    return _payload(
        [
            MappingsProductGroupRowRead(
                id=str(row.id),
                code=row.code,
                name=row.name,
                # The corporate columns are nullable: a NULL flag means
                # «не опасный», a NULL nomenclature means no code to show.
                isHazardous=bool(row.is_hazardous or False),
                tariffNomenclature=row.tariff_nomenclature or "",
                parentId=str(row.parent_id) if row.parent_id is not None else None,
                createdAt=row.created_at,
                updatedAt=row.updated_at,
            )
            for row in rows
        ],
        external=True,
    )


def _order_nomenclature(
    groups: list[MappingsNomenclatureRowRead],
    products: list[MappingsNomenclatureRowRead],
) -> list[MappingsNomenclatureRowRead]:
    """
    Flatten the parent→children tree in an order the tree plugin can reuse.

    RevoGrid trims hidden descendants but keeps the source order of siblings, so
    «сначала продукты, потом группы» is achieved by emitting products first at
    every level. Rows whose parent is missing are promoted to roots instead of
    being silently dropped.
    """
    group_ids = {group.id for group in groups}
    children: dict[str | None, list[tuple[int, MappingsNomenclatureRowRead]]] = {}
    for product in products:
        parent = product.parentId if product.parentId in group_ids else None
        children.setdefault(parent, []).append((0, product))
    for group in groups:
        parent = group.parentId if group.parentId in group_ids else None
        children.setdefault(parent, []).append((1, group))

    # Direct children only: the same normalized map drives both the tree order
    # and the count, so a group counts its products and subgroups hanging off
    # it but not grandchildren. Products are leaves.
    for group in groups:
        group.childCount = len(children.get(group.id, ()))
    for product in products:
        product.childCount = 0

    ordered: list[MappingsNomenclatureRowRead] = []
    visited: set[str] = set()

    def walk(parent: str | None, level: int) -> None:
        for _, row in sorted(children.get(parent, []), key=lambda entry: entry[0]):
            if row.id in visited:
                continue
            visited.add(row.id)
            row.level = level
            ordered.append(row)
            if row.itemType == "Группа":
                walk(row.id, level + 1)

    walk(None, 0)
    # A self-referencing foreign key permits cycles. Surface every unrooted
    # component and break its first back edge in the read model only.
    for group in groups:
        if group.id in visited:
            continue
        parent = group.parentId
        if parent in group_ids:
            owner = next(row for row in groups if row.id == parent)
            owner.childCount -= 1
        group.parentId = None
        visited.add(group.id)
        group.level = 0
        ordered.append(group)
        walk(group.id, 1)
    return ordered


def _fallback_nomenclature() -> list[MappingsNomenclatureRowRead]:
    """Demo tree shown when neither external table exists."""
    groups = [
        MappingsNomenclatureRowRead(
            id=f"fallback-product-group:{index}",
            itemType="Группа",
            code=code,
            name=name,
        )
        for index, (code, name) in enumerate(FALLBACK_PRODUCT_GROUPS, start=1)
    ]
    # One nested group so the tree is visible in the demo data too.
    groups[1].parentId = groups[0].id
    products = [
        MappingsNomenclatureRowRead(
            id=f"fallback-product:{group_index}:{uom_index}",
            itemType="Продукт",
            code=code,
            name=fullname,
            parentId=f"fallback-product-group:{group_index}",
            uom=FALLBACK_UOM[uom_index - 1],
        )
        for group_index, code, fullname, uom_index in FALLBACK_NOMENCLATURE_PRODUCTS
    ]
    return _order_nomenclature(groups, products)


async def read_nomenclature(
    session: AsyncSession, *, schema: str | None = None, include_units: bool = True
) -> MappingsDictionaryRead[MappingsNomenclatureRowRead]:
    """Read groups and products into one tree (`parentId` = the owning group)."""
    schema = schema or MAPPINGS_SOURCE_SCHEMA
    groups_exist = await _schema_relation_exists(session, schema, "product_groups")
    products_exist = await _schema_relation_exists(session, schema, "products")
    if not groups_exist and not products_exist:
        return _payload(_fallback_nomenclature(), external=False)

    groups: list[MappingsNomenclatureRowRead] = []
    if groups_exist:
        rows = (
            await session.exec(  # ty: ignore[no-matching-overload]
                text(
                    f"SELECT id, code, name, is_hazardous, "  # noqa: S608 — whitelisted identifier
                    f"btrim(tariff_nomenclature) AS tariff_nomenclature, "  # char(6) is blank-padded
                    f"parent_id, created_at, updated_at "
                    f"FROM {_qualified(schema, 'product_groups')} "
                    "WHERE deleted_at IS NULL ORDER BY name"
                )
            )
        ).all()
        groups = [
            MappingsNomenclatureRowRead(
                id=str(row.id),
                itemType="Группа",
                code=row.code,
                name=row.name,
                # NULL stays NULL: a group with no corporate flag gets an EMPTY
                # «Опасный» cell (the nullable-boolean contract of the plan's
                # «Наличие МТР»), not an unchecked checkbox.
                isHazardous=row.is_hazardous,
                tariffNomenclature=row.tariff_nomenclature or "",
                parentId=str(row.parent_id) if row.parent_id is not None else None,
                createdAt=row.created_at,
                updatedAt=row.updated_at,
            )
            for row in rows
        ]
    # Products have no corporate hazard column of their own: the flag belongs
    # to the owning group and is projected onto every product in that group.
    # A group with a NULL flag keeps NULL on its products too (empty cell).
    hazard_by_group = {group.id: group.isHazardous for group in groups}

    products: list[MappingsNomenclatureRowRead] = []
    if products_exist:
        uom_join = ""
        unit_label = "NULL"
        package_label = "NULL"
        package_unit = "NULL"
        coefficient = "NULL"
        count = "NULL"
        reference_uom = "NULL"
        has_units = include_units and await _schema_relation_exists(session, schema, "uom")
        has_packaging = include_units and await _schema_relation_exists(session, schema, "packaging")
        if has_units:
            units = _qualified(schema, "uom")
            uom_join += f" LEFT JOIN {units} u ON u.id = p.uom_id AND u.deleted_at IS NULL"
            unit_label = "u.shortname"
            coefficient = "u.conv_coeff"
        if has_packaging:
            packaging = _qualified(schema, "packaging")
            uom_join += f" LEFT JOIN {packaging} pk ON pk.id = p.packaging_id"
            package_label = "pk.name"
            count = "pk.count"
            if has_units:
                uom_join += f" LEFT JOIN {units} pu ON pu.id = pk.uom_id AND pu.deleted_at IS NULL"
                package_unit = "pu.shortname"
                coefficient = "COALESCE(pu.conv_coeff, u.conv_coeff)"
        if has_units:
            uom_join += (
                f" LEFT JOIN {units} ref ON ref.id = CASE WHEN pu.id IS NOT NULL THEN pu.parent_id ELSE u.parent_id END AND ref.deleted_at IS NULL"
                if has_packaging
                else f" LEFT JOIN {units} ref ON ref.id = u.parent_id AND ref.deleted_at IS NULL"
            )
            product_reference = (
                "CASE WHEN u.conv_coeff IS NOT NULL "
                "THEN CASE WHEN u.parent_id IS NULL THEN u.shortname ELSE ref.shortname END END"
            )
            reference_uom = (
                f"CASE WHEN pk.id IS NULL THEN {product_reference} ELSE ref.shortname END"
                if has_packaging
                else product_reference
            )
        projection = (
            f"{unit_label} AS shortname, {package_label} AS packaging, "
            f"{package_unit} AS packaging_uom, {coefficient} AS conversion_coeff, "
            f"{count} AS packaging_count, COALESCE(CAST({count} AS numeric), 1) * CAST({coefficient} AS numeric) AS reference_quantity, "
            f"{reference_uom} AS reference_uom"
        )
        query = (
            f"SELECT p.id, p.code, p.fullname, p.product_group_id, {projection}, "  # noqa: S608 — whitelisted identifiers
            "p.created_at, p.updated_at "
            f"FROM {_qualified(schema, 'products')} p{uom_join} "
            "WHERE p.deleted_at IS NULL ORDER BY p.fullname"
        )
        rows = (
            await session.exec(  # ty: ignore[no-matching-overload]
                text(query)
            )
        ).all()
        products = [
            MappingsNomenclatureRowRead(
                id=str(row.id),
                itemType="Продукт",
                code=row.code,
                name=row.fullname,
                parentId=str(row.product_group_id) if row.product_group_id is not None else None,
                isHazardous=hazard_by_group.get(str(row.product_group_id)),
                uom=row.shortname,
                packaging=row.packaging,
                packagingUom=row.packaging_uom,
                conversionCoeff=float(row.conversion_coeff) if row.conversion_coeff is not None else None,
                packagingCount=float(row.packaging_count) if row.packaging_count is not None else None,
                referenceQuantity=float(row.reference_quantity) if row.reference_quantity is not None else None,
                referenceUom=row.reference_uom,
                createdAt=row.created_at,
                updatedAt=row.updated_at,
            )
            for row in rows
        ]

    return _payload(_order_nomenclature(groups, products), external=True)


async def product_group_labels(session: AsyncSession, ids: list[UUID] | None = None) -> dict[UUID, tuple[str, bool]]:
    """`{id: («Наименование (код)», soft_deleted)}` for the main mapping grid."""
    scope = " WHERE id = ANY(CAST(:ids AS uuid[]))" if ids is not None else ""
    rows = (
        await session.exec(  # ty: ignore[no-matching-overload]
            text(
                f"SELECT id, code, name, deleted_at FROM {_qualified(MAPPINGS_SOURCE_SCHEMA, 'product_groups')}{scope}"  # noqa: S608 — whitelisted identifier
            ),
            params={"ids": ids} if ids is not None else None,
        )
    ).all()
    return {UUID(str(row.id)): (f"{row.name} ({row.code})", row.deleted_at is not None) for row in rows}


def _count_uom_children(rows: list[MappingsUomRowRead]) -> None:
    """Count direct children by parentId in place, keeping the reader's order."""
    counts: dict[str, int] = {}
    for row in rows:
        if row.parentId is not None:
            counts[row.parentId] = counts.get(row.parentId, 0) + 1
    for row in rows:
        row.childCount = counts.get(row.id, 0)


async def read_uom(session: AsyncSession) -> MappingsDictionaryRead[MappingsUomRowRead]:
    """Read the immutable unit-of-measure dictionary (demo rows when absent)."""
    if not await relation_exists(session, "uom"):
        fallback_rows = [
            MappingsUomRowRead(
                id=f"fallback-uom:{index}",
                code=f"{index:03d}",
                shortname=name,
                fullname=name,
                parentId=None,
                itemType="Эталонная",
                convCoeff=None,
            )
            for index, name in enumerate(FALLBACK_UOM, start=1)
        ]
        _count_uom_children(fallback_rows)
        return _payload(fallback_rows, external=False)
    rows = (
        await session.exec(  # ty: ignore[no-matching-overload]
            text(
                f"SELECT id, code, shortname, fullname, parent_id, conv_coeff, created_at, updated_at "  # noqa: S608 — whitelisted identifier
                f"FROM {_qualified(MAPPINGS_SOURCE_SCHEMA, 'uom')} "
                "WHERE deleted_at IS NULL ORDER BY shortname"
            )
        )
    ).all()
    result_rows = [
        MappingsUomRowRead(
            id=str(row.id),
            code=row.code,
            shortname=row.shortname,
            fullname=row.fullname,
            parentId=str(row.parent_id) if row.parent_id is not None else None,
            itemType="Эталонная" if row.parent_id is None else "Производная",
            convCoeff=float(row.conv_coeff) if row.conv_coeff is not None else None,
            createdAt=row.created_at,
            updatedAt=row.updated_at,
        )
        for row in rows
    ]
    _count_uom_children(result_rows)
    return _payload(result_rows, external=True)


async def read_orgs(session: AsyncSession) -> MappingsDictionaryRead[MappingsOrgRowRead]:
    """Read the immutable organization dictionary (demo rows when absent)."""
    if not await relation_exists(session, "orgs"):
        return _payload(
            [
                MappingsOrgRowRead(id=f"fallback-org:{index}", prefixRu=prefix)
                for index, prefix in enumerate(FALLBACK_ORGS, start=1)
            ],
            external=False,
        )
    rows = await read_organizations(session, MAPPINGS_SOURCE_SCHEMA)
    return _payload(
        [
            MappingsOrgRowRead(
                id=str(row.id),
                branch=row.branch or "",
                shortname=row.shortname or "",
                fullname=row.fullname or "",
                inn=row.inn or "",
                prefixRu=row.prefix_ru or "",
                prefixEn=row.prefix_en or "",
                entryDate=row.entry_date,
                exitDate=row.exit_date,
                createdAt=row.created_at,
                updatedAt=row.updated_at,
            )
            for row in rows
        ],
        external=True,
    )


async def read_products(session: AsyncSession) -> MappingsDictionaryRead[MappingsProductRowRead]:
    """
    Read the group→unit pairs from `dict.products`.

    This is the dependency behind the unit picker: a group may use only the
    units listed here, exactly like logistic's transport→vehicle matrix.
    """
    if not await relation_exists(session, "products"):
        return _payload(
            [
                MappingsProductRowRead(
                    id=f"fallback-product:{index}",
                    code=f"{index:03d}",
                    fullname=f"Продукт {index}",
                    productGroupId=group,
                    uomId=uom,
                )
                for index, (group, uom) in enumerate(FALLBACK_PRODUCTS, start=1)
            ],
            external=False,
        )
    rows = (
        await session.exec(  # ty: ignore[no-matching-overload]
            text(
                f"SELECT id, code, fullname, product_group_id, uom_id, created_at, updated_at "  # noqa: S608 — whitelisted identifier
                f"FROM {_qualified(MAPPINGS_SOURCE_SCHEMA, 'products')} "
                "WHERE deleted_at IS NULL"
            )
        )
    ).all()
    return _payload(
        [
            MappingsProductRowRead(
                id=str(row.id),
                code=row.code,
                fullname=row.fullname,
                productGroupId=str(row.product_group_id) if row.product_group_id is not None else None,
                uomId=str(row.uom_id) if row.uom_id is not None else None,
                createdAt=row.created_at,
                updatedAt=row.updated_at,
            )
            for row in rows
        ],
        external=True,
    )


async def active_ids(session: AsyncSession, table: str) -> set[str]:
    """Ids selectable in the grid: existing, not soft-deleted."""
    if not await relation_exists(session, table):
        return set()
    rows = (
        await session.exec(  # ty: ignore[no-matching-overload]
            text(
                f"SELECT id FROM {_qualified(MAPPINGS_SOURCE_SCHEMA, table)} "  # noqa: S608 — whitelisted identifier
                "WHERE deleted_at IS NULL"
            )
        )
    ).all()
    return {str(row.id) for row in rows}


async def _schema_relation_exists(session: AsyncSession, schema: str, table: str) -> bool:
    return bool(
        await session.scalar(text("SELECT to_regclass(:relation) IS NOT NULL"), {"relation": _qualified(schema, table)})
    )


async def read_allowed_units(
    session: AsyncSession, product_id: UUID | None = None
) -> MappingsDictionaryRead[MappingsAllowedUnitRead]:
    if not await relation_exists(session, "products") or not await relation_exists(session, "uom"):
        return _payload([], external=False)
    products = _qualified(MAPPINGS_SOURCE_SCHEMA, "products")
    units = _qualified(MAPPINGS_SOURCE_SCHEMA, "uom")
    scope = " AND p.id = :product_id" if product_id is not None else ""
    active = f"p.deleted_at IS NULL AND p.id IS NOT NULL AND u.conv_coeff IS NOT NULL{scope}"
    query = (
        f"SELECT p.id, u.id AS uom_id FROM {products} p "  # noqa: S608
        f"JOIN {units} u ON u.id = p.uom_id AND u.deleted_at IS NULL WHERE {active}"
    )
    if await relation_exists(session, "packaging"):
        packaging = _qualified(MAPPINGS_SOURCE_SCHEMA, "packaging")
        query += (
            f" UNION SELECT p.id, u.id FROM {products} p "  # noqa: S608 — quoted identifiers
            f"JOIN {packaging} pk ON pk.id = p.packaging_id AND pk.deleted_at IS NULL "
            f"JOIN {units} u ON u.id = pk.uom_id AND u.deleted_at IS NULL WHERE {active}"
        )
    else:
        query = query.replace("SELECT", "SELECT DISTINCT", 1)
    result = await session.exec(  # ty: ignore[no-matching-overload]
        text(query), params={"product_id": product_id} if product_id is not None else None
    )
    return _payload(
        [MappingsAllowedUnitRead(productId=str(row.id), uomId=str(row.uom_id)) for row in result],
        external=True,
    )

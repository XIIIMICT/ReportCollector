"""Static reference data of the «Мэппинги» project (project key and section ids)."""

from src.config import get_settings

# The project row is inserted by migration 0046; the dev seed also lists it in
# `PROJECTS`. Production runs `just migrate` and gets the row without any seed.
MAPPINGS_PROJECT_KEY = "mappings"
MAPPINGS_PROJECT_NAME = "Мэппинги"

# The corporate `dict` schema is read-only here: no migration and no seeder
# creates these tables in production, and the API exposes no mutations for them.
# The setting exists so the tests can point at their own schema.
MAPPINGS_SOURCE_SCHEMA = get_settings().mappings_dict_schema

# Dictionary ids of the workspace tabs. The three dictionaries are owned by
# another system: read-only, no collaboration room, no undo journal.
MAPPINGS_SECTION_ROWS = "mappingsRows"
MAPPINGS_SECTION_PRODUCERS = "mappingsProducers"
MAPPINGS_SECTION_PRODUCT_GROUPS = "mappingsProductGroups"
MAPPINGS_SECTION_UOM = "mappingsUom"
MAPPINGS_SECTION_ORGS = "mappingsOrgs"
MAPPINGS_SECTION_USERS = "mappingsUsers"

MAPPINGS_DICTIONARY_SECTIONS = (
    MAPPINGS_SECTION_PRODUCT_GROUPS,
    MAPPINGS_SECTION_UOM,
    MAPPINGS_SECTION_ORGS,
)

# The editable fields of one mapping row. The order is the grid order and is
# shared by the create payload, the cell PATCH allowlist and undo snapshots.
MAPPINGS_ROW_FIELDS = (
    "userValue",
    "productGroupId",
    "uomId",
    "orgId",
    "periodStart",
    "periodEnd",
)

# The editable fields of one product-producer mapping (grid order = create
# payload = cell PATCH allowlist = undo snapshot).
MAPPINGS_PRODUCER_ROW_FIELDS = (
    "productId",
    "resellerId",
    "actualProducerId",
    "periodStart",
    "periodEnd",
)

# Demo values used ONLY when an external table is absent. An existing but empty
# table is a real empty dictionary and must stay empty (the UI then shows no
# options instead of silently substituting demo data).
FALLBACK_PRODUCT_GROUPS: tuple[tuple[str, str], ...] = (
    ("001", "Аммиак"),
    ("002", "Аммиачная селитра"),
    ("003", "Карбамид"),
    ("004", "Фосфорные удобрения"),
    ("005", "Сода кальцинированная"),
)

FALLBACK_UOM: tuple[str, ...] = ("т", "шт", "м³", "л", "кг")

# `dict.products` links a product group to the units that are valid for it.
# Demo pairs use the same fixed ids as the fallback groups/units above.
FALLBACK_PRODUCTS: tuple[tuple[str, str], ...] = (
    ("fallback-product-group:1", "fallback-uom:1"),  # Аммиак → т
    ("fallback-product-group:1", "fallback-uom:2"),  # Аммиак → шт
    ("fallback-product-group:3", "fallback-uom:1"),  # Карбамид → т
    ("fallback-product-group:5", "fallback-uom:1"),  # Сода → т
)

# Demo products of the «Номенклатура» tree, used ONLY when the external tables
# are absent. Each entry is (group index, code, fullname, unit index) and reuses
# the fixed ids of the fallback groups/units above.
FALLBACK_NOMENCLATURE_PRODUCTS: tuple[tuple[int, str, str, int], ...] = (
    (1, "001-001", "Аммиак, т", 1),
    (1, "001-002", "Аммиак, шт", 2),
    (2, "002-001", "Аммиачная селитра, т", 1),
    (3, "003-001", "Карбамид, т", 1),
    (5, "005-001", "Сода кальцинированная, т", 1),
)

FALLBACK_ORGS: tuple[str, ...] = ("БСК", "МИНУДОБР", "ВОЗР")

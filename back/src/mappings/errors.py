"""Domain errors of the «Мэппинги» project (mapped to HTTP in the router)."""


class MappingsValidationError(Exception):
    """A row or cell value violates the domain rules."""


class MappingsNotFoundError(Exception):
    """The requested mapping row does not exist."""


class MappingsSourceUnavailableError(Exception):
    """The corporate `dict` tables the mapping table depends on are missing."""


class NoMappingsAccessError(Exception):
    """The user has no active administrator membership in «Мэппинги»."""

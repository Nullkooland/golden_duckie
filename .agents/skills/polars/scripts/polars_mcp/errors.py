"""Exception hierarchy for the standalone polars_mcp server.

Every expected failure derives from :class:`PolarsMcpError`, so the MCP layer
can map that one type to a tool error while genuine programming bugs keep
propagating.
"""


class PolarsMcpError(Exception):
    """Base class for every expected, user-facing failure."""


class ConfigError(PolarsMcpError):
    """Invalid or missing configuration (usually an environment variable)."""


class InvalidInputError(PolarsMcpError):
    """A tool argument is malformed or outside the supported domain."""


class NotFoundError(PolarsMcpError):
    """A requested API element or reference resource does not exist."""


__all__ = ["ConfigError", "InvalidInputError", "NotFoundError", "PolarsMcpError"]

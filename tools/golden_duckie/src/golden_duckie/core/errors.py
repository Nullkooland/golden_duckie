"""Exception hierarchy.

Every expected failure raised by this package derives from
:class:`GoldenDuckieError`. Callers (CLIs, MCP servers) can map that one type to
whatever their transport needs, while genuine programming errors keep
propagating instead of being disguised as user errors.
"""

from pathlib import Path


class GoldenDuckieError(Exception):
    """Base class for every expected, user-facing failure."""

    def __init__(self, message: str, *, source: str | None = None) -> None:
        super().__init__(message)
        self.source = source


class ConfigError(GoldenDuckieError):
    """Invalid or missing configuration (usually an environment variable)."""


class InvalidInputError(GoldenDuckieError, ValueError):
    """A caller supplied an argument outside the documented range."""


class DatasetNotFoundError(GoldenDuckieError, FileNotFoundError):
    """No locally stored dataset for the requested instrument."""


class UpstreamError(GoldenDuckieError):
    """A remote endpoint failed in a way the caller cannot fix."""

    def __init__(
        self,
        message: str,
        *,
        source: str | None = None,
        status_code: int | None = None,
    ) -> None:
        super().__init__(message, source=source)
        self.status_code = status_code


class SourceUnavailableError(UpstreamError):
    """A remote host dropped the connection or kept failing."""


class HostCoolingDownError(SourceUnavailableError):
    """The host was skipped because it failed recently."""

    def __init__(
        self,
        message: str,
        *,
        source: str | None = None,
        retry_after: float | None = None,
    ) -> None:
        super().__init__(message, source=source)
        self.retry_after = retry_after


class SourcePayloadError(GoldenDuckieError):
    """The upstream answered, but the payload was not usable."""


class StorageError(GoldenDuckieError):
    """A local dataset could not be written or updated."""

    def __init__(
        self,
        message: str,
        *,
        source: str | None = None,
        path: Path | None = None,
    ) -> None:
        super().__init__(message, source=source)
        self.path = path


class PdfParseError(GoldenDuckieError):
    """A local PDF could not be parsed for text extraction."""

    def __init__(
        self,
        message: str,
        *,
        source: str | None = None,
        path: Path | None = None,
    ) -> None:
        super().__init__(message, source=source)
        self.path = path


__all__ = [
    "ConfigError",
    "DatasetNotFoundError",
    "GoldenDuckieError",
    "HostCoolingDownError",
    "InvalidInputError",
    "PdfParseError",
    "SourcePayloadError",
    "SourceUnavailableError",
    "StorageError",
    "UpstreamError",
]

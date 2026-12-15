"""Ordered async fallback runner shared by data aggregators."""

import logging
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass

from golden_duckie.core.errors import (
    GoldenDuckieError,
    SourcePayloadError,
    SourceUnavailableError,
)
from golden_duckie.core.http import fail_fast, record_fallback_event

log = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class FallbackSource[T]:
    """One named source attempt in an ordered fallback chain."""

    name: str
    fetch: Callable[[], Awaitable[T | None]]
    supports: Callable[[], bool] = lambda: True
    primary: bool = False


async def run_fallback[T](
    sources: Sequence[FallbackSource[T]],
    *,
    context: str,
    build_error: Callable[[str], str],
) -> T:
    """Try sources in order, aggregate failures and preserve the primary cause."""
    failures: list[str] = []
    errors: list[GoldenDuckieError] = []
    primary_error: GoldenDuckieError | None = None
    eligible = [source for source in sources if source.supports()]
    for index, source in enumerate(eligible):
        has_fallback = index < len(eligible) - 1
        try:
            if has_fallback:
                with fail_fast():
                    value = await source.fetch()
            else:
                value = await source.fetch()
        except GoldenDuckieError as exc:
            log.warning(
                "%s unavailable for %s: %s: %s",
                source.name,
                context,
                type(exc).__name__,
                exc,
            )
            if has_fallback:
                record_fallback_event(
                    context,
                    source.name,
                    str(exc),
                    error_type=type(exc).__name__,
                )
            failures.append(f"{source.name}: {exc}")
            errors.append(exc)
            if source.primary and primary_error is None:
                primary_error = exc
            continue
        if value is not None:
            return value
        failures.append(f"{source.name}: not supported")
    detail = "; ".join(failures) or "no source is available"
    message = build_error(detail)
    log.warning(
        "%s failed after %d source(s) (%d failure(s)): %s",
        context,
        len(eligible),
        len(errors),
        detail,
    )
    if errors and all(isinstance(error, SourcePayloadError) for error in errors):
        raise SourcePayloadError(message) from (primary_error or errors[-1])
    cause = primary_error or (errors[-1] if errors else None)
    if cause is not None:
        raise SourceUnavailableError(message) from cause
    raise SourceUnavailableError(message)

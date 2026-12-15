"""Helpers for structured asyncio concurrency.

Error-group flattening lives here rather than in core.errors so the error
module stays a pure exception hierarchy.
"""

import logging
from typing import NoReturn

log = logging.getLogger(__name__)


def _leaf_errors(error: BaseException) -> list[BaseException]:
    if isinstance(error, BaseExceptionGroup):
        leaves: list[BaseException] = []
        for child in error.exceptions:
            leaves.extend(_leaf_errors(child))
        return leaves
    return [error]


def _first_leaf_error(error: BaseException) -> BaseException:
    if isinstance(error, BaseExceptionGroup):
        return _first_leaf_error(error.exceptions[0])
    return error


def raise_first_exception(error_group: BaseExceptionGroup[BaseException]) -> NoReturn:
    """Unwrap a TaskGroup error group and raise its first leaf exception."""
    leaves = _leaf_errors(error_group)
    if len(leaves) > 1:
        summary = "; ".join(f"{type(error).__name__}: {error}" for error in leaves[:5])
        log.error("task group failed with %d errors: %s", len(leaves), summary)
    raise _first_leaf_error(error_group) from error_group


__all__ = ["raise_first_exception"]

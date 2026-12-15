"""Conceptual Polars guides shipped as skill reference Markdown files."""

from enum import StrEnum
from pathlib import Path
from typing import Final

from .errors import InvalidInputError, PolarsMcpError
from .models import DEFAULT_MAX_OUTPUT_CHARS, GuideResponse
from .render import clamp_text

_SKILL_DIR: Final = Path(__file__).resolve().parents[2]
_REFERENCES_DIR: Final = _SKILL_DIR / "references"


class _GuideName(StrEnum):
    """Names accepted by ``polars_get_guide``."""

    CONTEXTS = "contexts"
    EXPRESSIONS = "expressions"
    INSIGHT_RECIPES = "insight-recipes"
    LAZY_API = "lazy-api"
    MEMORY = "memory"
    NANOOK = "nanook"
    PANDAS_TO_POLARS = "pandas-to-polars"
    SQL = "sql"


_GUIDE_FILES: Final[dict[_GuideName, str]] = {
    _GuideName.CONTEXTS: "contexts.md",
    _GuideName.EXPRESSIONS: "expressions.md",
    _GuideName.INSIGHT_RECIPES: "insight-recipes.md",
    _GuideName.LAZY_API: "lazy-api.md",
    _GuideName.MEMORY: "memory.md",
    _GuideName.NANOOK: "nanook.md",
    _GuideName.PANDAS_TO_POLARS: "pandas-to-polars.md",
    _GuideName.SQL: "sql.md",
}


def _parse_guide_name(raw: str) -> _GuideName:
    """Parse a guide name at the boundary and raise a helpful error on misses."""
    candidate = raw.strip().lower()
    if not candidate:
        raise InvalidInputError("guide must not be blank")
    try:
        return _GuideName(candidate)
    except ValueError as exc:
        available = ", ".join(name.value for name in _GuideName)
        raise InvalidInputError(f"Unknown guide: {raw!r}\n\nAvailable guides: {available}") from exc


def load_guide(guide: str, max_num_chars: int = DEFAULT_MAX_OUTPUT_CHARS) -> GuideResponse:
    """Load one reference guide, clamping it to the context budget."""
    name = _parse_guide_name(guide)
    filename = _GUIDE_FILES[name]
    path = _REFERENCES_DIR / filename
    try:
        content = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise PolarsMcpError(f"failed to load guide {name.value!r}: {exc}") from exc
    rendered, truncated = clamp_text(content, max_num_chars)
    return GuideResponse(
        guide=name.value,
        filename=filename,
        chars=len(content),
        truncated=truncated,
        markdown=rendered,
    )


__all__ = [
    "load_guide",
]

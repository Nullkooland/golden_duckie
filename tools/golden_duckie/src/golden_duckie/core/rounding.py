"""Float rounding and tolerance helpers shared by portfolio math."""

import math
from typing import Final

ZERO_EPS: Final = 1e-12
BOUNDARY_EPS: Final = 1e-9


def is_near_zero(value: float, tolerance: float = ZERO_EPS) -> bool:
    return math.isclose(value, 0.0, rel_tol=0.0, abs_tol=tolerance)


def round_to(value: float, digits: int) -> float:
    """Round to ``digits`` decimal places."""
    result = round(value, digits)
    return 0.0 if result == 0.0 else result


def round_money(value: float) -> float:
    return round_to(value, 2)


def round_unit(value: float) -> float:
    return round_to(value, 4)


def round_percent(value: float) -> float:
    """Round a decimal ratio to percent-point precision (two decimal places of ``%``)."""
    return round_to(value, 4)


__all__ = [
    "BOUNDARY_EPS",
    "ZERO_EPS",
    "is_near_zero",
    "round_money",
    "round_percent",
    "round_to",
    "round_unit",
]

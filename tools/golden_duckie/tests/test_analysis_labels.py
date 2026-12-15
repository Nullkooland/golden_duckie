"""Report labels must describe the data, including non-A-share secids."""

from golden_duckie.core.format import format_adjust_label
from golden_duckie.core.types import Adjust, MarketType, SecID


def test_hk_forward_is_not_relabelled_as_unadjusted() -> None:
    assert format_adjust_label(SecID(MarketType.HK_STOCK, "00941"), Adjust.FORWARD) == "前复权"


def test_a_share_none_is_unadjusted() -> None:
    assert format_adjust_label(SecID(MarketType.SH, "601899"), Adjust.NONE) == "不复权"


def test_futures_and_spot_have_no_adjustment() -> None:
    assert (
        format_adjust_label(SecID(MarketType.SHFE, "aum"), Adjust.FORWARD)
        == "不复权（期货/现货无复权）"
    )
    assert (
        format_adjust_label(SecID(MarketType.SGE, "SHAU"), Adjust.FORWARD)
        == "不复权（期货/现货无复权）"
    )
    assert (
        format_adjust_label(SecID(MarketType.GLOBAL_SPOT, "XAU"), Adjust.FORWARD)
        == "不复权（期货/现货无复权）"
    )


def test_cross_market_indices_have_no_adjustment() -> None:
    assert (
        format_adjust_label(SecID(MarketType.GLOBAL_INDEX, "HSI"), Adjust.FORWARD)
        == "不复权（指数无复权）"
    )
    assert (
        format_adjust_label(SecID(MarketType.CSI, "930955"), Adjust.FORWARD)
        == "不复权（指数无复权）"
    )

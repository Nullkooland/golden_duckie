"""Markdown presenter for cyclical normalized-earnings analysis."""

from golden_duckie.astock_analysis.models import (
    NormalizedEarnings,
    NormalizedEarningsScenario,
    NormalizedEarningsStatus,
    NormalizedEarningsYear,
)
from golden_duckie.core.format import (
    format_code,
    format_grouped_number,
    format_money,
    format_multiple,
    format_percent,
    format_shares,
)
from golden_duckie.core.markdown import MarkdownBuilder

_STATUS_LABEL: dict[NormalizedEarningsStatus, str] = {
    NormalizedEarningsStatus.OK: "正常化口径可用",
    NormalizedEarningsStatus.WARN: "存在周期或分红陷阱警示",
    NormalizedEarningsStatus.INSUFFICIENT: "年报不足，正常化不成立",
}

_FOOTNOTES = [
    "正常化盈利 = 最近 N 个年报归母净利润算术平均；历史均值只是研究起点，"
    "产能、成本结构和行业环境变化需另行调整，不是未来盈利预测。",
    "周期股应同时看 TTM PE、最新年报 PE 与正常化 PE：TTM PE 低可能只是利润处于周期高点。",
    "股息率同理：当前高股息率可能来自周期高点分红；正常化股息率按正常化 EPS × "
    "分红率 ÷ 现价计算，不要用当期高股息率规划多年现金流。",
]


def _pe_text(value: float | None) -> str:
    return format_multiple(value) if value is not None else "—"


def _eps_text(value: float | None) -> str:
    return format_grouped_number(value, 3) if value is not None else "—"


def _dps_text(value: float | None) -> str:
    return format_grouped_number(value, 3) if value is not None else "—"


def _summary_bullets(data: NormalizedEarnings, latest_label: str) -> list[str]:
    return [
        f"当前 TTM 归母净利润：{format_money(data.ttm_net_profit)}，"
        f"TTM PE：{_pe_text(data.ttm_pe)}；"
        f"{latest_label}归母净利润 "
        f"{format_money(data.latest_annual_net_profit)}，"
        f"对应 PE {_pe_text(data.latest_annual_pe)}",
        f"近 {len(data.years)} 个年报正常化归母净利润："
        f"{format_money(data.normalized_net_profit)}"
        f"（中位 {format_money(data.median_net_profit)}），"
        f"正常化 EPS {_eps_text(data.normalized_eps)}，"
        f"正常化 PE {_pe_text(data.normalized_pe)}；当前 TTM 利润 / 正常化盈利 = "
        f"{format_grouped_number(data.current_vs_normalized_profit, 2)} 倍"
        f"{' → 存在周期股低 PE 陷阱警示' if data.low_pe_trap else ''}",
        f"分红：近 12 个月每股现金分红 "
        f"{_dps_text(data.current_dividend_per_share)} {data.currency}，"
        f"当前股息率 {format_percent(data.current_dividend_yield)}；"
        f"窗口历史分红率（合计口径）{format_percent(data.historical_payout_ratio)}，"
        f"采用分红率 {format_percent(data.adopted_payout_ratio)}；"
        f"正常化每股分红 {_dps_text(data.normalized_dividend_per_share)} {data.currency}，"
        f"正常化股息率 {format_percent(data.normalized_dividend_yield)}"
        f"{' → 存在高股息率陷阱警示' if data.high_dividend_yield_trap else ''}",
        f"现金流：窗口累计自由现金流 {format_money(data.cumulative_fcf)}，"
        f"正常化自由现金流 {format_money(data.normalized_fcf)}，"
        f"FCF 收益率 {format_percent(data.normalized_fcf_yield)}；"
        f"窗口经营现金流 / 归母净利润 "
        f"{format_grouped_number(data.normalized_ocf_to_net_profit, 2)}",
    ]


def _pe_table_rows(data: NormalizedEarnings, latest_label: str) -> list[list[str]]:
    return [
        [
            latest_label,
            format_money(data.latest_annual_net_profit),
            _eps_text(data.latest_annual_eps),
            _pe_text(data.latest_annual_pe),
            "最新完整年度盈利",
        ],
        [
            "TTM（滚动）",
            format_money(data.ttm_net_profit),
            _eps_text(data.ttm_eps),
            _pe_text(data.ttm_pe),
            "最近四个季度累计",
        ],
        [
            f"正常化（近 {len(data.years)} 年均值）",
            format_money(data.normalized_net_profit),
            _eps_text(data.normalized_eps),
            _pe_text(data.normalized_pe),
            "全周期中枢估计，不是预测",
        ],
        [
            f"正常化（近 {len(data.years)} 年中位）",
            format_money(data.median_net_profit),
            _eps_text(data.median_eps),
            _pe_text(data.median_pe),
            "降低极端年份影响",
        ],
    ]


def _dividend_rows(data: NormalizedEarnings) -> list[list[str]]:
    return [
        [
            "近 12 个月实际",
            _dps_text(data.current_dividend_per_share),
            format_percent(data.current_dividend_yield),
            "按实际已实施分红与现价计算",
        ],
        [
            f"正常化（分红率 {format_percent(data.adopted_payout_ratio)}）",
            _dps_text(data.normalized_dividend_per_share),
            format_percent(data.normalized_dividend_yield),
            "按正常化 EPS × 采用分红率 ÷ 现价",
        ],
    ]


def _year_row(year: NormalizedEarningsYear) -> list[str]:
    return [
        str(year.fiscal_year),
        format_money(year.net_profit),
        format_money(year.revenue),
        _eps_text(year.eps),
        format_percent(year.roe),
        format_percent(year.gross_margin),
        _dps_text(year.dividend_per_share),
        format_percent(year.payout_ratio),
        format_money(year.operating_cashflow),
        format_money(year.capital_expenditure),
        format_money(year.free_cash_flow),
        format_grouped_number(year.cash_conversion, 2),
    ]


def _scenario_row(scenario: NormalizedEarningsScenario) -> list[str]:
    return [
        scenario.label,
        format_money(scenario.net_profit),
        _eps_text(scenario.eps),
        _pe_text(scenario.pe),
        _dps_text(scenario.dividend_per_share),
        format_percent(scenario.dividend_yield),
    ]


def render_normalized_earnings(result: NormalizedEarnings) -> str:
    title = (
        f"{result.name} {format_code(result.secid)}"
        if result.name is not None and result.name != ""
        else format_code(result.secid)
    )
    if result.status is NormalizedEarningsStatus.INSUFFICIENT:
        builder = MarkdownBuilder().heading(f"周期股正常化盈利分析：{title}")
        builder.paragraph(
            f"数据日期：{result.as_of} ｜ 股价：{format_grouped_number(result.price, 2)} "
            f"{result.currency} ｜ 总市值：{format_money(result.market_cap)}"
        )
        builder.paragraph(f"可用年报 {len(result.years)} 期，至少需要 3 期；正常化盈利不成立。")
        if result.warnings:
            builder.bullets(result.warnings)
        builder.bullets(_FOOTNOTES)
        return builder.render()
    data = result
    industry_text = data.industry.value if data.industry is not None else "—"
    latest_year = data.years[0].fiscal_year if data.years else None
    latest_label = f"最新年报（{latest_year}）" if latest_year is not None else "最新年报"

    builder = MarkdownBuilder().heading(f"周期股正常化盈利分析：{title}")
    builder.paragraph(
        f"数据日期：{data.as_of} ｜ 股价：{format_grouped_number(data.price, 2)} "
        f"{data.currency} ｜ 总市值：{format_money(data.market_cap)} ｜ "
        f"隐含股本：{format_shares(data.shares)} ｜ 类型：{industry_text} ｜ "
        f"窗口：近 {data.num_lookback_years} 个年报 ｜ 状态："
        f"{_STATUS_LABEL.get(result.status, str(result.status))}"
    )
    builder.bullets(_summary_bullets(data, latest_label))
    builder.table(
        ["口径", "年度归母净利润", "EPS", "PE", "说明"],
        _pe_table_rows(data, latest_label),
        aligns=[None, "right", "right", "right", None],
    )
    builder.table(
        ["股息口径", "每股分红", "股息率", "说明"],
        _dividend_rows(data),
        aligns=[None, "right", "right", None],
    )
    builder.paragraph("年度历史（由新到旧）")
    builder.table(
        [
            "年度",
            "归母净利润",
            "营收",
            "EPS",
            "ROE",
            "毛利率",
            "每股分红",
            "分红率",
            "经营现金流",
            "资本开支",
            "自由现金流",
            "OCF/净利",
        ],
        [_year_row(year) for year in data.years],
        aligns=[
            None,
            "right",
            "right",
            "right",
            "right",
            "right",
            "right",
            "right",
            "right",
            "right",
            "right",
            "right",
        ],
    )
    builder.paragraph(
        "利润情景敏感性（按采用分红率 "
        f"{format_percent(data.adopted_payout_ratio)} 测算；仅为压力测试，不是盈利预测）"
    )
    builder.table(
        ["情景", "年度归母净利润", "EPS", "PE", "每股分红", "股息率"],
        [_scenario_row(scenario) for scenario in data.scenarios],
        aligns=[None, "right", "right", "right", "right", "right"],
    )
    if data.warnings:
        builder.paragraph("警示与口径说明")
        builder.bullets(data.warnings)
    builder.bullets(_FOOTNOTES)
    return builder.render()

"""Markdown presenters."""

from golden_duckie.astock_analysis.models import (
    ForecastComparison,
    LocalFinancialBaseline,
    PriceAlignmentStatus,
    ResearchForecastAggregate,
)
from golden_duckie.core.format import (
    format_code,
    format_grouped_number,
    format_percent,
    format_signed_percent,
    format_text,
)
from golden_duckie.core.markdown import MarkdownBuilder

_MAX_LOOKBACK_MONTHS: int = 120
DEFAULT_LOOKBACK_MONTHS: int = 6
_THIN_SAMPLE_THRESHOLD: int = 3
_DIVERGENCE_THRESHOLD: float = 0.10


def _relative_diff(numerator: float | None, denominator: float | None) -> float | None:
    if numerator is None or denominator is None or denominator == 0:
        return None
    return round(numerator / denominator - 1, 4)


def _baseline_line(label: str, baseline: LocalFinancialBaseline | None) -> str:
    if baseline is None:
        return f"- {label}：无可用数据"
    period = baseline.period.label if baseline.period is not None else "—"
    return (
        f"- {label}：期间 {period}，报告日 {format_text(baseline.report_date)}，"
        f"公告日 {format_text(baseline.notice_date)}，"
        f"EPS {format_grouped_number(baseline.eps, 4)}，"
        f"营收同比 {format_signed_percent(baseline.revenue_yoy)}，"
        f"净利同比 {format_signed_percent(baseline.net_profit_yoy)}，"
        f"ROE {format_percent(baseline.roe)}"
    )


def render_research_forecast_aggregate(data: ResearchForecastAggregate) -> str:
    secid = data.secid
    name = data.name
    as_of = data.as_of
    num_lookback_months = data.num_lookback_months
    window_start = data.window_start
    num_reports_all = data.num_reports_all
    num_reports_in_window = data.num_reports_in_window
    num_institutions_unique = data.num_institutions_unique
    skipped_before = data.num_reports_skipped_before_window
    skipped_after = data.num_reports_skipped_after_as_of
    num_reports_skipped_missing_date = data.num_reports_skipped_missing_date
    years = data.years
    warnings = data.warnings
    heading_name = f"{name} " if name is not None and name != "" else ""
    builder = MarkdownBuilder().heading(
        f"研报预测聚合 — {heading_name}{format_code(secid)}", level=2
    )
    builder.bullets(
        [
            f"截点 as_of：{as_of.isoformat()}；回看窗口：{num_lookback_months} 个月"
            f"（{window_start.isoformat()} 至 {as_of.isoformat()}）",
            f"报告总数：{num_reports_all}；窗口内：{num_reports_in_window}；"
            f"去重机构数：{num_institutions_unique}",
            f"跳过：早于窗口 {skipped_before}，晚于截点 {skipped_after}，"
            f"日期缺失 {num_reports_skipped_missing_date}",
        ]
    )
    if years:
        builder.table(
            ["财年", "机构数", "EPS 均值", "EPS 中位数", "EPS 最小", "EPS 最大", "最新报告日"],
            [
                [
                    str(item.year),
                    str(item.num_institutions),
                    format_grouped_number(item.eps_mean, 4),
                    format_grouped_number(item.eps_median, 4),
                    format_grouped_number(item.eps_min, 4),
                    format_grouped_number(item.eps_max, 4),
                    format_text(item.latest_report_date),
                ]
                for item in years
            ],
            aligns=["right", "right", "right", "right", "right", "right", None],
        )
    else:
        builder.paragraph("窗口内没有可用于聚合的 EPS 预测。")
    if warnings:
        builder.paragraph("警告：")
        builder.bullets(warnings)
    return builder.render()


def _aligned_label(value: PriceAlignmentStatus) -> str:
    if value is PriceAlignmentStatus.ALIGNED:
        return "是"
    if value is PriceAlignmentStatus.MISALIGNED:
        return "否"
    return "—"


def render_forecast_comparison(data: ForecastComparison) -> str:
    secid = data.secid
    name = data.name
    effective_as_of = data.effective_as_of
    num_lookback_months = data.num_lookback_months
    window_start = data.window_start
    primary_as_of = data.primary_as_of
    aggregate = data.secondary
    comparison = data.comparison
    latest_summary = data.latest_summary
    latest_annual = data.latest_annual
    price = data.price
    price_as_of = data.price_as_of
    price_date_aligned = data.price_date_alignment
    warnings = data.warnings
    heading_name = f"{name} " if name is not None and name != "" else ""
    builder = MarkdownBuilder().heading(
        f"同口径一致预期交叉验证 — {heading_name}{format_code(secid)}", level=2
    )
    builder.heading("时间对齐", level=3)
    builder.bullets(
        [
            f"主一致预期截点：{format_text(primary_as_of)}；"
            f"回看窗口：{num_lookback_months} 个月"
            f"（{window_start.isoformat()} 至 {effective_as_of.isoformat()}）",
            f"次源研报：总计 {aggregate.num_reports_all} 篇；窗口内 "
            f"{aggregate.num_reports_in_window} 篇；去重机构 "
            f"{aggregate.num_institutions_unique} 家；跳过：早于窗口 "
            f"{aggregate.num_reports_skipped_before_window}，晚于截点 "
            f"{aggregate.num_reports_skipped_after_as_of}，"
            f"日期缺失 {aggregate.num_reports_skipped_missing_date}",
            f"次源报告日期范围（窗口内）：{format_text(aggregate.earliest_report_date)}"
            f" 至 {format_text(aggregate.latest_report_date)}",
            f"价格：{format_grouped_number(price, 2)}；as_of "
            f"{price_as_of.isoformat(sep=' ') if price_as_of else '—'}；"
            f"与一致预期截点对齐：{_aligned_label(price_date_aligned)}",
        ]
    )
    builder.heading("1. 主一致预期 vs 次源研报（同口径）", level=3)
    if comparison:
        table_rows: list[list[str]] = []
        for row in comparison:
            primary_n = (
                "—" if row.num_institutions_primary is None else str(row.num_institutions_primary)
            )
            em_n = (
                "—"
                if row.num_institutions_secondary is None
                else str(row.num_institutions_secondary)
            )
            primary_range = (
                f"{format_grouped_number(row.primary_eps_min, 4)}~"
                f"{format_grouped_number(row.primary_eps_max, 4)}"
            )
            em_range = (
                f"{format_grouped_number(row.secondary_eps_min, 4)}~"
                f"{format_grouped_number(row.secondary_eps_max, 4)}"
            )
            table_rows.append(
                [
                    str(row.year),
                    primary_n,
                    format_grouped_number(row.primary_eps_mean, 4),
                    primary_range,
                    em_n,
                    format_grouped_number(row.secondary_eps_mean, 4),
                    format_grouped_number(row.secondary_eps_median, 4),
                    em_range,
                    format_signed_percent(row.mean_diff),
                    format_signed_percent(row.median_diff),
                    format_grouped_number(row.primary_forward_pe, 2),
                    format_grouped_number(row.secondary_forward_pe, 2),
                ]
            )
        builder.table(
            [
                "财年",
                "主源机构数",
                "主源EPS均值",
                "主源区间",
                "次源机构数",
                "次源EPS均值",
                "次源EPS中位数",
                "次源区间",
                "均值差",
                "中位差",
                "主源前瞻PE",
                "次源前瞻PE",
            ],
            table_rows,
            aligns=[
                "right",
                "right",
                "right",
                None,
                "right",
                "right",
                "right",
                None,
                "right",
                "right",
                "right",
                "right",
            ],
        )
    else:
        builder.paragraph("没有可对比的财年。")

    builder.heading("2. 本地实际财务基线（按一致预期截点做时点过滤）", level=3)
    builder.bullets(
        [
            _baseline_line("最新报告", latest_summary),
            _baseline_line("最新年报", latest_annual),
        ]
    )
    builder.heading("3. 交叉验证结论", level=3)
    conclusion_lines: list[str] = []
    if comparison:
        for row in comparison:
            if row.mean_diff is None:
                status = "一侧缺失，无法比较"
            elif abs(row.mean_diff) <= 3e-2:
                status = "基本一致"
            elif abs(row.mean_diff) <= _DIVERGENCE_THRESHOLD:
                status = "存在差异"
            else:
                status = "显著分歧"
            conclusion_lines.append(
                f"{row.year}：次源均值相对主源 {format_signed_percent(row.mean_diff)}，"
                f"判定：{status}；样本机构数 "
                f"主源 {row.num_institutions_primary or '—'} vs 次源 "
                f"{row.num_institutions_secondary or '—'}。"
            )
    else:
        conclusion_lines.append("无可比较财年。")
    if latest_annual is not None and latest_annual.eps is not None and latest_annual.eps > 0:
        first = comparison[0] if comparison else None
        if first is not None:
            for label, eps in (
                ("主源", first.primary_eps_mean),
                ("次源", first.secondary_eps_mean),
            ):
                change = _relative_diff(eps, latest_annual.eps)
                if change is not None:
                    conclusion_lines.append(
                        f"{first.year} {label}均值 EPS 相对本地最新年报 EPS "
                        f"{format_grouped_number(latest_annual.eps, 4)} 变化 "
                        f"{format_signed_percent(change)}。"
                    )
    builder.bullets(conclusion_lines)
    growth = data.explicit_growth
    builder.heading("4. 显式增速 explicit_growth（估值默认假设）", level=3)
    if growth is None:
        builder.paragraph("未计算 explicit_growth。")
    else:
        method_labels = {
            "primary_consensus": "主一致预期",
            "secondary_consensus": "次源研报一致预期",
            "historical_eps": "5 年历史年度 EPS CAGR",
            "unavailable": "无可用数据",
        }
        years = (
            f"{growth.basis_years[0]}→{growth.basis_years[-1]}"
            if len(growth.basis_years) >= 2
            else "—"
        )
        builder.bullets(
            [
                f"采用值：{format_percent(growth.value)}"
                f"（规则：原始 CAGR {format_signed_percent(growth.raw_growth)} × "
                f"{growth.factor:g}，cap {format_percent(growth.cap)}）",
                f"计算口径：{method_labels.get(growth.method.value, growth.method.value)}；"
                f"基础年份：{years}；机构数：{format_text(growth.num_institutions)}"
                f"（阈值 ≥{growth.min_num_institutions} 家）",
                f"说明：{growth.note}",
            ]
        )
    builder.heading("5. 警告与口径限制", level=3)
    builder.bullets(warnings if warnings else ["无。"])
    builder.quote(
        "口径说明：主源为机构一致预期；次源为研报逐篇预测按同一时间窗口、"
        "同一机构取最新后聚合；本地财务为公告日不晚于截点的时点数据。"
        "该报告只做数据交叉验证，不构成买卖建议。"
    )
    return builder.render()

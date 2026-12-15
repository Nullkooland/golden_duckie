"""Markdown presenters for beta estimation results."""

from golden_duckie.astock_analysis.models import BetaEstimate, BetaHistory
from golden_duckie.core.format import format_code, format_percent, format_ratio
from golden_duckie.core.markdown import MarkdownBuilder
from golden_duckie.core.parse import parse_rounded_float


def render_insufficient_beta(data: BetaEstimate) -> str:
    builder = MarkdownBuilder().heading(f"{data.name or format_code(data.secid)} · Beta")
    builder.bullets(
        [
            f"数据不足：价格行数 {data.num_observations}，窗口 {data.window} "
            f"需要至少 {data.window + 1} 根。"
        ]
    )
    return builder.render() + chr(10)


def render_beta(data: BetaEstimate) -> str:
    if (
        not data.ok
        and data.raw_beta is None
        and data.adjusted_beta is None
        and data.robust_beta is None
        and data.standard_error is None
        and data.r_squared is None
        and data.shrinkage_weight is None
    ):
        return render_insufficient_beta(data)
    return render_beta_estimate(data)


def render_beta_estimate(data: BetaEstimate) -> str:
    builder = MarkdownBuilder().heading(f"{data.name or format_code(data.secid)} · Beta")
    builder.bullets(
        [
            f"secid：{format_code(data.secid)}；基准：{format_code(data.benchmark_secid)}；"
            f"频率：{format_code(data.frequency)}；窗口：{data.window}",
            f"观测区间：{data.start_date} → {data.end_date}；有效收益观测：{data.num_observations}",
            f"收缩方法：{format_code(data.shrinkage_method)}；先验：{data.shrinkage_prior}；"
            f"权重：{data.shrinkage_weight}；加权方式：{format_code(data.weighting)}"
            + (f"（half_life={data.ewma_half_life}）" if data.ewma_half_life is not None else ""),
        ]
    )
    builder.table(
        ["指标", "数值"],
        [
            ["Raw Beta（OLS / TA-Lib）", str(parse_rounded_float(data.raw_beta, 4))],
            ["Adjusted Beta", str(parse_rounded_float(data.adjusted_beta, 4))],
            ["Robust Beta（Huber 检验）", str(parse_rounded_float(data.robust_beta, 4))],
            ["Newey-West HAC SE", str(parse_rounded_float(data.standard_error, 4))],
            ["t 统计量", str(parse_rounded_float(data.t_stat, 3))],
            ["R²", str(parse_rounded_float(data.r_squared, 4))],
            ["零收益占比", format_percent(data.zero_return_ratio)],
            ["涨跌停/极端收益占比", format_percent(data.limit_hit_ratio)],
            ["缺失交易日占比", format_percent(data.missing_ratio)],
        ],
        aligns=[None, "right"],
    )
    if data.warnings:
        builder.quote("警告：" + "；".join(data.warnings))
    return builder.render() + chr(10)


def render_beta_history(data: BetaHistory) -> str:
    builder = MarkdownBuilder().heading(f"{data.name or format_code(data.secid)} · Beta 滚动历史")
    builder.bullets(
        [
            f"secid：{format_code(data.secid)}；基准：{format_code(data.benchmark_secid)}；"
            f"序列数：{len(data.series)}"
        ]
    )
    table_rows: list[list[str]] = []
    for item in data.series:
        beta_range = (
            f"{format_ratio(item.beta_min, 4)}–{format_ratio(item.beta_max, 4)}"
            if item.beta_min is not None and item.beta_max is not None
            else "—"
        )
        r2_range = (
            f"{format_ratio(item.r2_min, 4)}–{format_ratio(item.r2_max, 4)}"
            if item.r2_min is not None and item.r2_max is not None
            else "—"
        )
        table_rows.append(
            [
                format_code(item.frequency.value),
                str(item.window),
                f"{item.num_points_total}（{item.num_points_returned}）",
                format_ratio(item.latest_beta, 4),
                beta_range,
                format_ratio(item.beta_mean, 4),
                format_ratio(item.beta_std, 4),
                str(item.num_sign_flips),
                r2_range,
                format_ratio(item.latest_se, 4),
                format_ratio(item.latest_t_stat, 3),
                str(item.num_observations_latest),
            ]
        )
    builder.table(
        [
            "频率",
            "窗口",
            "有效点（返回）",
            "最新 Beta",
            "Beta 区间",
            "均值",
            "标准差",
            "符号翻转",
            "R² 区间",
            "最新 HAC SE",
            "最新 t",
            "观测",
        ],
        table_rows,
        aligns=[
            None,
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
        ],
    )
    if data.cross_frequency_note != "":
        builder.bullets([f"日频/周频差异：{data.cross_frequency_note}"])
    builder.quote(
        "注：滚动 Beta 使用与 estimate_beta 相同的对齐价格口径；"
        "稳定性指标只作风险监控与模型稳定性检查，不构成交易触发或仓位调整依据。"
    )
    if data.warnings:
        builder.quote("警告：" + "；".join(data.warnings))
    return builder.render() + chr(10)


__all__ = [
    "render_beta",
    "render_beta_estimate",
    "render_beta_history",
    "render_insufficient_beta",
]

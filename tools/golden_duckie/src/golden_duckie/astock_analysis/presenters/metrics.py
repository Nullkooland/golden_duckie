"""Markdown presenters."""

from golden_duckie.astock_analysis.models import (
    LevelDistance,
    PerformanceComparison,
    WindowStats,
)
from golden_duckie.core.format import (
    format_code,
    format_grouped_number,
    format_number,
    format_percent,
    format_signed_percent,
    format_text,
)
from golden_duckie.core.markdown import MarkdownBuilder


def render_window_stats(data: WindowStats) -> str:
    window = data.window
    builder = MarkdownBuilder().heading(
        f"{format_code(data.secid)} {data.name} · {format_code(data.period)} 区间统计"
    )
    builder.bullets(
        [
            f"区间：{format_text(window.start_timestamp)} → "
            f"{format_text(window.end_timestamp)}，共 {window.num_bars} 根",
            f"起止收盘：{format_number(window.start_close)} → {format_number(window.end_close)}",
            f"区间涨跌：{format_signed_percent(data.return_ratio)}",
        ]
    )
    rows = [
        [
            "区间最高",
            f"{format_number(data.high)}（{format_text(data.high_timestamp)}）",
        ],
        ["区间最低", f"{format_number(data.low)}（{format_text(data.low_timestamp)}）"],
        ["高低振幅", format_percent(data.range)],
        ["现价距区间高", format_signed_percent(data.from_high)],
        ["现价距区间低", format_signed_percent(data.from_low)],
        ["区间最大回撤", format_signed_percent(data.max_drawdown)],
        ["区间最大反弹", format_signed_percent(data.max_runup)],
        ["单根波动率(σ)", format_percent(data.bar_std)],
        ["上涨/下跌/平盘", f"{data.num_up_bars} / {data.num_down_bars} / {data.num_flat_bars}"],
        ["平均成交量", f"{format_grouped_number(data.avg_volume, 0)} 手"],
        ["平均成交额", f"{format_grouped_number(data.avg_amount, 0)} 元"],
        ["区间总成交额", f"{format_grouped_number(data.total_amount, 0)} 元"],
    ]
    if data.avg_turnover is not None:
        rows.append(["平均换手率", format_percent(data.avg_turnover)])
    builder.table(["指标", "数值"], rows)
    builder.quote("由 polars 基于本地 Parquet 计算。")
    return builder.render()


def render_level_distance(data: LevelDistance) -> str:
    price_text = format_number(data.price)
    as_of_text = format_text(data.as_of)
    builder = MarkdownBuilder().heading(f"{format_code(data.secid)} {data.name} · 价位距离")
    builder.bullets(
        [
            f"基准价：{price_text}（{format_code(data.price_reference)}，{as_of_text}）",
            f"ATR14：{format_number(data.atr14)}",
        ]
    )
    builder.table(
        ["价位", "方向", "距离%", "距基准(ATR)"],
        [
            [
                format_number(row.level),
                row.direction.value,
                format_signed_percent(row.distance),
                format_number(row.atr_multiple, 1),
            ]
            for row in data.levels
        ],
    )
    nearest: list[str] = []
    if data.nearest_above is not None:
        row = data.nearest_above
        nearest.append(
            f"最近上方：{format_number(row.level)}（{format_signed_percent(row.distance)}）"
        )
    if data.nearest_below is not None:
        row = data.nearest_below
        nearest.append(
            f"最近下方：{format_number(row.level)}（{format_signed_percent(row.distance)}）"
        )
    if nearest:
        builder.bullets(nearest)
    builder.quote("距离% = (价位 / 基准价 - 1) × 100。")
    return builder.render()


def render_performance_comparison(data: PerformanceComparison) -> str:
    first = data.comparisons[0]
    builder = MarkdownBuilder().heading(f"相对强弱对比 · {format_code(data.period)}")
    builder.bullets(
        [
            f"区间：{format_text(first.start_timestamp)} → "
            f"{format_text(first.end_timestamp)}（基准 {format_code(data.benchmark)}）"
        ]
    )
    builder.table(
        ["secid", "名称", "根数", "起", "止", "区间涨跌%", "超额%"],
        [
            [
                format_code(row.secid),
                row.name,
                str(row.num_bars),
                format_text(row.start_timestamp),
                format_text(row.end_timestamp),
                format_signed_percent(row.return_ratio),
                format_signed_percent(row.excess),
            ]
            for row in data.comparisons
        ],
    )
    builder.bullets(
        [
            f"最强：{format_code(data.best)}；最弱：{format_code(data.worst)}；"
            f"强弱差 {format_signed_percent(data.spread)}"
        ]
    )
    builder.quote("超额% 为相对基准（第一只）的差值。若各标的根数/起止日不同，说明区间未完全对齐。")
    return builder.render()

"""Markdown presenters."""

from golden_duckie.astock_analysis.models import (
    IndicatorAnalysis,
    SignalBias,
)
from golden_duckie.core.format import (
    format_adjust_label,
    format_code,
    format_number,
    format_percent,
    format_signed_percent,
    format_text,
)
from golden_duckie.core.markdown import MarkdownBuilder

_CROSS_WINDOW = 3
COLUMNS = [
    "ma5",
    "ma10",
    "ma20",
    "ma60",
    "ema12",
    "ema26",
    "macd",
    "macdsignal",
    "macdhist",
    "rsi14",
    "rsi6",
    "atr14",
    "atr_ratio",
    "adx14",
    "plus_di",
    "minus_di",
    "upperband",
    "middleband",
    "lowerband",
    "bb_percent_b",
    "bb_width",
    "bb_width_rank",
    "bb_width_avg",
    "slowk",
    "slowd",
    "mfi14",
    "willr14",
    "roc10",
    "obv",
    "supertrend",
    "trend",
    "vol_ma20",
    "vol_ratio",
    "high_20",
    "low_20",
    "high_60",
    "low_60",
    "high_250",
    "low_250",
    "ret_1d",
    "ret_5d",
    "ret_20d",
    "ret_60d",
    "range_position_250",
    "drawdown_60",
]


def render_indicator_analysis(result: IndicatorAnalysis) -> str:
    secid = result.secid
    period = result.period
    adjust = result.adjust
    num_long_window_bars = result.num_long_window_bars
    snapshot = result.snapshot
    signals = result.signals
    first_timestamp = format_text(result.first_timestamp)
    last_timestamp = format_text(result.last_timestamp)
    adjust_label = format_adjust_label(secid, adjust)
    title = f"{format_code(secid)} {result.name}" if result.name else format_code(secid)

    builder = MarkdownBuilder().heading(f"{title} · {format_code(period)} 技术面")
    builder.bullets(
        [
            f"数据：{first_timestamp} → {last_timestamp}，"
            f"共 {result.num_bars} 根（{adjust_label}）",
            f"最新收盘：{format_number(snapshot.close)}（{format_signed_percent(snapshot.ret_1d)}）",
        ]
    )
    builder.heading("关键指标", level=2)
    width_text = (
        f"{format_percent(snapshot.bb_width)}"
        f"（{format_percent(snapshot.bb_width_rank, 0)} 分位"
        f" / 均 {format_percent(snapshot.bb_width_avg)}）"
    )
    builder.table(
        ["指标", "数值", "指标", "数值"],
        [
            ["MA5", format_number(snapshot.ma5), "MA20", format_number(snapshot.ma20)],
            ["MA10", format_number(snapshot.ma10), "MA60", format_number(snapshot.ma60)],
            [
                "MACD",
                format_number(snapshot.macd, 3),
                "Signal",
                format_number(snapshot.macdsignal, 3),
            ],
            [
                "MACD 柱",
                format_number(snapshot.macdhist, 3),
                "RSI14",
                format_number(snapshot.rsi14, 1),
            ],
            ["ATR14", format_number(snapshot.atr14), "ATR%", format_percent(snapshot.atr_ratio)],
            [
                "ADX14",
                format_number(snapshot.adx14, 1),
                "+DI / -DI",
                f"{format_number(snapshot.plus_di, 1)} / {format_number(snapshot.minus_di, 1)}",
            ],
            [
                "布林上轨",
                format_number(snapshot.upperband),
                "布林下轨",
                format_number(snapshot.lowerband),
            ],
            ["%B", format_percent(snapshot.bb_percent_b, 1), "带宽", width_text],
            ["KDJ K", format_number(snapshot.slowk, 1), "KDJ D", format_number(snapshot.slowd, 1)],
            [
                "MFI14",
                format_number(snapshot.mfi14, 1),
                "WILLR14",
                format_number(snapshot.willr14, 1),
            ],
            [
                "量比(20)",
                format_number(snapshot.vol_ratio),
                "60 日回撤",
                format_signed_percent(snapshot.drawdown_60),
            ],
        ],
    )
    builder.heading("区间表现", level=2)
    builder.table(
        ["区间", "收益"],
        [
            ["1 日", format_signed_percent(snapshot.ret_1d)],
            ["5 日", format_signed_percent(snapshot.ret_5d)],
            ["20 日", format_signed_percent(snapshot.ret_20d)],
            ["60 日", format_signed_percent(snapshot.ret_60d)],
            ["20 日高/低", f"{format_number(snapshot.high_20)} / {format_number(snapshot.low_20)}"],
            ["60 日高/低", f"{format_number(snapshot.high_60)} / {format_number(snapshot.low_60)}"],
            [
                f"{num_long_window_bars} 根高/低",
                f"{format_number(snapshot.high_250)} / {format_number(snapshot.low_250)}",
            ],
        ],
    )
    builder.heading("信号", level=2)
    bias_label: dict[SignalBias, str] = {
        SignalBias.BULL: "偏多",
        SignalBias.BEAR: "偏空",
        SignalBias.NEUTRAL: "中性",
    }
    if signals:
        builder.bullets(
            [
                f"**{signal.name}**：{signal.value}（{bias_label[signal.bias]}）"
                for signal in signals
            ]
        )
    builder.heading("近 10 根", level=2)
    builder.table(
        ["日期", "收盘", "涨跌%", "MA5", "MA20", "RSI14", "MACD柱", "量比"],
        [
            [
                format_text(row.timestamp),
                format_number(row.close),
                format_signed_percent(row.change_ratio),
                format_number(row.ma5),
                format_number(row.ma20),
                format_number(row.rsi14, 1),
                format_number(row.macdhist, 3),
                format_number(row.vol_ratio),
            ]
            for row in result.recent
        ],
    )
    builder.quote(f"指标由 {format_code('polars_talib')} (TA-Lib 0.8.1) 计算。")
    return builder.render()

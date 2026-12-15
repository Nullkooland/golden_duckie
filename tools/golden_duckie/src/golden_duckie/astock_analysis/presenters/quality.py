"""Markdown presenters for quality-screen results."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime as DateTime

from golden_duckie.astock_analysis.models import (
    CheckStatus,
    QualityScreen,
    QualityScreenBatchItem,
    QualityScreenBatchSuccess,
)
from golden_duckie.astock_data.models import CompanyType
from golden_duckie.core.format import format_code
from golden_duckie.core.markdown import MarkdownBuilder
from golden_duckie.core.parse import CN_TZ

PASS = CheckStatus.PASS
FAIL = CheckStatus.FAIL
EXEMPT = CheckStatus.EXEMPT
NA = CheckStatus.NA
INSUFFICIENT = CheckStatus.INSUFFICIENT
_STATUS_LABEL: dict[CheckStatus, str] = {
    PASS: "✅ 通过",
    FAIL: "❌ 未通过",
    EXEMPT: "🔵 豁免",
    NA: "➖ 不适用",
    INSUFFICIENT: "⚠️ 数据不足",
}


def build_batch_markdown(items: Sequence[QualityScreenBatchItem]) -> str:
    """Build a compact batch summary table while keeping per-stock detail."""
    num_items_total = len(items)
    num_items_succeeded = sum(1 for item in items if isinstance(item, QualityScreenBatchSuccess))
    num_items_failed = num_items_total - num_items_succeeded
    rows: list[list[str]] = []
    for item in items:
        if isinstance(item, QualityScreenBatchSuccess):
            result = item.screen
            failed_codes = (
                ", ".join(format_code(code) for code in result.failed_metric_codes) or "—"
            )
            rows.append(
                [
                    format_code(item.secid),
                    result.name or "—",
                    format_code(result.verdict.value),
                    failed_codes,
                    "—",
                ]
            )
        else:
            rows.append(
                [
                    format_code(item.secid),
                    "—",
                    format_code("failed"),
                    "—",
                    item.error if item.error else "unknown error",
                ]
            )
    return (
        MarkdownBuilder()
        .heading("批量质量去劣快筛")
        .bullets(
            [f"合计：{num_items_total}；成功：{num_items_succeeded}；失败：{num_items_failed}"]
        )
        .table(["代码", "名称", "结论", "未通过项", "错误"], rows)
        .render()
        + "\n"
    )


def render_quality_screen(data: QualityScreen) -> str:
    industry = data.industry
    cyclical = industry is CompanyType.CYCLICAL
    years = data.years
    metrics = data.metrics
    failed = data.failed_metric_codes
    exempted = data.exempted_metric_codes
    insufficient = data.insufficient_metric_codes
    if failed:
        verdict_label = "排除"
    elif exempted:
        verdict_label = "豁免通过"
    else:
        verdict_label = "通过" if not insufficient else "通过（有数据缺口，待复核）"
    label_map = {metric.metric_code: metric for metric in metrics}
    title = (
        f"{data.name} {format_code(data.secid)}"
        if data.name is not None and data.name != ""
        else format_code(data.secid)
    )
    builder = MarkdownBuilder().heading(f"去劣质量快筛：{title}")
    builder.paragraph(
        f"筛选日期：{data.as_of or DateTime.now(CN_TZ).date()} ｜ "
        f"类型：{industry.value if industry is not None else '—'} ｜ "
        f"周期股：{'是（近 5 年中周期 ROE 口径）' if cyclical else '否'} ｜ "
        f"年报数据：{len(years)} 期" + (f"（{years[-1]}–{years[0]}）" if years else "")
    )
    builder.table(
        ["#", "指标", "数值", "排除线", "结果", "说明"],
        [
            [
                str(index),
                metric.label,
                metric.value_text,
                metric.threshold,
                str(_STATUS_LABEL.get(metric.status, metric.status)),
                metric.detail,
            ]
            for index, metric in enumerate(metrics, start=1)
        ],
        aligns=[None, None, "right", None, None, None],
    )
    builder.paragraph(f"**结论：{verdict_label}**")
    notes: list[str] = []
    if failed:
        notes.append("未通过：" + "、".join(label_map[metric_code].label for metric_code in failed))
    if exempted:
        notes.append("豁免：" + "、".join(label_map[metric_code].label for metric_code in exempted))
    if insufficient:
        notes.append(
            "数据不足（不当作通过也不当作排除）："
            + "、".join(label_map[metric_code].label for metric_code in insufficient)
        )
    if data.manual_review_metric_codes:
        reasons = [
            f"{metric_code}({metric.reason_code})"
            for code in data.manual_review_metric_codes
            if code in label_map
            for metric_code, metric in ((label_map[code].label, label_map[code]),)
        ]
        notes.append("人工复核：" + "、".join(reasons))
    if data.resolution_codes:
        codes = ", ".join(format_code(code) for code in data.resolution_codes)
        notes.append("结构化原因码：" + codes)
    if not failed and not exempted and not insufficient:
        notes.append("7 项均为通过。")
    if notes:
        builder.bullets(notes)

    return builder.render()

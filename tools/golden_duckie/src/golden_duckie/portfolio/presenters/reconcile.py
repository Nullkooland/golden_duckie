"""Markdown presenters for reconciliation reports."""

from datetime import date as Date

from golden_duckie.core.format import format_code
from golden_duckie.core.markdown import MarkdownBuilder
from golden_duckie.portfolio.models import (
    FindingSeverity,
    ReconcileFinding,
)
from golden_duckie.portfolio.presenters.responses import ReconciliationReportView


def render_reconciliation_report(
    findings: list[ReconcileFinding],
    num_items_checked: int,
    document_date: Date | None,
    snapshot_date: Date | None,
    title: str,
) -> ReconciliationReportView:
    checks_passed = not any(
        finding.severity in {FindingSeverity.ERROR, FindingSeverity.WARN} for finding in findings
    )
    builder = MarkdownBuilder().heading(title)
    if document_date or snapshot_date:
        builder.bullets(
            [
                f"文档日期：{document_date or '—'} ｜ 账本/观测日期：{snapshot_date or '—'}",
                f"已对比项目：{num_items_checked}",
            ]
        )
    else:
        builder.bullets([f"已对比项目：{num_items_checked}"])
    if findings:
        builder.table(
            ["级别", "代码", "说明"],
            [
                [
                    format_code(finding.severity),
                    format_code(finding.finding_code),
                    finding.message,
                ]
                for finding in findings
            ],
        )
    else:
        builder.paragraph("✅ 对账通过，未发现差异。")
    builder.paragraph(f"结果：{'✅ 通过' if checks_passed else '❌ 存在差异或未核实项'}")
    return ReconciliationReportView(
        ok=True,
        checks_passed=checks_passed,
        num_items_checked=num_items_checked,
        document_date=document_date,
        snapshot_date=snapshot_date,
        findings=findings,
        markdown=builder.render(),
    )

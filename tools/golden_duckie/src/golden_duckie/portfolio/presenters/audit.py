"""Markdown presenters for document audits."""

from golden_duckie.core.format import format_code
from golden_duckie.core.markdown import MarkdownBuilder
from golden_duckie.portfolio.models import DocumentAudit


def render_document_audit(
    result: DocumentAudit,
    *,
    covered: int,
    checks_total: int,
) -> str:
    builder = MarkdownBuilder().heading("文档审计结果")
    if result.warnings:
        builder.paragraph(f"共 {len(result.warnings)} 条警告（只告警，不改写原文）：")
        builder.table(
            ["代码", "行号", "说明"],
            [
                [format_code(finding.finding_code), str(finding.line), finding.message]
                for finding in result.warnings
            ],
            aligns=[None, "right", None],
        )
    else:
        builder.paragraph(f"✅ 未发现确定性问题（检查 {result.num_tables_checked} 个表格）。")
    if result.not_covered:
        builder.paragraph(f"检查覆盖：{covered}/{checks_total}；未覆盖项（表头未匹配，未执行）：")
        builder.bullets(result.not_covered)
    else:
        builder.paragraph(f"检查覆盖：{covered}/{checks_total} 项全部执行。")
    return builder.render()

"""Markdown presenter for announcement evidence retrieval."""

from golden_duckie.astock_data.models import (
    AnnouncementEvidence,
    AnnouncementPdfStatus,
)
from golden_duckie.core.format import (
    format_code,
    format_grouped_number,
    format_text,
)
from golden_duckie.core.markdown import MarkdownBuilder


def render_announcement_evidence(data: AnnouncementEvidence) -> str:
    title = (
        f"{data.name} {format_code(data.secid)}"
        if data.name is not None and data.name != ""
        else format_code(data.secid)
    )
    builder = MarkdownBuilder().heading(f"公告证据检索 — {title}", level=2)
    builder.bullets(
        [
            f"检索需求：{data.query}；日期区间："
            f"{format_text(data.start_date)} 至 {format_text(data.end_date)}；"
            f"PDF 指标词：{format_text(data.metric_keyword or None)}",
            f"搜索引擎：{data.search_status.value}；"
            f"查询：{format_text(data.search_query or None)}；"
            f"候选 {len(data.web_hits)} 条"
            + (f"；告警：{data.search_warning}" if data.search_warning != "" else ""),
            f"巨潮匹配关键词：{'、'.join(data.tried_keywords) or '—'}；"
            f"命中公告：{data.num_announcements_returned} 条",
        ]
    )
    if data.announcements:
        for row in data.announcements:
            builder.heading(
                f"{format_text(row.date)} {format_text(row.title)}",
                level=3,
            )
            pdf_line = "PDF 路径：—；页数：—"
            excerpt_text: str | None = None
            if row.pdf is not None and row.pdf.status is AnnouncementPdfStatus.OK:
                pdf_line = (
                    f"PDF 路径：{format_text(row.pdf.path)}；页数：{format_text(row.pdf.num_pages)}"
                )
                excerpt_text = row.pdf.excerpt
            elif row.pdf is not None and row.pdf.status is AnnouncementPdfStatus.ERROR:
                pdf_line = (
                    f"PDF 路径：{format_text(row.pdf.path)}；解析错误：{format_text(row.pdf.error)}"
                )
            lines = [
                f"公告 ID：{format_text(row.announcement_id)}",
                f"详情链接：{format_text(row.url)}",
                pdf_line,
            ]
            builder.bullets(lines)
            if excerpt_text is not None and excerpt_text != "":
                builder.quote(excerpt_text)
    else:
        builder.paragraph("未在巨潮命中匹配的公告；可放宽日期区间或调整检索词/指标词。")
    if data.web_hits:
        builder.heading("搜索引擎候选", level=3)
        builder.table(
            ["日期", "标题", "站点", "权威度", "相关性", "链接"],
            [
                [
                    format_text(hit.date),
                    format_text(hit.title),
                    format_text(hit.site_name),
                    format_grouped_number(hit.authority, 1),
                    format_grouped_number(hit.rerank_score, 2),
                    format_text(hit.url),
                ]
                for hit in data.web_hits
            ],
            aligns=[None, None, None, "right", "right", None],
        )
    if data.note != "":
        builder.quote(data.note)
    return builder.render()


__all__ = ["render_announcement_evidence"]

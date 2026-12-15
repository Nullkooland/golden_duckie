"""Mistune-backed markdown parsing and rendering helpers."""

from golden_duckie.core.markdown import (
    MarkdownBuilder,
    extract_tables,
    parse_document_plain_text,
    parse_front_matter_fields,
    parse_inline_plain_text,
)


def test_parse_front_matter_and_formatted_tables() -> None:
    doc = """---
name: 测试
metadata:
  secid: "1.600941"
  tags: ["通信", "A+H"]
data_as_of: "2026-12-16 收盘"
---

# 标题

| 代码 | 名称 | 数值 |
| --- | --- | ---: |
| `1.600941` | **中国移动** | `1,000.50` |
| 缺列 |
"""
    fields = parse_front_matter_fields(doc)
    assert fields["secid"] == '"1.600941"'
    assert fields["data_as_of"] == '"2026-12-16 收盘"'

    tables = extract_tables(doc)
    assert len(tables) == 1
    table = tables[0]
    assert table.line == 11
    assert table.header == ["代码", "名称", "数值"]
    assert table.rows == [(13, ["1.600941", "中国移动", "1,000.50"]), (14, ["缺列"])]

    plain = parse_document_plain_text(doc)
    assert "中国移动" in plain
    assert "**" not in plain
    assert "1.600941" in plain
    assert "name:" not in plain


def test_builder_renders_structured_markdown() -> None:
    rendered = (
        MarkdownBuilder()
        .heading("标题")
        .paragraph("包含 **粗体** 与 `代码`")
        .table(["列一", "列二"], [["a|b", "1"]], aligns=[None, "right"])
        .bullets(["第一项", "第二项"])
        .quote("说明")
        .render()
    )
    assert rendered.startswith("# 标题")
    assert "包含 **粗体** 与 `代码`" in rendered
    assert "| a\\|b | 1 |" in rendered
    assert "- 第一项" in rendered
    assert "> 说明" in rendered
    assert extract_tables(rendered)[0].header == ["列一", "列二"]


def test_inline_plain_text_removes_markup() -> None:
    assert parse_inline_plain_text("**中国移动** `1.600941` [链接](https://example.com)") == (
        "中国移动 1.600941 链接"
    )

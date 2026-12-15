"""Deterministic portfolio markdown audit: warning codes and clean baseline."""

from golden_duckie.portfolio.audit import check_document

CLEAN_DOC = """---
update_date: "2026-12-16"
data_as_of: "2026-12-16 收盘"
---

# 组合

## 持仓

| 总资产 | 总成本 | 账面收益 | 收益率 |
|---|---|---|---|
| `10,000.00` | `11,000.00` | `-1,000.00` | `-9.09%` |

### 资产配置

| 类别 | 市值 | 占比 |
| --- | --- | --- |
| 股票 | `6,000.00` | `60.00%` |
| 黄金 | `4,000.00` | `40.00%` |
| 合计 | `10,000.00` | `100.00%` |

### 黄金

| 持有/克 | 现价/克 | 成本/克 | 总市值 | 总成本 | 收益 | 收益率 |
|---|---|---|---|---|---|---|
| `10` | `400.00` | `450.00` | `4,000.00` | `4,500.00` | `-500.00` | `-11.11%` |

### 基金

| 总市值 | 总成本 | 收益 | 收益率 |
|---|---|---|---|
| `2,000.00` | `2,200.00` | `-200.00` | `-9.09%` |

| 基金 | 份额 | 净值 | 市值 | 成本 | 收益 | 收益率 |
| --- | --- | --- | --- | --- | --- | --- |
| 沪深300 | `1,000.00` | `1.20` | `1,200.00` | `1,300.00` | `-100.00` | `-7.69%` |
| 红利低波 | `500.00` | `1.60` | `800.00` | `900.00` | `-100.00` | `-11.11%` |

### 本周操作建议

| 标的 | 现价 | 下一批触发 | 距触发 |
| --- | --- | --- | --- |
| 紫金 | `24.65` | ① `23.6–24.3` | ① 上沿 `-1.42%` |
"""


def _codes(markdown: str) -> set[str]:
    return {finding.finding_code for finding in check_document(markdown).warnings}


def test_clean_document_passes() -> None:
    result = check_document(CLEAN_DOC)
    assert result.checks_passed is True
    assert result.warnings == []
    assert result.num_tables_checked >= 5


def test_missing_metadata_warns() -> None:
    text = "# 组合\n\n| a | b |\n|---|---|\n| 1 | 2 |\n"
    assert "META001" in _codes(text)


def test_table_column_mismatch_warns() -> None:
    text = CLEAN_DOC + "\n| a | b |\n|---|---|\n| 1 |\n"
    assert "TABLE001" in _codes(text)


def test_total_row_mismatch_warns() -> None:
    text = CLEAN_DOC.replace(
        "| 黄金 | `4,000.00` | `40.00%` |",
        "| 黄金 | `4,000.00` | `30.00%` |",
    )
    assert "TOTAL001" in _codes(text)


def test_holdings_summary_arithmetic_warns() -> None:
    bad_asset = CLEAN_DOC.replace("`10,000.00` | `11,000.00`", "`9,999.00` | `11,000.00`")
    assert "HOLD001" in _codes(bad_asset)

    bad_return = CLEAN_DOC.replace("`-9.09%` |\n\n### 资产配置", "`-8.00%` |\n\n### 资产配置")
    assert "HOLD002" in _codes(bad_return)


def test_gold_arithmetic_warns() -> None:
    bad = CLEAN_DOC.replace("| `4,000.00` | `4,500.00` |", "| `4,100.00` | `4,500.00` |")
    assert "GOLD001" in _codes(bad)


def test_fund_arithmetic_and_summary_warns() -> None:
    bad_row = CLEAN_DOC.replace(
        "| `1,000.00` | `1.20` | `1,200.00`",
        "| `1,000.00` | `1.20` | `1,300.00`",
    )
    codes = _codes(bad_row)
    assert "FUND001" in codes

    bad_total = CLEAN_DOC.replace("| `2,000.00` | `2,200.00`", "| `2,100.00` | `2,200.00`")
    assert "FUND004" in _codes(bad_total)


def test_trigger_distance_below_range_uses_price_vs_low() -> None:
    below = CLEAN_DOC.replace(
        "`24.65` | ① `23.6–24.3` | ① 上沿 `-1.42%`",
        "`22.50` | ① `23.6–24.3` | 已在区间下方 `-4.66%`",
    )
    assert "TRIGGER001" not in _codes(below)


def test_trigger_distance_mismatch_warns() -> None:
    bad = CLEAN_DOC.replace(
        "`24.65` | ① `23.6–24.3` | ① 上沿 `-1.42%`",
        "`24.65` | ① `23.6–24.3` | ① 上沿 `-3.00%`",
    )
    assert "TRIGGER001" in _codes(bad)


def test_missing_gold_table_reports_uncovered_check() -> None:
    text = CLEAN_DOC.split("### 黄金")[0] + "### 基金" + CLEAN_DOC.split("### 基金", 1)[1]
    result = check_document(text)
    assert any("黄金表" in item for item in result.not_covered)
    assert "检查覆盖" in result.markdown


def test_clean_document_covers_all_checks() -> None:
    result = check_document(CLEAN_DOC)
    assert result.not_covered == []
    assert "4/4" in result.markdown

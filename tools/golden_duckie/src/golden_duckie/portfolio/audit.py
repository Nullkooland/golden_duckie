"""Deterministic consistency audit for the portfolio markdown document.

Warn-only and offline: parse markdown tables, check internal arithmetic
(market value, P&L, totals, trigger distances) and structural issues (metadata,
table column counts). It never rewrites the document; findings may be false
positives and should be reviewed by a human before changing text.
"""

import re

from golden_duckie.core.format import format_percent, format_significant
from golden_duckie.core.markdown import MarkdownTable as _Table
from golden_duckie.core.rounding import (
    BOUNDARY_EPS,
    is_near_zero,
    round_money,
    round_percent,
)
from golden_duckie.core.views import build_view
from golden_duckie.portfolio.document import (
    PortfolioDocument,
    parse_first_number,
    plain_cell,
)
from golden_duckie.portfolio.models import AuditFinding, DocumentAudit
from golden_duckie.portfolio.presenters import audit as presenter
from golden_duckie.portfolio.presenters.responses import DocumentAuditView

_NUMBER_RE = re.compile(r"^[+-]?\d[\d,]*(?:\.\d+)?$")
_PERCENT_RE = re.compile(r"([+-]?\d+(?:\.\d+)?)\s*%")
_RANGE_RE = re.compile(
    r"(?<![\d.])(\d+(?:,\d{3})*(?:\.\d+)?)\s*(?:–|—|-|~|至)\s*(\d+(?:,\d{3})*(?:\.\d+)?)"
)


def _plain(cell: str) -> str:
    return plain_cell(cell)


def _parse_number(cell: str) -> tuple[float, bool] | None:
    text = _plain(cell).replace(" ", "")
    is_percent = text.endswith("%")
    if is_percent:
        text = text[:-1].rstrip()
    if not _NUMBER_RE.fullmatch(text):
        return None
    try:
        value = float(text.replace(",", ""))
    except ValueError:
        return None
    return (value / 100.0 if is_percent else value), is_percent


def _header_index(table: _Table, *needles: str) -> int | None:
    for index, cell in enumerate(table.header):
        text = _plain(cell)
        if all(needle in text for needle in needles):
            return index
    return None


def _check_metadata(document: PortfolioDocument, findings: list[AuditFinding]) -> None:
    fields = document.front_matter_fields
    if not fields:
        findings.append(
            AuditFinding("META001", 1, "缺少 YAML front-matter（update_date / data_as_of）")
        )
        return
    missing = [key for key in ("update_date", "data_as_of") if key not in fields]
    if missing:
        findings.append(AuditFinding("META002", 1, f"front-matter 缺少字段：{', '.join(missing)}"))


def _check_table_columns(table: _Table, findings: list[AuditFinding]) -> None:
    width = len(table.header)
    for line_number, cells in table.rows:
        if len(cells) != width:
            findings.append(
                AuditFinding(
                    "TABLE001",
                    line_number,
                    f"表格列数 {len(cells)} 与表头 {width} 列不一致",
                )
            )


def _check_total_rows(table: _Table, findings: list[AuditFinding]) -> None:
    total_rows = [
        (line_number, cells)
        for line_number, cells in table.rows
        if cells and _plain(cells[0]) in {"合计", "总计"}
    ]
    if len(total_rows) != 1:
        return
    total_line, total_cells = total_rows[0]
    data_rows = [
        (line_number, cells) for line_number, cells in table.rows if line_number != total_line
    ]
    if len(data_rows) < 2:
        return
    for column_index in range(1, min(len(table.header), len(total_cells))):
        total = _parse_number(total_cells[column_index])
        if total is None:
            continue
        values: list[tuple[float, bool]] = []
        valid = True
        for _, cells in data_rows:
            if column_index >= len(cells):
                valid = False
                break
            parsed = _parse_number(cells[column_index])
            if parsed is None:
                valid = False
                break
            values.append(parsed)
        if not valid or not values:
            continue
        total_value, total = total
        if any(is_percent != total for _, is_percent in values):
            continue
        summed = sum((value for value, _ in values), 0.0)
        tolerance = (2e-4 + 1e-4 * len(values)) if total else (2e-2 + 1e-2 * len(values))
        if abs(summed - total_value) > tolerance + BOUNDARY_EPS:
            if total:
                detail = (
                    f"「{_plain(table.header[column_index])}」合计 "
                    f"{format_percent(total_value)} ≠ 分项和 {format_percent(summed)}"
                )
            else:
                detail = (
                    f"「{_plain(table.header[column_index])}」合计 "
                    f"{format_significant(total_value)} ≠ 分项和 {round_money(summed):.2f}"
                )
            findings.append(AuditFinding("TOTAL001", total_line, detail))


def _check_holdings_summary(
    tables: list[_Table], findings: list[AuditFinding], not_covered: list[str]
) -> bool:
    matched = False
    for table in tables:
        if not (
            _header_index(table, "总资产") is not None
            and _header_index(table, "总成本") is not None
            and _header_index(table, "收益") is not None
            and _header_index(table, "收益率") is not None
        ):
            continue
        matched = True
        if not table.rows:
            continue
        line_number, cells = table.rows[0]
        indexes = {
            "asset": _header_index(table, "总资产"),
            "cost": _header_index(table, "总成本"),
            "pnl": _header_index(table, "收益"),
            "return_ratio": _header_index(table, "收益率"),
        }
        parsed: dict[str, tuple[float, bool]] = {}
        for key, index in indexes.items():
            if index is None or index >= len(cells):
                break
            item = _parse_number(cells[index])
            if item is not None:
                parsed[key] = item
        if len(parsed) != 4:
            continue
        asset, cost, pnl, return_ratio = (
            parsed["asset"][0],
            parsed["cost"][0],
            parsed["pnl"][0],
            parsed["return_ratio"][0],
        )
        if abs(asset - (cost + pnl)) > 2e-2 + BOUNDARY_EPS:
            findings.append(
                AuditFinding(
                    "HOLD001",
                    line_number,
                    f"总资产 {format_significant(asset)} ≠ 总成本 {format_significant(cost)} "
                    f"+ 账面收益 {format_significant(pnl)}",
                )
            )
        if not is_near_zero(cost):
            expected = pnl / cost
            if abs(expected - return_ratio) > 2e-4 + BOUNDARY_EPS:
                findings.append(
                    AuditFinding(
                        "HOLD002",
                        line_number,
                        f"收益率 {format_percent(return_ratio)} ≠ 账面收益/总成本 "
                        f"{format_percent(round_percent(expected))}",
                    )
                )
    if not matched:
        not_covered.append(
            "持仓总览表（总资产/总成本/账面收益/收益率）：未找到，跳过 HOLD001–HOLD002"
        )
    return matched


def _check_gold_row(
    tables: list[_Table], findings: list[AuditFinding], not_covered: list[str]
) -> bool:
    matched = False
    for table in tables:
        quantity_index = _header_index(table, "持有/克")
        price_index = _header_index(table, "现价/克")
        cost_index = _header_index(table, "成本/克")
        market_value_index = _header_index(table, "总市值")
        total_cost_index = _header_index(table, "总成本")
        profit_loss_index = _header_index(table, "收益")
        return_index = _header_index(table, "收益率")
        if None in (
            quantity_index,
            price_index,
            cost_index,
            market_value_index,
            total_cost_index,
            profit_loss_index,
            return_index,
        ):
            continue
        matched = True
        for line_number, cells in table.rows:
            indexes = (
                quantity_index,
                price_index,
                cost_index,
                market_value_index,
                total_cost_index,
                profit_loss_index,
                return_index,
            )
            max_index = max(index for index in indexes if index is not None)
            if len(cells) <= max_index:
                continue
            keys = [
                ("quantity", quantity_index),
                ("price", price_index),
                ("cost_per_gram", cost_index),
                ("market_value", market_value_index),
                ("total_cost", total_cost_index),
                ("pnl", profit_loss_index),
                ("return_ratio", return_index),
            ]
            values: dict[str, float] = {}
            for key, index in keys:
                if index is None:
                    break
                parsed = _parse_number(cells[index])
                if parsed is not None:
                    values[key] = parsed[0]
            if len(values) != len(keys):
                continue
            if abs(values["market_value"] - values["quantity"] * values["price"]) > (
                5e-2 + BOUNDARY_EPS
            ):
                findings.append(
                    AuditFinding("GOLD001", line_number, "黄金总市值 ≠ 持有克数 × 现价/克")
                )
            if abs(values["total_cost"] - values["quantity"] * values["cost_per_gram"]) > (
                5e-2 + BOUNDARY_EPS
            ):
                findings.append(
                    AuditFinding("GOLD002", line_number, "黄金总成本 ≠ 持有克数 × 成本/克")
                )
            if abs(values["pnl"] - (values["market_value"] - values["total_cost"])) > (
                5e-2 + BOUNDARY_EPS
            ):
                findings.append(AuditFinding("GOLD003", line_number, "黄金收益 ≠ 总市值 − 总成本"))
            if not is_near_zero(values["total_cost"]):
                expected = values["pnl"] / values["total_cost"]
                if abs(expected - values["return_ratio"]) > 2e-4 + BOUNDARY_EPS:
                    findings.append(
                        AuditFinding("GOLD004", line_number, "黄金收益率 ≠ 收益/总成本")
                    )
    if not matched:
        not_covered.append(
            "黄金表（持有/克、现价/克、总市值、总成本、收益、收益率）：未找到，跳过 GOLD001–GOLD004"
        )
    return matched


def _check_fund_tables(
    tables: list[_Table], findings: list[AuditFinding], not_covered: list[str]
) -> bool:
    details: list[tuple[int, list[str]]] = []
    detail_table: _Table | None = None
    summary_table: _Table | None = None
    for table in tables:
        if _header_index(table, "份额") is not None and _header_index(table, "净值") is not None:
            detail_table = table
            details = table.rows
            break
    if detail_table is None:
        not_covered.append(
            "基金明细表（份额/净值/市值/成本/收益/收益率）：未找到，跳过 FUND001–FUND003"
        )
    if detail_table is not None:
        shares_index = _header_index(detail_table, "份额")
        nav_index = _header_index(detail_table, "净值")
        market_value_index = _header_index(detail_table, "市值")
        cost_index = _header_index(detail_table, "成本")
        profit_loss_index = _header_index(detail_table, "收益")
        return_index = _header_index(detail_table, "收益率")
        if None not in (
            shares_index,
            nav_index,
            market_value_index,
            cost_index,
            profit_loss_index,
            return_index,
        ):
            total_market_value = 0.0
            total_cost = 0.0
            for line_number, cells in details:
                indexes = [
                    shares_index,
                    nav_index,
                    market_value_index,
                    cost_index,
                    profit_loss_index,
                    return_index,
                ]
                if any(index is None or index >= len(cells) for index in indexes):
                    continue
                parsed = [_parse_number(cells[index]) for index in indexes if index is not None]
                if any(item is None for item in parsed):
                    continue
                values = [item[0] for item in parsed if item is not None]
                shares, nav, market_value, cost, pnl, return_ratio = values
                total_market_value += market_value
                total_cost += cost
                if abs(market_value - shares * nav) > 5e-2 + BOUNDARY_EPS:
                    findings.append(AuditFinding("FUND001", line_number, "基金市值 ≠ 份额 × 净值"))
                if abs(pnl - (market_value - cost)) > 5e-2 + BOUNDARY_EPS:
                    findings.append(AuditFinding("FUND002", line_number, "基金收益 ≠ 市值 − 成本"))
                if not is_near_zero(cost):
                    expected = pnl / cost
                    if abs(expected - return_ratio) > 2e-4 + BOUNDARY_EPS:
                        findings.append(
                            AuditFinding("FUND003", line_number, "基金收益率 ≠ 收益/成本")
                        )
            detail_index = tables.index(detail_table)
            for table in tables[:detail_index]:
                if (
                    _plain(table.header[0]) == "总市值"
                    and _header_index(table, "总成本") is not None
                    and _header_index(table, "持有/克") is None
                ):
                    summary_table = table
                    break
            if summary_table is None:
                not_covered.append(
                    "基金汇总表（总市值/总成本/收益/收益率）：未找到，跳过 FUND004–FUND007"
                )
            if summary_table is not None and summary_table.rows:
                line_number, cells = summary_table.rows[0]
                market_value_index = _header_index(summary_table, "总市值")
                cost_index = _header_index(summary_table, "总成本")
                profit_loss_index = _header_index(summary_table, "收益")
                return_index = _header_index(summary_table, "收益率")
                if (
                    None not in (market_value_index, cost_index)
                    and market_value_index is not None
                    and cost_index is not None
                ):
                    market_value_cell = (
                        _parse_number(cells[market_value_index])
                        if market_value_index < len(cells)
                        else None
                    )
                    cost_cell = (
                        _parse_number(cells[cost_index]) if cost_index < len(cells) else None
                    )
                    if market_value_cell is not None and cost_cell is not None:
                        if abs(market_value_cell[0] - total_market_value) > 0.1 + BOUNDARY_EPS:
                            findings.append(
                                AuditFinding(
                                    "FUND004",
                                    line_number,
                                    (
                                        f"基金总市值 {format_significant(market_value_cell[0])} "
                                        f"≠ 明细市值合计 {round_money(total_market_value):.2f}"
                                    ),
                                )
                            )
                        if abs(cost_cell[0] - total_cost) > 0.1 + BOUNDARY_EPS:
                            findings.append(
                                AuditFinding(
                                    "FUND005",
                                    line_number,
                                    (
                                        f"基金总成本 {format_significant(cost_cell[0])} "
                                        f"≠ 明细成本合计 {round_money(total_cost):.2f}"
                                    ),
                                )
                            )
                if all(
                    index is not None and index < len(cells)
                    for index in (
                        market_value_index,
                        cost_index,
                        profit_loss_index,
                        return_index,
                    )
                ):
                    parsed_summary = {}
                    for key, index in (
                        ("market_value", market_value_index),
                        ("cost", cost_index),
                        ("pnl", profit_loss_index),
                        ("return_ratio", return_index),
                    ):
                        if index is not None:
                            item = _parse_number(cells[index])
                            if item is not None:
                                parsed_summary[key] = item[0]
                    if len(parsed_summary) == 4:
                        diff = parsed_summary["pnl"] - (
                            parsed_summary["market_value"] - parsed_summary["cost"]
                        )
                        if abs(diff) > 5e-2 + BOUNDARY_EPS:
                            findings.append(
                                AuditFinding(
                                    "FUND006", line_number, "基金汇总收益 ≠ 总市值 − 总成本"
                                )
                            )
                        if not is_near_zero(parsed_summary["cost"]):
                            expected = parsed_summary["pnl"] / parsed_summary["cost"]
                            if abs(expected - parsed_summary["return_ratio"]) > (
                                2e-4 + BOUNDARY_EPS
                            ):
                                findings.append(
                                    AuditFinding(
                                        "FUND007", line_number, "基金汇总收益率 ≠ 收益/成本"
                                    )
                                )
    return detail_table is not None


def _first_number(cell: str) -> float | None:
    return parse_first_number(_plain(cell))


def _check_trigger_distances(
    tables: list[_Table], findings: list[AuditFinding], not_covered: list[str]
) -> bool:
    matched = False
    for table in tables:
        trigger_idx = _header_index(table, "触发")
        if trigger_idx is None:
            # header "下一批触发" contains 触发 but not 距触发
            trigger_idx = _header_index(table, "距触发")
        if trigger_idx is None:
            continue
        header_plain = [_plain(cell) for cell in table.header]
        # Find trigger level column (has 触发, not 距触发) and distance column.
        trigger_columns = [
            index
            for index, text in enumerate(header_plain)
            if "触发" in text and "距触发" not in text
        ]
        distance_columns = [index for index, text in enumerate(header_plain) if "距触发" in text]
        if not trigger_columns and "现状" in header_plain:
            trigger_columns = [index for index, text in enumerate(header_plain) if "触发" in text]
        if not trigger_columns:
            continue
        trigger_col = trigger_columns[0]
        dist_col = distance_columns[0] if distance_columns else _header_index(table, "现状")
        price_col = _header_index(table, "现价")
        if dist_col is None:
            continue
        matched = True
        for line_number, cells in table.rows:
            if trigger_col >= len(cells) or dist_col >= len(cells):
                continue
            match = _RANGE_RE.search(_plain(cells[trigger_col]))
            if not match:
                continue
            low = float(match.group(1).replace(",", ""))
            high = float(match.group(2).replace(",", ""))
            if low <= 0 or high <= low:
                continue
            price: float | None = None
            if price_col is not None and price_col < len(cells):
                price = _first_number(cells[price_col])
            if price is None:
                price = _first_number(cells[dist_col])
            if price is None or price <= 0:
                continue
            dist_text = _plain(cells[dist_col])
            if "现状" in header_plain[dist_col] and "差" not in dist_text:
                continue
            dist_match = _PERCENT_RE.search(dist_text)
            if not dist_match:
                continue
            reported = float(dist_match.group(1)) / 100.0
            if low <= price <= high:
                continue
            expected = (high / price - 1) if price > high else (price / low - 1)
            if abs(expected - reported) > 6e-4 + BOUNDARY_EPS:
                findings.append(
                    AuditFinding(
                        "TRIGGER001",
                        line_number,
                        (
                            f"触发区间 {format_significant(low)}–{format_significant(high)}、"
                            f"现价 {format_significant(price)} 对应距离 "
                            f"{format_percent(round_percent(expected))}，"
                            f"文档写 {format_percent(reported)}"
                        ),
                    )
                )
    if not matched:
        not_covered.append("触发距离表（触发区间/距触发或现状）：未找到，跳过 TRIGGER001")
    return matched


def check_document(markdown: str) -> DocumentAuditView:
    """Audit a portfolio markdown document and return warn-only findings."""
    findings: list[AuditFinding] = []
    not_covered: list[str] = []
    document = PortfolioDocument.parse(markdown)
    _check_metadata(document, findings)
    tables = document.tables
    for table in tables:
        _check_table_columns(table, findings)
        _check_total_rows(table, findings)
    checks = (
        _check_holdings_summary(tables, findings, not_covered),
        _check_gold_row(tables, findings, not_covered),
        _check_fund_tables(tables, findings, not_covered),
        _check_trigger_distances(tables, findings, not_covered),
    )
    covered = sum(1 for ran in checks if ran)

    result = DocumentAudit(
        ok=True,
        checks_passed=not findings,
        warnings=findings,
        num_tables_checked=len(tables),
        not_covered=not_covered,
    )
    return build_view(
        DocumentAuditView,
        result,
        markdown=presenter.render_document_audit(result, covered=covered, checks_total=len(checks)),
    )

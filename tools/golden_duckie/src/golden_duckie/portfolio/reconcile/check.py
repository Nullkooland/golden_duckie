"""Ledger/document/market reconciliation checks."""

from dataclasses import dataclass
from datetime import date as Date
from pathlib import Path

from golden_duckie.core.format import format_signed_percent, format_significant
from golden_duckie.core.rounding import BOUNDARY_EPS
from golden_duckie.portfolio import ledger
from golden_duckie.portfolio.document import (
    DATE_RE as _DATE_RE,
)
from golden_duckie.portfolio.document import PortfolioDocument
from golden_duckie.portfolio.document import extract_document_code as _extract_code
from golden_duckie.portfolio.document import find_header as _find_header
from golden_duckie.portfolio.document import normalize_label as _normalize_label
from golden_duckie.portfolio.document import parse_first_number as _first_number
from golden_duckie.portfolio.document import parse_first_percent_ratio as _first_ratio
from golden_duckie.portfolio.document import plain_cell as _plain
from golden_duckie.portfolio.models import (
    FindingSeverity,
    LedgerSnapshot,
    LedgerSnapshotData,
    LedgerSnapshotPosition,
    MarketObservation,
    ReconcileFinding,
)
from golden_duckie.portfolio.presenters import reconcile as presenter
from golden_duckie.portfolio.presenters.responses import ReconciliationReportView

from .parse import _add_finding, _compare_document_value


# --------------------------------------------------------------------------- #
# document <-> ledger snapshot
# --------------------------------------------------------------------------- #
@dataclass(slots=True)
class _ReconcileContext:
    document: PortfolioDocument
    snapshot: LedgerSnapshotData
    document_date: object
    positions: list[LedgerSnapshotPosition]
    num_items_checked: int
    findings: list[ReconcileFinding]


def _category_sum(rows: list[LedgerSnapshotPosition], categories: set[str]) -> float:
    return sum(
        (row.market_value for row in rows if row.category in categories),
        0.0,
    )


def _category_cost_sum(rows: list[LedgerSnapshotPosition], categories: set[str]) -> float:
    return sum(
        (row.cost for row in rows if row.category in categories),
        0.0,
    )


def _check_allocation_table(ctx: _ReconcileContext) -> None:
    snapshot = ctx.snapshot
    rows = ctx.positions
    # Asset allocation table: 类别 | 市值 | 占比 | ...
    allocation = ctx.document.find_table(
        lambda h: "类别" in h and "市值" in h and "占比" in h,
    )
    if allocation is not None:
        table = allocation
        header = [_plain(cell) for cell in table.header]
        market_value_index = _find_header(header, "市值")
        if market_value_index is not None:
            for _, cells in table.rows:
                if len(cells) <= market_value_index:
                    continue
                label = _plain(cells[0])
                raw_value = _first_number(cells[market_value_index])
                if raw_value is None:
                    continue
                if "应急金" in label:
                    expected = sum(
                        (
                            ledger_row.market_value
                            for ledger_row in rows
                            if ledger_row.category == "现金"
                            and (ledger_row.bucket or "") == "应急金"
                        ),
                        0.0,
                    )
                    ctx.num_items_checked += _compare_document_value(
                        ctx.findings,
                        "ALLOC_MISMATCH",
                        label,
                        raw_value,
                        expected,
                        5e-2,
                    )
                elif "弹药库" in label:
                    expected = sum(
                        (
                            ledger_row.market_value
                            for ledger_row in rows
                            if ledger_row.category == "现金"
                            and (ledger_row.bucket or "") == "弹药库"
                        ),
                        0.0,
                    )
                    ctx.num_items_checked += _compare_document_value(
                        ctx.findings,
                        "ALLOC_MISMATCH",
                        label,
                        raw_value,
                        expected,
                        5e-2,
                    )
                elif "在途" in label:
                    expected = sum(
                        (
                            ledger_row.market_value
                            for ledger_row in rows
                            if ledger_row.category == "现金" and (ledger_row.bucket or "") == "在途"
                        ),
                        0.0,
                    )
                    ctx.num_items_checked += _compare_document_value(
                        ctx.findings,
                        "ALLOC_MISMATCH",
                        label,
                        raw_value,
                        expected,
                        5e-2,
                    )
                elif "债券" in label:
                    ctx.num_items_checked += _compare_document_value(
                        ctx.findings,
                        "ALLOC_MISMATCH",
                        label,
                        raw_value,
                        _category_sum(rows, {"债券"}),
                        5e-2,
                    )
                elif "黄金" in label:
                    ctx.num_items_checked += _compare_document_value(
                        ctx.findings,
                        "ALLOC_MISMATCH",
                        label,
                        raw_value,
                        _category_sum(rows, {"黄金"}),
                        5e-2,
                    )
                elif "基金" in label:
                    ctx.num_items_checked += _compare_document_value(
                        ctx.findings,
                        "ALLOC_MISMATCH",
                        label,
                        raw_value,
                        _category_sum(rows, {"宽基", "主题", "基金"}),
                        5e-2,
                    )
                elif "股票" in label:
                    ctx.num_items_checked += _compare_document_value(
                        ctx.findings,
                        "ALLOC_MISMATCH",
                        label,
                        raw_value,
                        _category_sum(rows, {"个股", "股票"}),
                        5e-2,
                    )
                elif label in {"合计", "总计"}:
                    ctx.num_items_checked += _compare_document_value(
                        ctx.findings,
                        "TOTAL_MISMATCH",
                        "资产配置合计",
                        raw_value,
                        snapshot.total_market_value,
                        5e-2,
                    )


def _check_gold_table(ctx: _ReconcileContext) -> None:
    rows = ctx.positions
    # Gold table: 持有/克 | 现价/克 | 成本/克 | 总市值 | 总成本 ...
    gold = ctx.document.find_table(
        lambda h: "持有/克" in h and "总市值" in h and "总成本" in h,
    )
    gold_rows = [ledger_row for ledger_row in rows if ledger_row.category == "黄金"]
    if gold is not None and gold_rows:
        table = gold
        header = [_plain(cell) for cell in table.header]
        quantity_index = _find_header(header, "持有/克")
        price_index = _find_header(header, "现价/克")
        market_value_index = _find_header(header, "总市值")
        cost_index = _find_header(header, "总成本")
        if None not in (quantity_index, price_index, market_value_index, cost_index) and table.rows:
            cells = table.rows[0][1]
            gold_row = gold_rows[0]
            if quantity_index is not None and quantity_index < len(cells):
                value = _first_number(cells[quantity_index])
                if value is not None and gold_row.quantity is not None:
                    ctx.num_items_checked += _compare_document_value(
                        ctx.findings,
                        "GOLD_QTY_MISMATCH",
                        "黄金持有克数",
                        value,
                        gold_row.quantity,
                        1e-4,
                    )
            if price_index is not None and price_index < len(cells):
                value = _first_number(cells[price_index])
                if value is not None and gold_row.price is not None:
                    ctx.num_items_checked += _compare_document_value(
                        ctx.findings,
                        "GOLD_PRICE_MISMATCH",
                        "黄金现价/克",
                        value,
                        gold_row.price,
                        2e-2,
                    )
            if market_value_index is not None and market_value_index < len(cells):
                value = _first_number(cells[market_value_index])
                if value is not None:
                    ctx.num_items_checked += _compare_document_value(
                        ctx.findings,
                        "GOLD_VALUE_MISMATCH",
                        "黄金总市值",
                        value,
                        gold_row.market_value,
                        5e-2,
                    )
            if cost_index is not None and cost_index < len(cells):
                value = _first_number(cells[cost_index])
                if value is not None:
                    ctx.num_items_checked += _compare_document_value(
                        ctx.findings,
                        "GOLD_COST_MISMATCH",
                        "黄金总成本",
                        value,
                        gold_row.cost,
                        5e-2,
                    )


def _check_holdings_summary(ctx: _ReconcileContext) -> None:
    snapshot = ctx.snapshot
    # Holdings summary table: 总资产 | 总成本 | 账面收益 | 收益率
    summary = ctx.document.find_table(
        lambda h: "总资产" in h and "总成本" in h and "账面收益" in h and "收益率" in h,
    )
    if summary is not None and summary.rows:
        header = [_plain(cell) for cell in summary.header]
        cells = summary.rows[0][1]
        total_market_value_index = _find_header(header, "总资产")
        total_cost_index = _find_header(header, "总成本")
        profit_loss_index = _find_header(header, "账面收益")
        return_index = _find_header(header, "收益率")
        if total_market_value_index is not None and total_market_value_index < len(cells):
            value = _first_number(cells[total_market_value_index])
            if value is not None:
                ctx.num_items_checked += _compare_document_value(
                    ctx.findings,
                    "SUMMARY_MISMATCH",
                    "持仓总览总资产",
                    value,
                    snapshot.total_market_value,
                    5e-2,
                )
        if total_cost_index is not None and total_cost_index < len(cells):
            value = _first_number(cells[total_cost_index])
            if value is not None:
                ctx.num_items_checked += _compare_document_value(
                    ctx.findings,
                    "SUMMARY_MISMATCH",
                    "持仓总览总成本",
                    value,
                    snapshot.total_cost,
                    5e-2,
                )
        if profit_loss_index is not None and profit_loss_index < len(cells):
            value = _first_number(cells[profit_loss_index])
            if value is not None:
                ctx.num_items_checked += _compare_document_value(
                    ctx.findings,
                    "SUMMARY_MISMATCH",
                    "持仓总览账面收益",
                    value,
                    snapshot.pnl,
                    5e-2,
                )
        if (
            return_index is not None
            and return_index < len(cells)
            and snapshot.return_ratio is not None
        ):
            value = _first_ratio(cells[return_index])
            if value is not None:
                ctx.num_items_checked += _compare_document_value(
                    ctx.findings,
                    "SUMMARY_MISMATCH",
                    "持仓总览收益率",
                    value,
                    snapshot.return_ratio,
                    2e-4,
                )


def _check_stock_detail(ctx: _ReconcileContext) -> None:
    rows = ctx.positions
    # Stock holdings detail table: 标的 | 持股 | 成本价 | 成本 | ... | 市值
    stock_detail = ctx.document.find_table(
        lambda h: bool(h) and h[0] == "标的" and "持股" in h and "市值" in h,
    )
    if stock_detail is not None:
        header = [_plain(cell) for cell in stock_detail.header]
        shares_index = _find_header(header, "持股")
        cost_index = _find_header(header, "成本")
        market_value_index = _find_header(header, "市值")
        ledger_stocks = [
            ledger_row for ledger_row in rows if ledger_row.category in {"个股", "股票"}
        ]
        if shares_index is not None and cost_index is not None and market_value_index is not None:
            for _, cells in stock_detail.rows:
                code, name = _extract_code(cells[0])
                if code is None:
                    continue
                code_text = str(code)
                matched = next(
                    (
                        ledger_row
                        for ledger_row in ledger_stocks
                        if (ledger_row.instrument_id or "") == code_text
                        or (ledger_row.instrument_id or "").endswith(code.code)
                        or ledger_row.name == name
                    ),
                    None,
                )
                if matched is None:
                    _add_finding(
                        ctx.findings,
                        "STOCK_ROW_MISSING",
                        FindingSeverity.ERROR,
                        f"账本缺少股票 {name}（{code}）",
                    )
                    continue
                if any(
                    index is None or index >= len(cells)
                    for index in (shares_index, cost_index, market_value_index)
                ):
                    continue
                shares_value = _first_number(cells[shares_index])
                cost_value = _first_number(cells[cost_index])
                market_value_variance = _first_number(cells[market_value_index])
                if shares_value is not None and matched.quantity is not None:
                    ctx.num_items_checked += _compare_document_value(
                        ctx.findings,
                        "STOCK_ROW_MISMATCH",
                        f"{name} 持股",
                        shares_value,
                        matched.quantity,
                        1e-4,
                    )
                if cost_value is not None:
                    ctx.num_items_checked += _compare_document_value(
                        ctx.findings,
                        "STOCK_ROW_MISMATCH",
                        f"{name} 成本",
                        cost_value,
                        matched.cost,
                        5e-2,
                    )
                if market_value_variance is not None:
                    ctx.num_items_checked += _compare_document_value(
                        ctx.findings,
                        "STOCK_ROW_MISMATCH",
                        f"{name} 市值",
                        market_value_variance,
                        matched.market_value,
                        5e-2,
                    )


def _check_update_log(ctx: _ReconcileContext) -> None:
    snapshot = ctx.snapshot
    document_date = ctx.document_date
    # Latest update-record row: date and total assets should track the document.
    update_log = ctx.document.find_table(
        lambda h: bool(h) and h[0] == "日期" and "总资产" in h and "收益率" in h,
    )
    if update_log is not None and update_log.rows:
        header = [_plain(cell) for cell in update_log.header]
        total_market_value_index = _find_header(header, "总资产")
        first_cells = update_log.rows[0][1]
        date_match = _DATE_RE.search(_plain(first_cells[0]))
        if date_match:
            latest_date = Date.fromisoformat(date_match.group(1))
            ctx.num_items_checked += 1
            if latest_date != document_date:
                _add_finding(
                    ctx.findings,
                    "UPDATE_LOG_DATE_MISMATCH",
                    FindingSeverity.ERROR,
                    f"更新记录最新一行 {latest_date} ≠ 文档数据日期 {document_date}",
                )
            elif total_market_value_index is not None and total_market_value_index < len(
                first_cells
            ):
                total_value = _first_number(first_cells[total_market_value_index])
                if total_value is not None:
                    ctx.num_items_checked += _compare_document_value(
                        ctx.findings,
                        "UPDATE_LOG_MISMATCH",
                        "更新记录最新总资产",
                        total_value,
                        snapshot.total_market_value,
                        5e-2,
                    )


def _check_realized_pnl(ctx: _ReconcileContext) -> None:
    snapshot = ctx.snapshot
    # Realized PnL baseline stated in prose should match ledger realized events.
    document_realized_pnl = ctx.document.realized_pnl()
    if document_realized_pnl is not None:
        ctx.num_items_checked += _compare_document_value(
            ctx.findings,
            "REALIZED_MISMATCH",
            "已实现盈亏",
            document_realized_pnl,
            snapshot.realized_pnl,
            5e-2,
        )


def _check_fund_tables(ctx: _ReconcileContext) -> None:
    rows = ctx.positions
    # Fund summary and detail.
    fund_categories = {"宽基", "主题", "基金"}
    fund_total = ctx.document.find_table(
        lambda h: bool(h) and h[0] == "总市值" and "总成本" in h and "收益率" in h,
    )
    if fund_total is not None:
        table = fund_total
        header = [_plain(cell) for cell in table.header]
        market_value_index = _find_header(header, "总市值")
        cost_index = _find_header(header, "总成本")
        if market_value_index is not None and cost_index is not None and table.rows:
            cells = table.rows[0][1]
            market_value = (
                _first_number(cells[market_value_index])
                if market_value_index < len(cells)
                else None
            )
            cost_value = _first_number(cells[cost_index]) if cost_index < len(cells) else None
            if market_value is not None:
                ctx.num_items_checked += _compare_document_value(
                    ctx.findings,
                    "FUND_TOTAL_MISMATCH",
                    "基金总市值",
                    market_value,
                    _category_sum(rows, fund_categories),
                    5e-2,
                )
            if cost_value is not None:
                ctx.num_items_checked += _compare_document_value(
                    ctx.findings,
                    "FUND_TOTAL_MISMATCH",
                    "基金总成本",
                    cost_value,
                    _category_cost_sum(rows, fund_categories),
                    5e-2,
                )

    fund_detail = ctx.document.find_table(
        lambda h: (
            bool(h)
            and h[0] == "基金"
            and "份额" in h
            and "净值" in h
            and "赎回份额" not in h
            and "对应净值" not in h
        ),
    )
    if fund_detail is not None:
        table = fund_detail
        header = [_plain(cell) for cell in table.header]
        shares_index = _find_header(header, "份额")
        nav_i = _find_header(header, "净值")
        market_value_index = _find_header(header, "市值")
        cost_index = _find_header(header, "成本")
        ledger_funds = [ledger_row for ledger_row in rows if ledger_row.category in fund_categories]
        if None not in (shares_index, nav_i, market_value_index, cost_index):
            for _, cells in table.rows:
                code, name = _extract_code(cells[0])
                if code is None:
                    continue
                code_text = str(code)
                matched = next(
                    (
                        ledger_row
                        for ledger_row in ledger_funds
                        if (ledger_row.instrument_id or "").endswith(code_text)
                        or (ledger_row.instrument_id or "") == code_text
                        or ledger_row.name == name
                    ),
                    None,
                )
                if matched is None:
                    _add_finding(
                        ctx.findings,
                        "FUND_ROW_MISSING",
                        FindingSeverity.ERROR,
                        f"账本缺少基金 {name}（{code}）",
                    )
                    continue
                indexes = (shares_index, nav_i, market_value_index, cost_index)
                if any(index is None or index >= len(cells) for index in indexes):
                    continue
                shares_value = (
                    _first_number(cells[shares_index]) if shares_index is not None else None
                )
                nav_value = _first_number(cells[nav_i]) if nav_i is not None else None
                market_value_variance = (
                    _first_number(cells[market_value_index])
                    if market_value_index is not None
                    else None
                )
                cost_value = _first_number(cells[cost_index]) if cost_index is not None else None
                if shares_value is not None and matched.quantity is not None:
                    ctx.num_items_checked += _compare_document_value(
                        ctx.findings,
                        "FUND_ROW_MISMATCH",
                        f"{name} 份额",
                        shares_value,
                        matched.quantity,
                        1e-2,
                    )
                if nav_value is not None and matched.price is not None:
                    ctx.num_items_checked += _compare_document_value(
                        ctx.findings,
                        "FUND_ROW_MISMATCH",
                        f"{name} 净值",
                        nav_value,
                        matched.price,
                        2e-4,
                    )
                if market_value_variance is not None:
                    ctx.num_items_checked += _compare_document_value(
                        ctx.findings,
                        "FUND_ROW_MISMATCH",
                        f"{name} 市值",
                        market_value_variance,
                        matched.market_value,
                        5e-2,
                    )
                if cost_value is not None:
                    ctx.num_items_checked += _compare_document_value(
                        ctx.findings,
                        "FUND_ROW_MISMATCH",
                        f"{name} 成本",
                        cost_value,
                        matched.cost,
                        5e-2,
                    )


def _check_ledger_document_snapshot(
    markdown: str,
    snapshot: LedgerSnapshot,
) -> ReconciliationReportView:
    """Compare allocation, gold and fund detail tables with a ledger snapshot."""
    return _check_ledger_document_snapshot_document(PortfolioDocument.parse(markdown), snapshot)


def _check_ledger_document_snapshot_document(
    document: PortfolioDocument,
    snapshot: LedgerSnapshot,
) -> ReconciliationReportView:
    findings: list[ReconcileFinding] = []
    document_date, _ = document.date_and_intraday()
    snapshot_data = snapshot.state
    if not isinstance(snapshot_data, LedgerSnapshotData):
        if document_date is None:
            _add_finding(findings, "NO_DOC_DATE", FindingSeverity.ERROR, "文档缺少可解析的数据日期")
            return presenter.render_reconciliation_report(
                findings, 0, document_date, None, "文档 ↔ 账本对账"
            )
        _add_finding(findings, "NO_SNAPSHOT", FindingSeverity.ERROR, "账本中没有快照")
        return presenter.render_reconciliation_report(
            findings, 0, document_date, None, "文档 ↔ 账本对账"
        )
    snapshot_date = snapshot_data.as_of
    if document_date is None:
        _add_finding(findings, "NO_DOC_DATE", FindingSeverity.ERROR, "文档缺少可解析的数据日期")
        return presenter.render_reconciliation_report(
            findings, 0, document_date, snapshot_date, "文档 ↔ 账本对账"
        )
    if document_date != snapshot_date:
        _add_finding(
            findings,
            "DATE_MISMATCH",
            FindingSeverity.ERROR,
            f"文档数据日期 {document_date} 与账本快照日期 {snapshot_date} 不一致",
        )
        return presenter.render_reconciliation_report(
            findings, 0, document_date, snapshot_date, "文档 ↔ 账本对账"
        )

    ctx = _ReconcileContext(
        document=document,
        snapshot=snapshot_data,
        document_date=document_date,
        positions=snapshot_data.positions,
        num_items_checked=0,
        findings=findings,
    )
    _check_allocation_table(ctx)
    _check_gold_table(ctx)
    _check_holdings_summary(ctx)
    _check_stock_detail(ctx)
    _check_update_log(ctx)
    _check_realized_pnl(ctx)
    _check_fund_tables(ctx)
    return presenter.render_reconciliation_report(
        findings, ctx.num_items_checked, document_date, snapshot_date, "文档 ↔ 账本对账"
    )


def check_ledger_document(
    markdown: str,
    as_of: Date | None = None,
    ledger_dir: Path | None = None,
) -> ReconciliationReportView:
    """Read the matching ledger snapshot and reconcile it with the document."""
    document = PortfolioDocument.parse(markdown)
    document_date, _ = document.date_and_intraday()
    target = as_of or document_date
    snapshot = ledger.get_snapshot(ledger_dir, target) if target else None
    if snapshot is None or not isinstance(snapshot.state, LedgerSnapshotData):
        snapshot = ledger.get_snapshot(ledger_dir)
    return _check_ledger_document_snapshot_document(document, snapshot)


# --------------------------------------------------------------------------- #
# document <-> market observations
# --------------------------------------------------------------------------- #
def check_market_observations(
    markdown: str,
    observations: list[MarketObservation],
) -> ReconciliationReportView:
    """Compare document market/stock/fund tables with supplied observations."""
    findings: list[ReconcileFinding] = []
    document = PortfolioDocument.parse(markdown)
    document_date, intraday = document.date_and_intraday()
    quotes = document.quotes()
    obs_list = list(observations)
    obs_dates = {obs.as_of for obs in obs_list}
    snapshot_date = next(iter(obs_dates)) if len(obs_dates) == 1 else None
    if not quotes:
        _add_finding(
            findings, "NO_MARKET_TABLE", FindingSeverity.ERROR, "未找到市场/股票/基金数值表"
        )
        return presenter.render_reconciliation_report(
            findings, 0, document_date, snapshot_date, "文档 ↔ 行情对账"
        )
    if document_date is None:
        _add_finding(findings, "NO_DOC_DATE", FindingSeverity.WARN, "文档缺少可解析的数据日期")
    mismatched_dates = sorted(
        observation_date
        for observation_date in obs_dates
        if document_date and observation_date != document_date
    )
    if mismatched_dates:
        mismatched_text = ", ".join(
            observation_date.isoformat() for observation_date in mismatched_dates
        )
        _add_finding(
            findings,
            "DATE_MISMATCH",
            FindingSeverity.ERROR,
            f"文档日期 {document_date} 与观测日期 {mismatched_text} 不一致",
        )
    num_items_checked = 0
    for quote in quotes:
        same_kind = [obs for obs in obs_list if obs.kind == quote.kind]
        matched: MarketObservation | None = None
        if quote.secid:
            quote_code = str(quote.secid)
            matched = next(
                (
                    obs
                    for obs in same_kind
                    if obs.instrument_id is not None
                    and obs.instrument_id != ""
                    and (
                        obs.instrument_id == quote_code
                        or obs.instrument_id.endswith(quote_code)
                        or quote_code.endswith(obs.instrument_id)
                    )
                ),
                None,
            )
        if matched is None:
            norm = _normalize_label(quote.label)
            matched = next((obs for obs in same_kind if _normalize_label(obs.label) == norm), None)
        if matched is None:
            _add_finding(
                findings,
                "MARKET_UNVERIFIED",
                FindingSeverity.WARN,
                f"{quote.kind}:{quote.label} 无外部观测值，未核实",
            )
            continue
        if document_date is not None and matched.as_of != document_date:
            continue
        doc_value = quote.value
        obs_value = matched.value
        tolerance = max(
            abs(obs_value) * matched.tolerance,
            5e-3,
        )
        num_items_checked += 1
        if abs(doc_value - obs_value) > tolerance + BOUNDARY_EPS:
            severity = FindingSeverity.WARN if intraday else FindingSeverity.ERROR
            suffix = "（文档为盘中数据，按盘中口径降级为警告）" if intraday else ""
            _add_finding(
                findings,
                "MARKET_VALUE_MISMATCH",
                severity,
                (
                    f"{quote.kind}:{quote.label} 文档 {format_significant(doc_value)} ≠ "
                    f"{matched.source} {format_significant(obs_value)}（{matched.as_of}）{suffix}"
                ),
            )
        if quote.change_ratio is not None and matched.change_ratio is not None:
            num_items_checked += 1
            change_diff = abs(quote.change_ratio - matched.change_ratio)
            if change_diff > matched.change_tolerance + BOUNDARY_EPS:
                _add_finding(
                    findings,
                    "MARKET_CHANGE_MISMATCH",
                    FindingSeverity.WARN,
                    (
                        f"{quote.kind}:{quote.label} 涨跌幅 文档 "
                        f"{format_signed_percent(quote.change_ratio)} ≠ "
                        f"{matched.source} {format_signed_percent(matched.change_ratio)}"
                        "（口径可能不同）"
                    ),
                )
    return presenter.render_reconciliation_report(
        findings, num_items_checked, document_date, snapshot_date, "文档 ↔ 行情对账"
    )

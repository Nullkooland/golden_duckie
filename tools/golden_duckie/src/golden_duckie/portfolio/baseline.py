"""Build a ledger baseline (opening facts + snapshot) from my_portfolio.md.

Used once when the ledger goes live (2027-01-01) or when rebuilding a baseline
from the latest close. Parses only structured document tables; no network calls
and no invented history.
"""

import hashlib
from datetime import date as Date
from pathlib import Path

from golden_duckie.core.errors import InvalidInputError
from golden_duckie.core.rounding import round_money
from golden_duckie.core.views import build_view
from golden_duckie.portfolio import ledger
from golden_duckie.portfolio.document import PortfolioDocument
from golden_duckie.portfolio.document import extract_document_code as _extract_code
from golden_duckie.portfolio.document import find_header as _find_header
from golden_duckie.portfolio.document import parse_first_number as _first_number
from golden_duckie.portfolio.document import plain_cell as _plain
from golden_duckie.portfolio.models import (
    LedgerBaseline,
    LedgerSnapshotPositionInput,
    LedgerTransactionInput,
    LedgerTransactionType,
)
from golden_duckie.portfolio.presenters import baseline as presenter
from golden_duckie.portfolio.presenters.responses import LedgerBaselineView

_WIDE_INDEX_KEYWORDS = ("沪深300", "红利低波")


def _parse_allocation_table(
    document: PortfolioDocument,
    as_of: Date,
    num_rows_snapshot: list[LedgerSnapshotPositionInput],
    transactions: list[LedgerTransactionInput],
    note: str,
) -> None:
    allocation = document.find_table(lambda h: "类别" in h and "市值" in h and "占比" in h)
    if allocation is not None:
        header = [_plain(cell) for cell in allocation.header]
        market_value_index = _find_header(header, "市值")
        if market_value_index is not None:
            for _, cells in allocation.rows:
                if len(cells) <= market_value_index:
                    continue
                label = _plain(cells[0])
                value = _first_number(cells[market_value_index])
                if value is None or value <= 0:
                    continue
                bucket = None
                if "应急金" in label:
                    bucket = "应急金"
                elif "弹药库" in label:
                    bucket = "弹药库"
                elif "在途" in label:
                    bucket = "在途"
                if bucket is None:
                    continue
                num_rows_snapshot.append(
                    LedgerSnapshotPositionInput(
                        category="现金",
                        name=bucket,
                        bucket=bucket,
                        market_value=float(value),
                        cost=float(value),
                        price_date=as_of,
                        price_source="document",
                    )
                )
                transactions.append(
                    LedgerTransactionInput(
                        date=as_of,
                        type=LedgerTransactionType.OPENING,
                        category="现金",
                        name=bucket,
                        bucket=bucket,
                        amount=float(value),
                        source="doc_backfill",
                        note=note,
                    )
                )


def _parse_gold_table(
    document: PortfolioDocument,
    as_of: Date,
    num_rows_snapshot: list[LedgerSnapshotPositionInput],
    transactions: list[LedgerTransactionInput],
    note: str,
) -> None:
    gold = document.find_table(lambda h: "持有/克" in h and "总市值" in h and "总成本" in h)
    if gold is not None and gold.rows:
        header = [_plain(cell) for cell in gold.header]
        quantity_index = _find_header(header, "持有/克")
        price_i = _find_header(header, "现价/克")
        market_value_index = _find_header(header, "总市值")
        cost_i = _find_header(header, "总成本")
        cells = gold.rows[0][1]
        if (
            quantity_index is not None
            and price_i is not None
            and market_value_index is not None
            and cost_i is not None
            and max(quantity_index, price_i, market_value_index, cost_i) < len(cells)
        ):
            quantity = _first_number(cells[quantity_index])
            price = _first_number(cells[price_i])
            market_value = _first_number(cells[market_value_index])
            cost = _first_number(cells[cost_i])
            if (
                quantity is not None
                and price is not None
                and market_value is not None
                and cost is not None
            ):
                unit_cost = cost / quantity if quantity else price
                num_rows_snapshot.append(
                    LedgerSnapshotPositionInput(
                        category="黄金",
                        name="黄金积存金",
                        instrument_id="118.SHAU",
                        quantity=float(quantity),
                        price=float(price),
                        market_value=float(market_value),
                        cost=float(cost),
                        price_date=as_of,
                        price_source="sge",
                    )
                )
                transactions.append(
                    LedgerTransactionInput(
                        date=as_of,
                        type=LedgerTransactionType.OPENING,
                        category="黄金",
                        name="黄金积存金",
                        instrument_id="118.SHAU",
                        quantity=float(quantity),
                        price=float(unit_cost),
                        total_cost=float(cost),
                        source="doc_backfill",
                        note=note,
                    )
                )


def _parse_fund_table(
    document: PortfolioDocument,
    as_of: Date,
    num_rows_snapshot: list[LedgerSnapshotPositionInput],
    transactions: list[LedgerTransactionInput],
    note: str,
) -> None:
    funds = document.find_table(
        lambda h: (
            bool(h)
            and h[0] == "基金"
            and "份额" in h
            and "净值" in h
            and "赎回份额" not in h
            and "对应净值" not in h
        ),
    )
    if funds is not None:
        header = [_plain(cell) for cell in funds.header]
        shares_i = _find_header(header, "份额")
        nav_i = _find_header(header, "净值")
        market_value_index = _find_header(header, "市值")
        cost_i = _find_header(header, "成本")
        if (
            shares_i is not None
            and nav_i is not None
            and market_value_index is not None
            and cost_i is not None
        ):
            for _, cells in funds.rows:
                if max(shares_i, nav_i, market_value_index, cost_i) >= len(cells):
                    continue
                code, name = _extract_code(cells[0])
                if code is None:
                    continue
                shares = _first_number(cells[shares_i])
                nav = _first_number(cells[nav_i])
                market_value = _first_number(cells[market_value_index])
                cost = _first_number(cells[cost_i])
                if shares is None or nav is None or market_value is None or cost is None:
                    continue
                category = (
                    "宽基" if any(keyword in name for keyword in _WIDE_INDEX_KEYWORDS) else "主题"
                )
                unit_cost = cost / shares if shares else nav
                num_rows_snapshot.append(
                    LedgerSnapshotPositionInput(
                        category=category,
                        name=name,
                        instrument_id=str(code),
                        quantity=float(shares),
                        price=float(nav),
                        market_value=float(market_value),
                        cost=float(cost),
                        price_date=as_of,
                        price_source="fund_nav",
                    )
                )
                transactions.append(
                    LedgerTransactionInput(
                        date=as_of,
                        type=LedgerTransactionType.OPENING,
                        category=category,
                        name=name,
                        instrument_id=str(code),
                        quantity=float(shares),
                        price=float(unit_cost),
                        total_cost=float(cost),
                        source="doc_backfill",
                        note=note,
                    )
                )


def _parse_holdings_table(
    document: PortfolioDocument,
    as_of: Date,
    num_rows_snapshot: list[LedgerSnapshotPositionInput],
    transactions: list[LedgerTransactionInput],
    note: str,
) -> None:
    holdings = document.find_table(
        lambda h: bool(h) and h[0] == "标的" and "持股" in h and "市值" in h
    )
    if holdings is not None:
        header = [_plain(cell) for cell in holdings.header]
        shares_i = _find_header(header, "持股")
        cost_i = _find_header(header, "成本")
        market_value_index = _find_header(header, "市值")
        if shares_i is not None and cost_i is not None and market_value_index is not None:
            for _, cells in holdings.rows:
                if max(shares_i, cost_i, market_value_index) >= len(cells):
                    continue
                code, name = _extract_code(cells[0])
                if code is None:
                    continue
                shares = _first_number(cells[shares_i])
                cost = _first_number(cells[cost_i])
                market_value = _first_number(cells[market_value_index])
                if shares is None or cost is None or market_value is None or shares <= 0:
                    continue
                price = market_value / shares
                unit_cost = cost / shares
                num_rows_snapshot.append(
                    LedgerSnapshotPositionInput(
                        category="个股",
                        name=name,
                        instrument_id=str(code),
                        quantity=float(shares),
                        price=float(price),
                        market_value=float(market_value),
                        cost=float(cost),
                        price_date=as_of,
                        price_source="document",
                    )
                )
                transactions.append(
                    LedgerTransactionInput(
                        date=as_of,
                        type=LedgerTransactionType.OPENING,
                        category="个股",
                        name=name,
                        instrument_id=str(code),
                        quantity=float(shares),
                        price=float(unit_cost),
                        total_cost=float(cost),
                        source="doc_backfill",
                        note=note,
                    )
                )


def _parse_realized_baseline(
    document: PortfolioDocument,
    as_of: Date,
    transactions: list[LedgerTransactionInput],
    note: str,
) -> float:
    realized_value = document.realized_pnl()
    realized = round_money(realized_value) if realized_value is not None else 0.0
    if realized != 0.0:
        transactions.append(
            LedgerTransactionInput(
                date=as_of,
                type=LedgerTransactionType.REALIZED_PNL,
                category="已实现盈亏",
                name="期初已实现盈亏",
                amount=realized,
                source="doc_backfill",
                note=f"{note} 前累计已实现盈亏",
            )
        )
    return realized


def _parse_inputs(
    markdown: str,
    as_of: Date,
) -> tuple[list[LedgerSnapshotPositionInput], list[LedgerTransactionInput], float]:
    """Extract snapshot rows, opening transactions and realized baseline from doc."""
    document = PortfolioDocument.parse(markdown)
    num_rows_snapshot: list[LedgerSnapshotPositionInput] = []
    transactions: list[LedgerTransactionInput] = []
    note = f"baseline {as_of.isoformat()}"
    _parse_allocation_table(document, as_of, num_rows_snapshot, transactions, note)
    _parse_gold_table(document, as_of, num_rows_snapshot, transactions, note)
    _parse_fund_table(document, as_of, num_rows_snapshot, transactions, note)
    _parse_holdings_table(document, as_of, num_rows_snapshot, transactions, note)
    realized = _parse_realized_baseline(document, as_of, transactions, note)
    return num_rows_snapshot, transactions, realized


def build_from_document(
    markdown: str,
    as_of: Date,
    snapshot_id: str | None = None,
    ledger_dir: Path | None = None,
) -> LedgerBaselineView:
    """Append opening baseline facts and the first snapshot parsed from the doc."""
    num_rows_snapshot, transactions, realized = _parse_inputs(markdown, as_of)
    if not num_rows_snapshot:
        raise InvalidInputError("no positions parsed from the document")
    resolved_snapshot_id = snapshot_id or f"{as_of.isoformat()}-baseline"
    document_hash = hashlib.sha256(markdown.encode("utf-8")).hexdigest()
    num_transactions_added = 0
    if transactions:
        txn_summary = ledger.append_transactions(transactions, ledger_dir)
        num_transactions_added = txn_summary.num_rows_added
    snapshot_summary = ledger.append_snapshot(
        resolved_snapshot_id,
        as_of,
        num_rows_snapshot,
        document_hash,
        ledger_dir,
    )
    total_mv = sum(
        (row.market_value if row.market_value is not None else 0.0 for row in num_rows_snapshot),
        0.0,
    )
    total_cost = sum(
        (row.cost if row.cost is not None else 0.0 for row in num_rows_snapshot),
        0.0,
    )
    total_mv = round_money(total_mv)
    total_cost = round_money(total_cost)
    result = LedgerBaseline(
        ok=True,
        snapshot_id=resolved_snapshot_id,
        as_of=as_of,
        num_transactions_added=num_transactions_added,
        num_rows_snapshot=snapshot_summary.num_rows_added,
        total_market_value=total_mv,
        total_cost=total_cost,
        realized_pnl=realized,
    )
    return build_view(
        LedgerBaselineView,
        result,
        markdown=presenter.render_ledger_baseline(result),
    )

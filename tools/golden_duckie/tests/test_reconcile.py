"""Document reconciliation: ledger snapshot and external market observations."""

from datetime import date as Date
from pathlib import Path

import pytest

from golden_duckie.core.types import MarketType, SecID
from golden_duckie.portfolio import ledger, reconcile
from golden_duckie.portfolio.market_fetch import _resolve_snapshot_secid
from golden_duckie.portfolio.models import (
    LedgerSnapshotPositionInput,
    MarketObservation,
    ObservationKind,
)
from golden_duckie.portfolio.reconcile.check import _check_ledger_document_snapshot

DOC = """---
update_date: "2026-12-16"
data_as_of: "2026-12-16 收盘"
---

### 市场状况

> 数据截至 2026-12-16 收盘。

| A 股 / 港股 | 收盘 | 涨跌 |
| --- | --- | --- |
| 上证指数 | `3,000.00` | `+1.00%` |
| 沪深300 | `4,000.00` | `-0.50%` |

### 持仓

### 资产配置

| 类别 | 市值 | 占比 | 目标 | 状态 |
| --- | --- | --- | --- | --- |
| 应急金 | `500.00` | `7.14%` | — | 合规 |
| 个股弹药库 | `300.00` | `4.29%` | — | — |
| 债券 | `0` | `0.00%` | — | — |
| 黄金 | `4,000.00` | `57.14%` | — | — |
| 基金（宽基 + 主题） | `1,200.00` | `17.14%` | — | — |
| 股票 | `1,000.00` | `14.29%` | — | — |
| 合计 | `7,000.00` | `100.00%` | — | — |

### 股票

| 标的 | 现价 | PE(TTM) | PB | 股息率 | 额度 | 角色 |
| --- | --- | --- | --- | --- | --- | --- |
| 江苏银行 `1.600919` | `10.00` | `6.0` | `0.8` | `4%` | `6%` | 稳健仓 |

### 黄金

| 持有/克 | 现价/克 | 成本/克 | 总市值 | 总成本 | 收益 | 收益率 |
| --- | --- | --- | --- | --- | --- | --- |
| `10` | `400.00` | `450.00` | `4,000.00` | `4,500.00` | `-500.00` | `-11.11%` |

### 基金

| 总市值 | 总成本 | 收益 | 收益率 |
| --- | --- | --- | --- |
| `1,200.00` | `1,300.00` | `-100.00` | `-7.69%` |

| 基金 | 份额 | 净值 | 市值 | 成本 | 收益 | 收益率 |
| --- | --- | --- | --- | --- | --- | --- |
| 沪深300 `150.000961` | `1,000.00` | `1.20` | `1,200.00` | `1,300.00` | `-100.00` | `-7.69%` |
"""


def _write_snapshot(tmp_path: Path) -> None:
    ledger.append_snapshot(
        "2026-12-16",
        Date(2026, 12, 16),
        [
            LedgerSnapshotPositionInput(
                category="黄金",
                name="黄金积存金",
                instrument_id="118.SHAU",
                quantity=10.0,
                price=400.0,
                cost=4500.0,
                price_source="sge",
            ),
            LedgerSnapshotPositionInput(
                category="宽基",
                name="沪深300",
                instrument_id="150.000961",
                quantity=1000.0,
                price=1.2,
                cost=1300.0,
                price_source="fund_nav",
            ),
            LedgerSnapshotPositionInput(
                category="个股",
                name="江苏银行",
                instrument_id="1.600919",
                quantity=100.0,
                price=10.0,
                cost=900.0,
                price_source="tencent",
            ),
            LedgerSnapshotPositionInput(
                category="现金",
                name="应急金",
                bucket="应急金",
                market_value=500.0,
                cost=500.0,
                price_source="document",
            ),
            LedgerSnapshotPositionInput(
                category="现金",
                name="个股弹药库",
                bucket="弹药库",
                market_value=300.0,
                cost=300.0,
                price_source="document",
            ),
        ],
        ledger_dir=tmp_path,
    )


def test_document_ledger_reconcile_passes(tmp_path: Path) -> None:
    _write_snapshot(tmp_path)
    snapshot = ledger.get_snapshot(tmp_path)
    result = _check_ledger_document_snapshot(DOC, snapshot)
    assert result.checks_passed is True
    assert result.num_items_checked > 0
    assert result.findings == []


def test_document_ledger_detects_gold_mismatch(tmp_path: Path) -> None:
    _write_snapshot(tmp_path)
    snapshot = ledger.get_snapshot(tmp_path)
    bad = DOC.replace("| `4,000.00` | `4,500.00` |", "| `4,100.00` | `4,500.00` |")
    result = _check_ledger_document_snapshot(bad, snapshot)
    codes = {finding.finding_code for finding in result.findings}
    assert result.checks_passed is False
    assert "GOLD_VALUE_MISMATCH" in codes


def test_document_ledger_detects_date_mismatch(tmp_path: Path) -> None:
    _write_snapshot(tmp_path)
    snapshot = ledger.get_snapshot(tmp_path)
    bad = DOC.replace('data_as_of: "2026-12-16 收盘"', 'data_as_of: "2026-12-17 收盘"')
    result = _check_ledger_document_snapshot(bad, snapshot)
    assert result.checks_passed is False
    assert {finding.finding_code for finding in result.findings} == {"DATE_MISMATCH"}


def test_market_reconcile_passes_with_matching_observations() -> None:
    observations = [
        MarketObservation(
            label="上证指数",
            value=3000.0,
            change_ratio=1e-2,
            as_of=Date(2026, 12, 16),
            source="sina",
        ),
        MarketObservation(
            label="沪深300",
            value=4000.0,
            change_ratio=-5e-3,
            as_of=Date(2026, 12, 16),
            source="sina",
        ),
        MarketObservation(
            label="江苏银行",
            kind=ObservationKind.STOCK,
            instrument_id="1.600919",
            value=10.0,
            as_of=Date(2026, 12, 16),
            source="sina",
        ),
        MarketObservation(
            label="沪深300",
            kind=ObservationKind.FUND,
            instrument_id="150.000961",
            value=1.2,
            as_of=Date(2026, 12, 16),
            source="fund",
        ),
    ]
    result = reconcile.check_market_observations(DOC, observations)
    assert result.checks_passed is True
    assert result.findings == []


def test_market_reconcile_detects_value_and_date_mismatch() -> None:
    observations = [
        MarketObservation(
            label="上证指数",
            value=3100.0,
            change_ratio=1e-2,
            as_of=Date(2026, 12, 16),
            source="sina",
        ),
        MarketObservation(
            label="沪深300",
            value=4000.0,
            change_ratio=-5e-3,
            as_of=Date(2026, 12, 17),
            source="sina",
        ),
    ]
    result = reconcile.check_market_observations(DOC, observations)
    codes = {finding.finding_code for finding in result.findings}
    assert result.checks_passed is False
    assert "MARKET_VALUE_MISMATCH" in codes
    assert "DATE_MISMATCH" in codes
    assert "MARKET_UNVERIFIED" in codes


def test_market_reconcile_intraday_downgrades_value_mismatch() -> None:
    intraday = DOC.replace('data_as_of: "2026-12-16 收盘"', 'data_as_of: "2026-12-16 午间"')
    observations = [
        MarketObservation(
            label="上证指数",
            value=3050.0,
            change_ratio=1e-2,
            as_of=Date(2026, 12, 16),
            source="sina",
        ),
        MarketObservation(
            label="沪深300",
            value=4000.0,
            change_ratio=-5e-3,
            as_of=Date(2026, 12, 16),
            source="sina",
        ),
    ]
    result = reconcile.check_market_observations(intraday, observations)
    value_findings = [
        finding for finding in result.findings if finding.finding_code == "MARKET_VALUE_MISMATCH"
    ]
    assert value_findings
    assert all(finding.severity == "warn" for finding in value_findings)


def test_market_fetch_reuses_snapshot_registry() -> None:
    assert _resolve_snapshot_secid("上证指数") == SecID(MarketType.SH, "000001")
    assert _resolve_snapshot_secid("上海金 Au99.99") == SecID(MarketType.SGE, "SHAU")
    assert _resolve_snapshot_secid("恒生科技") == SecID(MarketType.HK_INDEX, "HSTECH")
    assert _resolve_snapshot_secid("布伦特") == SecID(MarketType.ICE, "B00Y")
    assert _resolve_snapshot_secid("美元指数（仅参考）") == SecID(MarketType.GLOBAL_INDEX, "UDI")
    assert _resolve_snapshot_secid("不存在的标的") is None


DUP_DOC = """---
data_as_of: "2026-12-16 收盘"
---

| A 股 / 港股 | 收盘 | 涨跌 |
| --- | --- | --- |
| 上证指数 | `3,000.00` | `+1.00%` |
| 上证指数 | `3,000.00` | `+1.00%` |
"""


def test_market_fetch_dedupes_identical_series(monkeypatch: pytest.MonkeyPatch) -> None:
    import asyncio

    from golden_duckie.portfolio import market_fetch

    calls: list[tuple[market_fetch._FetchKind, SecID]] = []

    async def fake_fetch_key(
        key: market_fetch._FetchKey, _as_of: Date
    ) -> market_fetch._FetchOutcome:
        calls.append((key.kind, key.target))
        return market_fetch._FetchOutcome(
            found=market_fetch._FetchedValue(value=3000.0, change_ratio=1e-2, source="test")
        )

    monkeypatch.setattr(market_fetch, "_fetch_key", fake_fetch_key)
    observations: list[MarketObservation] = []
    unresolved: list[str] = []
    asyncio.run(market_fetch._fetch_into(DUP_DOC, Date(2026, 12, 16), observations, unresolved))
    assert calls == [("kline", SecID(MarketType.SH, "000001"))]
    assert len(observations) == 2
    assert unresolved == []


def test_market_fetch_isolates_domain_failure_without_retrying(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import asyncio

    from golden_duckie.core.errors import SourceUnavailableError
    from golden_duckie.portfolio import market_fetch

    num_attempts = 0

    async def failing(_secid: SecID, _as_of: Date) -> market_fetch._FetchedValue:
        nonlocal num_attempts
        num_attempts += 1
        raise SourceUnavailableError("upstream unavailable")

    monkeypatch.setattr(market_fetch, "_fetch_kline_value", failing)
    outcome = asyncio.run(
        market_fetch._fetch_key(
            market_fetch._FetchKey(market_fetch._FetchKind.KLINE, SecID(MarketType.SH, "000001")),
            Date(2026, 12, 16),
        )
    )
    assert num_attempts == 1
    assert outcome.found is None
    assert outcome.error == "upstream unavailable"


def test_market_fetch_propagates_programming_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    import asyncio

    from golden_duckie.portfolio import market_fetch

    async def broken(_secid: SecID, _as_of: Date) -> market_fetch._FetchedValue:
        raise RuntimeError("bug")

    monkeypatch.setattr(market_fetch, "_fetch_kline_value", broken)
    with pytest.raises(RuntimeError, match="bug"):
        asyncio.run(
            market_fetch._fetch_key(
                market_fetch._FetchKey(
                    market_fetch._FetchKind.KLINE, SecID(MarketType.SH, "000001")
                ),
                Date(2026, 12, 16),
            )
        )


def test_market_fetch_labels_missing_history_source() -> None:
    from golden_duckie.portfolio import market_fetch

    error = RuntimeError("no K-line source can serve '157.alspot1' (157.alspot1): east_money...")
    assert market_fetch._short_error(error) == "无可用历史日线源（数据源暂不可用或仅有当日价）"


def test_cli_reconcile_market_json(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    import json

    from golden_duckie import cli

    document_path = tmp_path / "doc.md"
    document_path.write_text(DOC, encoding="utf-8")
    observations_path = tmp_path / "obs.json"
    observations_path.write_text(
        json.dumps(
            [
                {
                    "label": "上证指数",
                    "value": 3000.0,
                    "change_ratio": 1e-2,
                    "as_of": "2026-12-16",
                    "source": "sina",
                }
            ]
        ),
        encoding="utf-8",
    )
    code = cli.main(
        [
            "portfolio-check-market-observations",
            "--doc",
            str(document_path),
            "--file",
            str(observations_path),
            "--json",
        ]
    )
    payload = json.loads(capsys.readouterr().out)
    assert code == 1
    assert payload["checks_passed"] is False
    assert "findings" in payload
    assert payload["unresolved"] == []
    assert "markdown" not in payload

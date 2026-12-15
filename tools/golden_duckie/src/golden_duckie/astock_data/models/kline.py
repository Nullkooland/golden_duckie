"""Generated model submodule."""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date as Date
from datetime import datetime as DateTime
from pathlib import Path

from golden_duckie.core.parse import parse_bar_timestamp, parse_float
from golden_duckie.core.types import Adjust, BarTimestamp, Period, SecID


@dataclass(frozen=True, slots=True)
class SGEBar:
    """One official SGE daily bar. 元/g for Au and Pt, 元/kg for Ag."""

    date: Date
    open: float | None
    high: float | None
    low: float | None
    close: float | None


@dataclass(frozen=True, slots=True)
class KlineBar:
    """One K-line OHLCV bar."""

    timestamp: BarTimestamp
    open: float | None
    high: float | None
    low: float | None
    close: float | None
    volume: int | float | None
    amount: float | None
    amplitude: float | None
    change_ratio: float | None
    change: float | None
    turnover_rate: float | None
    settlement: float | None = None

    @classmethod
    def from_mapping(cls, row: Mapping[str, object]) -> KlineBar | None:
        """Build one bar from a stored or columnar row mapping."""
        raw_timestamp = row.get("timestamp")
        if raw_timestamp is None:
            return None
        volume_value = row.get("volume")
        return cls(
            timestamp=parse_bar_timestamp(raw_timestamp),
            open=parse_float(row.get("open")),
            high=parse_float(row.get("high")),
            low=parse_float(row.get("low")),
            close=parse_float(row.get("close")),
            volume=int(volume_value) if isinstance(volume_value, int | float) else None,
            amount=parse_float(row.get("amount")),
            amplitude=parse_float(row.get("amplitude")),
            change_ratio=parse_float(row.get("change_ratio")),
            change=parse_float(row.get("change")),
            turnover_rate=parse_float(row.get("turnover_rate")),
            settlement=parse_float(row.get("settlement")),
        )


@dataclass(frozen=True, slots=True)
class KlineStorageMetadata:
    """Storage paging metadata attached to a locally loaded KlineSeries."""

    num_rows_total: int
    offset: int


@dataclass(frozen=True)
class KlineSeries:
    """Historical K-line series returned internally as typed bar rows."""

    ok: bool
    secid: SecID
    name: str | None
    period: Period
    adjust: Adjust
    num_bars: int
    source: str
    estimated_amount: bool
    has_more: bool
    bars: list[KlineBar]
    metadata: KlineStorageMetadata | None = None


@dataclass(frozen=True)
class KlineSyncReport:
    ok: bool
    source: str
    num_bars_requested: int
    num_bars_fetched: int
    estimated_amount: bool
    secid: SecID
    name: str
    period: Period
    adjust: Adjust
    path: Path
    num_rows: int
    num_rows_added: int
    first_timestamp: BarTimestamp | None
    last_timestamp: BarTimestamp | None
    note: str = ""


@dataclass(frozen=True, slots=True)
class KlineStorageSummary:
    """Outcome of one ``sync_dataset`` call."""

    secid: SecID
    name: str
    period: Period
    adjust: Adjust
    path: Path
    num_rows: int
    num_rows_added: int
    first_timestamp: BarTimestamp | None
    last_timestamp: BarTimestamp | None


@dataclass(frozen=True, slots=True)
class DatasetStats:
    """Metadata for one stored Parquet dataset."""

    secid: SecID
    name: str | None
    period: Period
    adjust: Adjust
    path: Path
    num_rows: int
    first_timestamp: BarTimestamp | None
    last_timestamp: BarTimestamp | None
    size_kb: float | None = None
    updated_at: DateTime | None = None


@dataclass(frozen=True)
class LocalData:
    ok: bool
    data_dir: Path
    num_datasets: int
    datasets: list[DatasetStats]

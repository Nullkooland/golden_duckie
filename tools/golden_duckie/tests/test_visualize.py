"""Regression tests for offline interactive chart rendering."""

import math
from datetime import date, timedelta
from pathlib import Path

import polars as pl
import pytest

from golden_duckie.core.types import Adjust, MarketType, Period, SecID
from golden_duckie.workflows import visualize


def _frame(*, rows: int = 300, name: str = "测试指数", volume: float = 1000.0) -> pl.DataFrame:
    timestamps = pl.date_range(
        date(2024, 1, 1),
        date(2024, 1, 1) + timedelta(days=rows - 1),
        interval="1d",
        eager=True,
    )
    closes = [100.0 + index * 0.1 + math.sin(index / 7) * 2 for index in range(rows)]
    return pl.DataFrame(
        {
            "timestamp": timestamps,
            "name": [name] * rows,
            "open": [value - 0.5 for value in closes],
            "high": [value + 1.0 for value in closes],
            "low": [value - 1.0 for value in closes],
            "close": closes,
            "change_ratio": [
                (closes[index] / closes[index - 1] - 1) * 100 if index else 0.0
                for index in range(rows)
            ],
            "volume": [volume + index if volume else 0.0 for index in range(rows)],
        }
    )


def test_render_chart_writes_self_contained_page(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    frame = _frame()
    monkeypatch.setattr(visualize, "load_local_frame", lambda *args, **kwargs: frame)
    output = tmp_path / "chart.html"
    result = visualize.render_chart(
        SecID(MarketType.SH, "000001"),
        output=output,
        tail=120,
        width=1000,
        height=800,
    )
    assert output.exists()
    html = output.read_text(encoding="utf-8")
    assert "@@" not in html
    assert 'id="pane-price"' in html
    assert 'id="pane-volume"' in html
    assert 'id="pane-macd"' in html
    assert "lightweight-charts" in html.lower()
    assert "candle-up" in html
    assert result.num_bars == 120
    assert result.num_panels == 3
    assert result.volume is True
    assert result.macd is True
    assert result.first_timestamp < result.last_timestamp
    assert isinstance(result.first_timestamp, date)


def test_render_chart_omits_optional_panes_and_escapes_title(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    frame = _frame(name="<测试&指数>")
    monkeypatch.setattr(visualize, "load_local_frame", lambda *args, **kwargs: frame)
    output = tmp_path / "single.html"
    result = visualize.render_chart(
        SecID(MarketType.SH, "000001"),
        tail=10,
        show_volume=False,
        show_macd=False,
        width=640,
        height=400,
        dark=False,
        output=output,
    )
    html = output.read_text(encoding="utf-8")
    assert 'id="pane-price"' in html
    assert 'id="pane-volume"' not in html
    assert 'id="pane-macd"' not in html
    assert "&lt;测试&amp;指数&gt;" in html
    assert result.num_bars == 10
    assert result.num_panels == 1
    assert result.volume is False
    assert result.macd is False


def test_render_chart_disables_empty_volume_pane(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    frame = _frame(volume=0.0)
    monkeypatch.setattr(visualize, "load_local_frame", lambda *args, **kwargs: frame)
    output = tmp_path / "no-volume.html"
    result = visualize.render_chart(
        SecID(MarketType.SH, "000001"),
        tail=30,
        show_volume=True,
        show_macd=True,
        output=output,
    )
    html = output.read_text(encoding="utf-8")
    assert 'id="pane-price"' in html
    assert 'id="pane-macd"' in html
    assert 'id="pane-volume"' not in html
    assert result.volume is False
    assert result.macd is True
    assert result.num_panels == 2


def test_render_chart_rejects_too_few_bars(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(visualize, "load_local_frame", lambda *args, **kwargs: _frame())
    output = tmp_path / "too-short.html"
    with pytest.raises(ValueError, match="not enough bars"):
        visualize.render_chart(
            SecID(MarketType.SH, "000001"),
            period=Period.DAILY,
            adjust=Adjust.FORWARD,
            tail=1,
            output=output,
        )
    assert not output.exists()

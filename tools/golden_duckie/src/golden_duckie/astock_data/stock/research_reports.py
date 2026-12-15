"""Per-stock analyst aggregation: research reports (storage TTL + EastMoney) and consensus."""

import asyncio
import logging
from datetime import timedelta as TimeDelta

from golden_duckie.astock_data.limits import SNAPSHOT_CACHE_TTL_SECONDS
from golden_duckie.astock_data.models import ConsensusForecast, ResearchReport
from golden_duckie.astock_data.sources import east_money, ths
from golden_duckie.astock_data.storage.stock import research_reports as report_storage
from golden_duckie.astock_data.storage.stock.models import StockDataset
from golden_duckie.core.parse import get_date_cn, get_now_cn
from golden_duckie.core.types import SecID

log = logging.getLogger(__name__)


async def get_reports(
    secid: SecID,
    limit: int = 20,
    days: int = 0,
    *,
    force_refresh: bool = False,
) -> ResearchReport:
    """Get research reports from fresh per-stock storage or EastMoney."""
    ttl_seconds = SNAPSHOT_CACHE_TTL_SECONDS
    if ttl_seconds > 0 and not force_refresh:
        entries = await asyncio.to_thread(report_storage.list_reports, secid)
        entry = next(
            (item for item in entries if item.dataset is StockDataset.RESEARCH_REPORTS),
            None,
        )
        if entry is not None:
            age = (get_now_cn() - entry.updated_at).total_seconds()
            if age <= ttl_seconds:
                today = get_date_cn()
                start_date = today - TimeDelta(days=days) if days > 0 else None
                stored = await asyncio.to_thread(
                    report_storage.load_reports,
                    secid,
                    start_date=start_date,
                    end_date=today,
                )
                hits = await asyncio.to_thread(report_storage.load_num_reports_all, secid)
                complete = hits is not None and len(stored) >= hits
                if stored and (len(stored) >= limit or complete or days > 0):
                    shown = stored[:limit]
                    return ResearchReport(
                        ok=True,
                        secid=secid,
                        name=entry.name,
                        num_days=None if days == 0 else days,
                        num_reports_all=hits,
                        num_reports=len(shown),
                        reports=shown,
                        has_more=(hits is not None and hits > len(shown))
                        or len(stored) > len(shown),
                    )
    result = await east_money.fetch_research_reports(secid, limit, days)
    if ttl_seconds > 0:
        await asyncio.to_thread(
            report_storage.store_reports,
            secid,
            result.reports,
            name=result.name,
            source=east_money.SOURCE_KEY,
            num_reports_all=result.num_reports_all,
        )
    return result


async def get_consensus_forecast(secid: SecID) -> ConsensusForecast:
    """Institutional consensus EPS/net-profit forecasts by fiscal year."""
    return await ths.fetch_eps_forecast(secid)


__all__ = ["get_consensus_forecast", "get_reports"]

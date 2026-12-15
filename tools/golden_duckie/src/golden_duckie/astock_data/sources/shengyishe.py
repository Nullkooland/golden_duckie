"""生意社 (100ppi) commodity benchmark price series.

The ``/graph/cindex.php?f=graph_ppid_ave&ppid=<id>`` chart behind each
``/rawmex/detail-<id>.html`` page embeds roughly the last three months of
daily benchmark prices as packed JavaScript. The chart request goes through the shared
core.http get_text wrapper so default browser headers, retries and the request
deadline are applied uniformly with the provider Referer.
"""

from __future__ import annotations

import re
from datetime import date as Date

from golden_duckie.astock_data.models import CommodityKey, CommodityPoint
from golden_duckie.core.errors import SourcePayloadError
from golden_duckie.core.http import get_text
from golden_duckie.core.parse import parse_float

SOURCE_KEY: str = "shengyishe"
SOURCE_NAME: str = "生意社"
SOURCE_LABEL: str = f"{SOURCE_NAME}（100ppi 基准价）"
SERIES_NOTE: str = (
    "生意社基准价日度序列；图表接口仅返回约 3 个月（92 个自然日），不足 120 天；"
    "部分品种（磷矿石、复合肥、氧化铝等）不在生意社基准价监测表内。"
)
PRODUCT_IDS: dict[CommodityKey, int] = {
    CommodityKey.SULFUR: 427,
    CommodityKey.UREA: 89,
    CommodityKey.MAP: 785,
    CommodityKey.DAP: 1762,
    CommodityKey.THERMAL_COAL: 369,
    CommodityKey.COKING_COAL: 1121,
    CommodityKey.HOG: 936,
    CommodityKey.CORN: 274,
    CommodityKey.SOYMEAL: 312,
    CommodityKey.COPPER: 524,
    CommodityKey.ALUMINUM: 482,
    CommodityKey.ZINC: 431,
    CommodityKey.GERMANIUM: 1771,
    CommodityKey.STYRENE: 168,
    CommodityKey.ETHYLENE_GLYCOL: 222,
    CommodityKey.PROPYLENE: 505,
    CommodityKey.METHANOL: 817,
    CommodityKey.YELLOW_PHOSPHORUS: 708,
    CommodityKey.PHOSPHORIC_ACID: 709,
    CommodityKey.LDPE: 334,
    CommodityKey.HDPE: 295,
    CommodityKey.LLDPE: 435,
    CommodityKey.PP_RAWN: 718,
    CommodityKey.PP_FIBER: 1311,
}
_CHART_URL: str = "https://www.100ppi.com/graph/cindex.php"
_REFERER: str = "https://www.100ppi.com/rawmex/"
_PACKED_PATTERN = re.compile(
    r"eval\(function\(p,a,c,k,e,d\)\{.*?\}\('(.*?)',(\d+),(\d+),'(.*?)'\.split\('\|'\)",
    re.S,
)


def _unpack_packed_js(text: str) -> str:
    match = _PACKED_PATTERN.search(text)
    if match is None:
        raise SourcePayloadError("100ppi chart did not contain the expected packed payload.")
    payload = match.group(1)
    base_raw = match.group(2)
    words_raw = match.group(4)
    if (
        not isinstance(payload, str)
        or not isinstance(base_raw, str)
        or not isinstance(words_raw, str)
    ):
        raise SourcePayloadError("100ppi chart packed payload is incomplete.")
    base = int(base_raw)
    words = words_raw.split("|")

    def token_value(token: str) -> int:
        value = 0
        for char in token:
            if "0" <= char <= "9":
                digit = ord(char) - 48
            elif "a" <= char <= "z":
                digit = ord(char) - 97 + 10
            else:
                digit = ord(char) - 65 + 36
            value = value * base + digit
        return value

    def replace_token(token_match: re.Match[str]) -> str:
        token = token_match.group(0)
        index = token_value(token)
        if 0 <= index < len(words):
            word = words[index]
            if word:
                return word
        return token

    return re.sub(r"[0-9A-Za-z]+", replace_token, payload)


async def fetch_points(commodity: CommodityKey) -> tuple[list[CommodityPoint], str | None]:
    """Fetch the daily benchmark series for one commodity key."""
    ppid = PRODUCT_IDS[CommodityKey(commodity)]
    text = await get_text(
        _CHART_URL,
        referer=_REFERER,
        params={"f": "graph_ppid_ave", "ppid": str(ppid)},
    )
    unpacked = _unpack_packed_js(text)
    axis = re.search(r"xAxis:\{[^}]*data:\[([^\]]*)\]", unpacked)
    series = re.search(r"series:\[\{.*?data:\[([^\]]*)\]", unpacked, re.S)
    if axis is None or series is None:
        raise SourcePayloadError(f"commodity benchmark chart for {commodity} has no series data.")
    dates = re.findall(r"(\d{4}-\d{2}-\d{2})", axis.group(1))
    raw_values = [item.strip() for item in series.group(1).split(",")]
    title_match = re.search(r"subtext:'([^']*)'", unpacked)
    title = str(title_match.group(1)) if title_match is not None else None
    points: list[CommodityPoint] = []
    for raw_date, raw_value in zip(dates, raw_values, strict=False):
        price = parse_float(raw_value)
        if price is None or price <= 0:
            continue
        try:
            day = Date.fromisoformat(raw_date)
        except ValueError:
            continue
        points.append(CommodityPoint(date=day, price=round(price, 2)))
    if not points:
        raise SourcePayloadError(f"commodity benchmark chart for {commodity} has no usable points.")
    return points, title


__all__ = [
    "PRODUCT_IDS",
    "SERIES_NOTE",
    "SOURCE_KEY",
    "SOURCE_LABEL",
    "SOURCE_NAME",
    "fetch_points",
]

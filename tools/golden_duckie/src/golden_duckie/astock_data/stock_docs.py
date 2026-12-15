"""Read stock-pool document frontmatter tags as exact research flags.

Stock docs live under ``research/stocks/<industry>/<company>.md`` with YAML
frontmatter carrying ``metadata.secid`` and ``metadata.tags``. The research
pool is small, so :class:`CompanyType` is curated for the companies currently
maintained in the pool; the folder and tags map each stock to one company type.
The type drives quality-screen and financial-review conventions (for example
cyclical ROE windows and financial-institution statement checks).
"""

from pathlib import Path

from golden_duckie.astock_data.identifiers import parse_secid as _parse_market_secid
from golden_duckie.astock_data.models import CompanyType
from golden_duckie.core.errors import InvalidInputError
from golden_duckie.core.markdown import extract_front_matter, parse_front_matter_fields
from golden_duckie.core.types import MarketType, SecID

_CYCLICAL_TAG = "周期"
_FINANCIAL_INSTITUTION_TAGS: frozenset[str] = frozenset(["银行", "保险", "证券"])
_TAG_COMPANY_TYPES: dict[str, CompanyType] = {
    "科技": CompanyType.TECHNOLOGY,
    "半导体": CompanyType.TECHNOLOGY,
    "通信": CompanyType.TELECOM,
    "新能源": CompanyType.NEW_ENERGY,
    "家电": CompanyType.CONSUMER,
    "食品": CompanyType.CONSUMER,
    "水电": CompanyType.UTILITY,
}
_FOLDER_COMPANY_TYPES: dict[str, CompanyType] = {
    "化工": CompanyType.CYCLICAL,
    "有色": CompanyType.CYCLICAL,
    "海运": CompanyType.CYCLICAL,
    "生猪": CompanyType.CYCLICAL,
    "石油": CompanyType.CYCLICAL,
    "半导体": CompanyType.TECHNOLOGY,
    "科技": CompanyType.TECHNOLOGY,
    "通信": CompanyType.TELECOM,
    "银行": CompanyType.FINANCIAL,
    "家电": CompanyType.CONSUMER,
    "食品": CompanyType.CONSUMER,
    "水电": CompanyType.UTILITY,
    "新能源": CompanyType.NEW_ENERGY,
}
_DEFAULT_ROOT = Path("research/stocks")
_AH_TAG = "A+H"


def _unquote(value: str) -> str:
    stripped = value.strip()
    if len(stripped) >= 2 and stripped[0] == stripped[-1] and stripped[0] in {'"', "'"}:
        return stripped[1:-1]
    return stripped


def _parse_frontmatter(text: str) -> str | None:
    return extract_front_matter(text)


def _parse_tags(text: str) -> list[str]:
    fields = parse_front_matter_fields(text)
    raw = fields.get("tags")
    if raw is None:
        return []
    stripped = raw.strip()
    if stripped.startswith("[") and stripped.endswith("]"):
        stripped = stripped[1:-1]
    return [_unquote(item) for item in stripped.split(",") if item.strip()]


def parse_doc_secid(text: str) -> SecID | None:
    value = parse_front_matter_fields(text).get("secid")
    if value is None or value == "":
        return None
    try:
        return _parse_market_secid(_unquote(value))
    except InvalidInputError:
        return None


def parse_hk_secid(text: str) -> SecID | None:
    """Parse the optional A+H H-share secid from frontmatter (116.xxxxx)."""
    value = parse_front_matter_fields(text).get("hk_secid")
    if value is None or value == "":
        return None
    cleaned = _unquote(value)
    if not cleaned:
        return None
    try:
        secid = _parse_market_secid(cleaned)
    except InvalidInputError:
        return None
    return secid if secid.market is MarketType.HK_STOCK else None


def check_ah_listing(text: str) -> bool:
    """Whether the stock doc declares the A+H research tag."""
    return _AH_TAG in _parse_tags(text)


def find_doc(secid: SecID, root: Path | None = None) -> Path | None:
    base = root or _DEFAULT_ROOT
    if not base.exists():
        return None
    for path in sorted(base.rglob("*.md")):
        try:
            text = path.read_text(encoding="utf-8")
        except OSError:
            continue
        if parse_doc_secid(text) == secid:
            return path
    return None


def _find_doc_by_hk_secid(hk_secid: SecID, root: Path | None = None) -> Path | None:
    """Find the A-share stock doc whose frontmatter hk_secid matches."""
    base = root or _DEFAULT_ROOT
    if not base.exists():
        return None
    for path in sorted(base.rglob("*.md")):
        try:
            text = path.read_text(encoding="utf-8")
        except OSError:
            continue
        if parse_hk_secid(text) == hk_secid:
            return path
    return None


def get_company_type(secid: SecID, root: Path | None = None) -> CompanyType | None:
    """Resolve the curated company type from tags and stock-doc folder."""
    base = root or _DEFAULT_ROOT
    doc = find_doc(secid, base)
    if doc is None:
        return None
    try:
        text = doc.read_text(encoding="utf-8")
    except OSError:
        return None
    tags = _parse_tags(text)
    if any(tag in _FINANCIAL_INSTITUTION_TAGS for tag in tags):
        return CompanyType.FINANCIAL
    if _CYCLICAL_TAG in tags:
        return CompanyType.CYCLICAL
    for tag in tags:
        mapped = _TAG_COMPANY_TYPES.get(tag)
        if mapped is not None:
            return mapped
    folder = doc.parent.name if doc.parent != base else None
    return _FOLDER_COMPANY_TYPES.get(folder) if folder is not None else None

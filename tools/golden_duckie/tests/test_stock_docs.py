"""Stock doc frontmatter tags as the curated company type."""

from pathlib import Path

from golden_duckie.astock_data import stock_docs
from golden_duckie.astock_data.models import CompanyType
from golden_duckie.core.types import MarketType, SecID

DOC = """---
name: 南山铝业
description: 南山铝业投资分析
metadata:
  secid: "1.600219"
  shortname: "南铝"
  tags: ["有色金属", "铝", "高股息", "电解铝", "周期"]
  update_date: "2026-12-21"
---

# 南山铝业（1.600219）
"""

CONSUMER_DOC = """---
name: 海尔智家
metadata:
  secid: "1.600690"
  tags: ["家电", "白色家电"]
---

# 海尔智家
"""

BANK_DOC = """---
name: 江苏银行
metadata:
  secid: "1.600919"
  tags: ["银行"]
---

# 江苏银行
"""

INSURER_DOC = """---
name: 中国平安
metadata:
  secid: "1.601318"
  tags: ["保险", "综合金融"]
---

# 中国平安
"""

SECURITIES_DOC = """---
name: 中信证券
metadata:
  secid: "1.600030"
  tags: ["非银金融", "证券"]
---

# 中信证券
"""

TECH_DOC = """---
name: 拓维信息
metadata:
  secid: "0.002261"
  tags: ["科技", "华为链", "昇腾", "AI"]
---

# 拓维信息
"""

FALLBACK_DOC = """---
name: 西部矿业
metadata:
  secid: "1.601168"
  tags: ["有色金属", "铜", "矿业"]
---

# 西部矿业
"""

NO_TAGS_DOC = """---
name: 无标签
metadata:
  secid: "1.600000"
---

body
"""

AH_DOC = """---
name: 中国移动
metadata:
  secid: "1.600941"
  hk_secid: "116.00941"
  tags: ["通信", "运营商", "A+H"]
---

# 中国移动
"""

EMPTY_HK_DOC = """---
name: 中国移动
metadata:
  secid: "1.600941"
  hk_secid: ""
  tags: ["通信"]
---

# 中国移动
"""


def _write(root: Path, rel: str, text: str) -> None:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def test_parse_tags_and_secid() -> None:
    assert stock_docs._parse_tags(DOC) == ["有色金属", "铝", "高股息", "电解铝", "周期"]
    assert stock_docs.parse_doc_secid(DOC) == SecID(MarketType.SH, "600219")
    assert stock_docs._parse_tags(NO_TAGS_DOC) == []
    assert stock_docs.parse_doc_secid(NO_TAGS_DOC) == SecID(MarketType.SH, "600000")
    assert stock_docs.parse_doc_secid(DOC.replace("secid:", "code:")) is None


def test_company_type_from_tags_and_folder(tmp_path: Path) -> None:
    _write(tmp_path, "有色/南山铝业.md", DOC)
    _write(tmp_path, "家电/海尔智家.md", CONSUMER_DOC)
    _write(tmp_path, "银行/江苏银行.md", BANK_DOC)
    _write(tmp_path, "保险/中国平安.md", INSURER_DOC)
    _write(tmp_path, "证券/中信证券.md", SECURITIES_DOC)
    _write(tmp_path, "科技/拓维信息.md", TECH_DOC)
    _write(tmp_path, "有色/西部矿业.md", FALLBACK_DOC)
    assert stock_docs.get_company_type(SecID(MarketType.SH, "600219"), root=tmp_path) is (
        CompanyType.CYCLICAL
    )
    assert stock_docs.get_company_type(SecID(MarketType.SH, "600690"), root=tmp_path) is (
        CompanyType.CONSUMER
    )
    assert stock_docs.get_company_type(SecID(MarketType.SH, "600919"), root=tmp_path) is (
        CompanyType.FINANCIAL
    )
    assert stock_docs.get_company_type(SecID(MarketType.SH, "601318"), root=tmp_path) is (
        CompanyType.FINANCIAL
    )
    assert stock_docs.get_company_type(SecID(MarketType.SH, "600030"), root=tmp_path) is (
        CompanyType.FINANCIAL
    )
    assert stock_docs.get_company_type(SecID(MarketType.SZ, "002261"), root=tmp_path) is (
        CompanyType.TECHNOLOGY
    )
    assert stock_docs.get_company_type(SecID(MarketType.SH, "601168"), root=tmp_path) is (
        CompanyType.CYCLICAL
    )
    assert stock_docs.get_company_type(SecID(MarketType.SH, "600999"), root=tmp_path) is None


def test_parse_hk_secid_and_ah_tag(tmp_path: Path) -> None:
    assert stock_docs.parse_hk_secid(AH_DOC) == SecID(MarketType.HK_STOCK, "00941")
    assert stock_docs.check_ah_listing(AH_DOC) is True
    assert stock_docs.parse_hk_secid(EMPTY_HK_DOC) is None
    assert stock_docs.check_ah_listing(EMPTY_HK_DOC) is False
    assert stock_docs.parse_hk_secid(DOC) is None
    # only HK_STOCK (116.*) is accepted as hk_secid
    bad = AH_DOC.replace("116.00941", "1.600941")
    assert stock_docs.parse_hk_secid(bad) is None
    _write(tmp_path, "通信/中国移动.md", AH_DOC)
    found = stock_docs._find_doc_by_hk_secid(SecID(MarketType.HK_STOCK, "00941"), root=tmp_path)
    assert found is not None and found.name == "中国移动.md"
    assert (
        stock_docs._find_doc_by_hk_secid(SecID(MarketType.HK_STOCK, "00942"), root=tmp_path) is None
    )


def test_missing_root_returns_none(tmp_path: Path) -> None:
    assert (
        stock_docs.get_company_type(SecID(MarketType.SH, "600219"), root=tmp_path / "nope") is None
    )

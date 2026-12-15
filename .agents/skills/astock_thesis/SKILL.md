---
name: astock-thesis
version: "1.3.0"
description: Maintain per-stock investment thesis cards and evidence-driven drift checks for A-share holdings and watchlist names
dependencies:
  mcps:
    - astock_data
    - astock_analysis
    - portfolio_analysis
---

# AStock Thesis Skill

为 A 股持仓与观察池维护结构化**论文卡**，回答两个问题：**当初为什么买/看**，以及**什么证据变化会让它失效**。论文卡是研究记录，不重复 `research/portfolio/my_portfolio.md` 中的触发价、额度与权重带——那些仍以 `my_portfolio.md` 为唯一来源。

## 纪律（MUST）

1. **先写卖出/证伪条件，再谈买入**：红线触发优先于“便宜”“跌多了”。
2. **事实与观点分开标注**：`【事实】`（有来源与日期）、`【估计】`（推算并注明假设）、`【假设】`（尚未验证）、`【判断】`（分析结论）。没有证据就写“待验证”或“数据不足”，不编造。
3. **假设必须可验证**：3–7 条，每条有验证方式、频率、状态和最新证据；状态只用 🟢 成立 / 🟡 边际弱化 / 🔴 受损 / ⚫ 破裂。
4. **漂移只认可验证的证据**：只有财报、公告、经营数据等新证据能改变假设状态；股价涨跌只改估值锚点，不改“生意是否变坏”；同义改写不算漂移。
5. **假设只写生意与分红假设**：触发价、批次、闸门属于交易规则，留在 `my_portfolio.md`；不要把“等闸门恢复再建仓”之类写成核心假设。卡片里的阈值/状态必须与 `my_portfolio.md` 一致（阈值改了卡也跟着改），并标上证据日期。
6. **无卡持仓 = 待建论文**：找不到论文卡时如实标“待建论文”，不替用户补理由。
7. **A 股与人民币口径**：只处理 A 股与人民币计价标的；数据用 `astock_data` 的 `stock_get_financial_report`、`stock_get_events(kind="dividend"|"num_shareholders"|"restricted_release")`、`stock_get_research_report`、行情与 K 线；估值和验算用 `astock_analysis` 的 `stock_compute_terminal_value` / `stock_compute_implied_expectations` / `stock_verify_market_cap` / `stock_verify_valuation_ratios` / `stock_compute_scenario_valuation` / `stock_compute_normalized_earnings`，不手算。
8. **镜子测试**：5 句话写不完整 = 论文不合格，不建仓；已有持仓标“论文不完整，待复核”。
9. **信息充足度先行**：建卡第一步评 `A/B/C`。A = 主源财务与公告齐全；B = 核心数据有缺口但已在卡片标注；C = 数据不足，**只观察不建仓**。缺口如实写进闸门的“缺口”列，不靠推测补齐。
10. **一票否决只看基本面 3 项**：连续两年扣非净利为负、连续两年经营现金流净额为负、归母净资产为负（BPS<0）——任一命中即不建仓。**不检查审计意见、立案处罚、质押、商誉、占款、股本摊薄等合规治理项**——标的已按靠谱公司筛选，如出现极端事件由用户单独判断。数据取 `stock_get_financial_report`（FY 行：归母净利、扣非净利、经营现金流、BPS）。
11. **技术面只作提示，不作否决**：收盘价 < MA60 且 60 日收益 < 0（中期趋势向下）记入「技术面提示（不计入否决，仅作时机参考）」，不影响建仓资格；买入仍以 `my_portfolio.md` 触发价为准，避免与回调买入逻辑冲突。数据取 `stock_analyze_indicators`（close/ma60/ret_60d），不手算。
12. **闸门打分只表达研究确信度**：6 道闸门（能力圈 / 生意质量 / 护城河 / 管理层 / 估值 / 价格纪律）各 ★1–5，每分必须有【事实】来源与日期或【判断】理由；写不出依据就填“待评估”。打分**不是**触发价、额度或权重带，那些仍由 `my_portfolio.md` 独占。
13. **打分只在建卡与重大证据变化时更新**：不得因股价波动重打分；更新时在追踪记录写明是哪条新证据。信息充足度升降（如 B→A 或 B→C）也要记录。
14. **隐含预期分两种口径（卡片按标的类型二选一）**：① **盈利可外推**（有正 EPS、非强周期）：用 `stock_compute_implied_expectations` 反推现价隐含退出 PE / EPS 年化增速；输入 `r`（CNY 口径，可用 `market_get_treasury_yield` 10Y 带日期锚定）、`explicit_growth`（近 3 年一致预期或历史 CAGR）、`exit_pe`（历史 PE 中枢或合理区间对应 PE），全部标【估计】。② **周期/亏损**（猪价、铝价、油价、运价、金铜价驱动）：不硬套 EPS 反推，用卡片里已有的经营变量口径（如“现价隐含布伦特 90 美元/桶”“隐含猪价 15 元/kg”），标【估计】/【判断】；若连经营变量也缺证据，写“待评估”，不臆测。周期股估值锚点另用 `stock_compute_normalized_earnings` 给出正常化盈利/正常化 PE、正常化股息率与利润情景表（`low_pe_trap` / `high_dividend_yield_trap` 仅作风险提示参考）。默认参数见 `astock_analysis/SKILL.md`「终值 / 隐含预期默认假设」（r 8%、g≤2%、N=5、一致预期×0.6 cap 15%、不假设估值扩张、安全边际 ≥20%）。
15. **结构化财报缺失的经营变量，用公告 PDF 证据补齐**：产销量、吨售价/吨成本、自发电量、维持性/扩张性资本开支拆分等不在财务三表字段里的数据，先确认结构化数据确实缺字段，再用公告工具取证：
    - 已知大致标题/日期：`stock_get_announcements(secid, keyword=标题片段, start_date=?, end_date=?, parse_pdf=true, pdf_keyword=指标关键词, pdf_max_count=?, pdf_excerpt_chars=?)`；
    - 只有主题或文档引用、不确定精确标题：`stock_search_announcement_evidence(secid, query=..., metric_keyword=?, start_date=?, end_date=?)`（web 搜索定位 -> 巨潮核验 -> 缓存 PDF -> 摘录）；
    - 下载后的 PDF 缓存在 `data/stock/<secid>/announcements/<季度>/<标题>.pdf`，可对同一 PDF 换 `pdf_keyword` 多次调用提取不同指标片段；
    - 公告摘录只作为**证据摘录**：产销量/成本/资本开支数字须与结构化财报、分部数据交叉核对，摘录表头/列错位或口径不清时标“待核实”，不能把 PDF 文本抓取顺序当事实。优先用年报/季报正文和专项公告；检索不到就写“待验证/数据缺口”，不臆测；
    - 上述个股经营变量不新增到通用分析 MCP 工具字段；只有未来证明是跨公司标准接口时才抽象为通用工具。

## 存放与结构

- 位置：`research/stocks/<行业>/<公司>.md` 顶部（front-matter 与 H1 之后）固定章节 `## 投资论文卡`；模板见 [`TEMPLATE.md`](TEMPLATE.md)。
- **A+H 双重上市**：frontmatter `metadata.hk_secid` 写港股 secid（`116.xxxxx`），`metadata.tags` 含 `"A+H"`；正文增加 `## 港股情况` 小节（简略分析，仅作参考，不进入组合估值/触发/仓位）。工具侧用 `stock_docs.parse_hk_secid` 解析、用 `stock_get_ah_share_snapshot` 读取 A/H 报价。
- **周期股精确 flag**：front-matter `metadata.tags` 中是否含 `周期`。是周期股就必须写上（如商品/运价/猪价/金铜价周期），质量快筛自动以此切换 5 年中周期 ROE 口径；不是周期股不要写。
- 卡片固定结构：抬头（建立日期 / 数据截至 / 状态 / 信息充足度 / 论文完整性）→ 核心论文（5 句）→ 买入闸门（6 闸门打分 + 一票否决：基本面 3 项 + 技术面提示 1 项）→ 核心假设 → 红线 → 估值锚点（含隐含预期）→ 追踪记录。
- 追踪检查只**追加**或更新“追踪记录”一行与最新证据，不静默改写历史判断；状态变化要写触发证据。
- 健康度（可选）：`10 − ⚫×3 − 🔴×2 − 🟡×1 − 红线触发×5`，夹在 1–10；仅为辅助，不替代红线与触发价规则。

## 建卡流程

1. **去劣快筛**：先用 `astock_analysis.stock_screen_quality(secid)` 跑 7 条硬淘汰指标 + 3 条豁免（已自动剔除送转/转增的股本机械膨胀；周期股按文档 tags 含“周期”自动用近 5 年中周期 ROE 口径）；结论“排除”且未命中豁免的，按“不建仓”处理（除非用户明确要求并写明理由）；结论“通过（有数据缺口，待复核）”的属于数据/口径不清（如送转、权益法控股型、银行股本科目异常），由人工复核而不是直接不建仓。
2. 取数：`stock_get_financial_report`（至少近 3–5 年，验证长期假设用 10 年）→ `stock_get_events`（分红、解禁、股东户数）→ 行情与 K 线；必要时 `stock_get_research_report`。结构化财报缺经营变量时，按纪律 15 用 `stock_get_announcements` / `stock_search_announcement_evidence` 取公告 PDF 摘录并标注公告日期与关键词。
3. 评**信息充足度** A/B/C，并把缺口列出；评不出一手数据的核心假设直接写“待验证”。
4. 过**一票否决**清单（基本面 3 项），再给 6 道闸门打 ★1–5 分；技术面仅作提示记录。
5. 写 5 句话核心论文（镜子测试）；写不完 → 标“论文不完整，待复核”，不建仓。
6. 写 3–7 条可验证假设 + 红线 + 估值锚点（含当前价隐含预期）。
7. 落盘到 `research/stocks/<行业>/<公司>.md`，建基线一行追踪记录。

## 检查流程

1. 读论文卡与 `my_portfolio.md` 对应标的的规则/观察表。
2. 有新财报/公告时取数：先看 `stock_get_financial_report`，再看 `stock_get_events`（分红、解禁、股东户数），必要时 `stock_get_research_report`。
3. 逐条核对假设与红线，输出：状态变化、证据、是否触发红线、估值锚点变化。
4. 信息充足度是否变化，是否出现新的否决项命中。
5. 若红线触发或假设 🔴/⚫：在周报/操作建议中醒目标注，并明确“论文是否需要重估”；不改写 `my_portfolio.md` 的阈值，除非用户明确决定。
6. 无新证据时写“无变化”，不要为了填表制造漂移，也不要因股价涨跌重打分。

## 财报季审阅（纪律化验证 + 异动提示）

触发：新定期报告 / 业绩预告 / 业绩快报发布时（不例行每周跑）。

1. 跑 `astock_analysis.stock_review_financial_report(secid, period=…)`（默认最新一期；指定 `FiscalQuarter(year=2025, quarter=4)` 可审年报），拿到「数据勾稽 / 纪律检查 / 异动提示 / 近 5 期趋势 / 追踪记录草稿」；多只可一次性用 `stock_review_financial_reports_batch`。
2. **数据勾稽有 fail（业绩报表 vs 利润表不符）** → 先回源核实（东财原表/巨潮公告），核实前卡片不引用该数字，标“待核实”。
3. 逐条对照本卡 `### 核心假设` 与 `### 红线`：只按报告期事实更新 🟢/🟡/🔴/⚫，证据写【事实】（报告期 + 来源日期），不因股价涨跌改假设。
4. 异动提示逐条判断是“正常经营波动 / 需要验证 / 红线触发”：需要验证的写进假设表；红线触发的在追踪记录醒目标注并按红线动作执行。
5. 在 `### 追踪记录` 追加一行：检查日期 + 健康度 + 核心变化（数字以工具输出为准，不手算）+ 动作建议；不改 `my_portfolio.md` 阈值。
6. 工具输出与卡片原有假设冲突时，以工具取数 + 公告为准，并保留旧证据记录；无新证据写“无变化”。

注意：季度报表是 YTD 累计口径，先确认同期可比（如 Q3 对比上年 Q3）；银行/保险/证券（`tags` 含 `银行`/`保险`/`证券`）的毛利率、收现比、利息覆盖等标“不适用”，不当作异常。

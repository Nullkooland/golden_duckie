# 金鸭儿

> 一个给 AI 用的市场分析与个人投资管理套件

## 这是什么

这不是一个自动交易程序，而是一套**可被 AI 代理直接调用的投研基础设施 + 一套写给人看的投资文档**：

- **数据层**（`tools/golden_duckie`）：A 股 / 指数 / 场外基金 / 现货黄金 / 有色 / 原油 / 生猪 / 商品基准价的行情、K 线、资金流、财务与事件公告；以东方财富为主源，按品种回退腾讯 / 新浪 / 同花顺 / 中证指数 / 国证指数 / 中债 / Yahoo Finance / 上海黄金交易所 / 天天基金 / 集思录 / 搜猪网 / 世铝网 / 巨潮资讯 / 生意社，本地 Parquet 缓存；全部公开接口，**无需 API Key**。
- **分析层**：TA-Lib 指标、信号、区间统计、价位距离、相对强弱、可交互 K 线图，以及单股终值/隐含预期、NOPAT/ROIC/WACC 与敏感性、A股 Beta 与滚动历史、A/H 快照、市场隐含 ERP、研报一致预期交叉验证、7 项质量快筛与财报季审阅、周期股正常化盈利。
- **组合层**：人民币组合的市值、权重、均线偏离、再平衡、滑行路径、现金流拆分、触发检查、移仓批次、单股验算、文档审计与外部行情对账。
- **文档层**（`research/`，独立 Git repo）：持仓与纪律、原则、宏观与行业札记，以及按行业归档、含 `## 投资论文卡` 的个股研究。
- **代理层**（`.agents/skills`、`.pi/`、`AGENTS.md`）：把这些能力封装成 MCP 工具和 skill，并约束研究、论文卡与开发流程。

## 目录结构

```text
.
├── tools/golden_duckie/     可安装的 Python 数据平面（无 MCP 依赖）
│   ├── src/golden_duckie/
│   │   ├── core/            配置、错误、HTTP、解析、格式化、舍入、序列化、共享类型与联网搜索/抓取
│   │   ├── astock_data/     行情/K线/资金流/财务数据源适配与本地 Parquet 存储
│   │   ├── astock_analysis/ 技术指标、统计、K 线图渲染、单股基本面与资本回报分析
│   │   ├── portfolio/       组合算术、文档审计、账本与对账
│   │   └── cli.py           离线分析与组合命令
│   ├── docs/                工具使用文档
│   └── tests/               工具单元测试
├── .agents/skills/          MCP 服务器 + Agent SKILLs
│   ├── astock_data/         31 个工具：取数
│   ├── astock_analysis/     25 个工具：算指标、画图、单股估值与验算/NOPAT·ROIC·WACC/A股 Beta 与滚动历史/A+H 快照/隐含 ERP/质量快筛（含批量）/财报审阅/周期股正常化盈利/ROIC·WACC 敏感性/研报一致预期聚合同口径交叉验证/算术表达式求值
│   ├── astock_thesis/       个股投资论文卡规则、模板与检查流程
│   ├── portfolio_analysis/  18 个工具：组合算术、文档审计、账本、对账
│   ├── web_search/          2 个工具：联网搜索/抓页面（仅 server，无 SKILL.md）
│   ├── polars/              Polars 使用参考 + 4 个工具：API 搜索/浏览/文档/指南
│   ├── polars_talib/        Polars TA-Lib 指标表达式参考
│   └── dev_modern_python/   现代 Python 编程规范
├── .pi/                     pi 配置、MCP 注册、每周组合更新提示词
│   ├── mcp.json
│   ├── settings.json
│   └── prompts/portfolio-weekly.md
├── research/                研究文档（独立 Git repo，主仓 gitignore）
│   ├── portfolio/           my_portfolio.md（权威）、principles.md、context.md、property.md
│   ├── stocks/              按行业归档的个股研究（含投资论文卡）
│   ├── metals/              黄金、白银等金属
│   └── policies/            宏观政策札记
└── data/                    本地行情与缓存（已 gitignore）
    ├── stock/               个股历史数据域（财务快照/事件/研报 Parquet）
    ├── kline/               Parquet K 线缓存
    └── charts/              渲染出的图表
```

## 三条铁律

这套系统的价值不在模型多聪明，而在三条防止"手痒"的规则：

1. **数据只取不算，算术只算不取**：`astock_data` 只返回原始数据，指标和组合算术分别交给 `astock_analysis` / `portfolio_analysis`，**禁止手算**。
2. **文档是唯一事实来源**：所有阈值、触发价、权重带、额度、日期以 `research/portfolio/my_portfolio.md` 为准；提示词和代码不重复记数值。
3. **只认收盘价 / 单位净值**：触发判断不用盘中价；清单之外不交易；不随手改触发价。

## 快速开始

环境要求：Python ≥ 3.14，项目根目录用 `.venv`。

```bash
# 1. 安装工具
.venv/bin/python -m pip install --editable tools/golden_duckie

# 2. 直接用命令行离线分析
golden-duckie analysis-indicators 1.601899 --period daily
golden-duckie analysis-window-stats 1.601899 --bars 60
golden-duckie analysis-level-distance 1.601899 --levels 18.5,20,22.4
golden-duckie analysis-compare-performance 1.000300 1.601899 --bars 120
golden-duckie analysis-render-chart 1.601899 --out data/charts/1.601899.html

# 3. 组合文档审计与外部行情对账（只告警/不改写）
golden-duckie portfolio-audit-document research/portfolio/my_portfolio.md
golden-duckie portfolio-check-market-observations --doc research/portfolio/my_portfolio.md --as-of 2026-12-16
```

账本相关子命令（`ledger-*`）保留在 CLI 中，但按当前纪律 **2027-01-01 前不启用**。

MCP 服务器注册在 [`.pi/mcp.json`](.pi/mcp.json)，任何支持 MCP 的客户端都可照此启动，例如：

```bash
.venv/bin/python .agents/skills/astock_data/scripts/server.py
```

`secid` 约定：`1.` 沪市/指数，`0.` 深市/北交，`2.` 中证指数，`150.` 场外基金。例：`1.000300` 沪深300、`1.000001` 上证、`0.000001` 平安银行、`150.000961` 场外基金。内部用 `SecID(market: MarketType, code: str)` 表示，MCP/JSON 边界仍序列化为 `<market>.<code>` 字符串；中文名和别名先用 `market_search_instrument` 解析。

## 典型用法：每周组合更新

`.pi/prompts/portfolio-weekly.md` 定义了完整流程：读文档 → 取价 → 重算 → 对照触发条件与论文卡 → 更新 `my_portfolio.md` → 审计 → 汇报。核心步骤：

1. 读 `research/portfolio/my_portfolio.md` 与 `research/portfolio/context.md`，所有检查项现读。
2. 用 `astock_data` 取个股 / 基金 / 指数 / 商品行情，必需时 `market_sync_kline` 更新本地缓存；面板用 `market_get_snapshot`。
3. 用 `portfolio_analysis.portfolio_calculate_value` 汇总市值、成本、收益与权重，不手算。
4. 按文档规则表与观察表逐项核对触发条件；有新财报/公告时复核 `research/stocks/<行业>/<公司>.md` 的 `## 投资论文卡`，记录已触发 / 未触发 / 缺数据及证据。
5. 写回 `my_portfolio.md` 并追加更新记录，再用 `portfolio_audit_document`（或 CLI `portfolio-audit-document`）只告警审计；必要时用 `portfolio_check_market_observations`（或 CLI `portfolio-check-market-observations`）核对行情。
6. 汇报只讲本周变化、触发的条件与要做的操作；2027-01-01 前不启用账本，不生成 `research/portfolio/ledger/`。

## 配置

`golden_duckie.core.config` 只保存全工具通用配置；供应商 URL、传输超时、长度限制、缓存 TTL 与估值假设都固定在各自模块内，不作为环境变量暴露。独立 `polars_mcp` 服务器在自身 `settings.py` 校验自己的变量：

| 变量 | 默认值 | 含义 |
| --- | --- | --- |
| `GOLDEN_DUCKIE_DATA_DIR` | `<工作区>/data` | Parquet 数据根目录（图表默认写入 `<data>/charts`） |
| `GOLDEN_DUCKIE_LOG_LEVEL` | `INFO` | 日志级别 |
| `GOLDEN_DUCKIE_LOG_FORMAT` | `text` | 日志格式：`text` 或单行 `json` |
| `GOLDEN_DUCKIE_OPERATION_TIMEOUT_SECONDS` | `120` | 单个 workflow/MCP 工具调用的总超时 |
| `JSL_COOKIE` | — | 集思录 cookie（完整 ETF 溢价列表，模块内读取） |
| `DEEPSEEK_API_KEY` | — | `web_search` 凭证（模块内读取） |
| `DEEPSEEK_AUTH_JSON` | — | `web_search` 凭证文件路径（模块内读取） |
| `POLARS_MCP_LOG_LEVEL` | `INFO` | 独立 `polars_mcp` 服务器日志级别 |
| `POLARS_MCP_LOG_FORMAT` | `text` | 独立 `polars_mcp` 日志格式：`text` 或单行 `json` |
| `POLARS_MCP_MAX_OUTPUT_CHARS` | `25000` | 独立 `polars_mcp` 服务器单次输出字符上限 |

## 开发

```bash
cd tools/golden_duckie
../../.venv/bin/python -m pytest     # 单元测试，全部离线
ruff check --fix . && ruff format .  # lint（含 ANN/PYI）+ 格式
ty check --python ../../.venv/bin/python  # 严格类型检查（src + tests）

cd .agents
ruff check --fix skills && ruff format skills  # MCP 服务器 lint
for d in skills/*/scripts; do (cd "$d" && ty check --python ../../../../.venv/bin/python .); done
```

更多设计说明（数据源回退链、统一契约、错误类型、共享边界）见 [`tools/golden_duckie/README.md`](tools/golden_duckie/README.md)；各能力的使用规范见 `.agents/skills/*/SKILL.md`。

## 免责声明

本项目仅用于个人学习、研究与记录，所有数据来自公开接口，不构成任何投资建议。市场有风险，投资需谨慎，做时间的朋友，+1y 🕶️。

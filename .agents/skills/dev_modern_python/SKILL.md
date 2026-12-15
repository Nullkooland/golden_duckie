---
name: dev-modern-python
version: "1.5.0"
description: >
  Modern Python 3.14+ type-first design, boundary parsing into typed internals,
  idiomatic stdlib usage, Pydantic v2 boundaries and asyncio structured
  concurrency. Use when writing or reviewing Python code modeling domain
  values, parsing external data, or coordinating I/O.
when_to_use: |
  - 设计领域类型、值对象或外部数据边界时
  - 代码中出现裸 str/int/dict[str, Any] 承载领域语义时
  - 使用 pydantic v2 / pydantic-settings / asyncio / httpx / polars 时
  - 修改或配置 ruff / ty 检查时
---

# Modern Python 3.14+: Type-First & Idiomatic

**核心立场**：边界解析、内部类型化（parse, don't validate）。裸 `str` / `int` 不是类型，`Any` 是待隔离的边界。原始数据只在边界解析校验并转换为领域类型；领域语义由类型承担，并发由结构化控制流管理。优先标准库；引入抽象前先确认它消除了重复、强制了约束或解决了实测成本。

## 边界解析，内部类型化（parse, don't validate）

- **边界**：用户/CLI 输入、HTTP/JSON、环境变量、文件、MCP 工具参数与返回值。原始 `str` / `dict` / `Any` 只允许出现在这一层，并在此完成解析、规范化、校验，转换为明确领域类型（`dataclass` / `NewType` / `StrEnum` / `TypedDict` / `Pydantic`）。
- **解析器是唯一信任入口**：领域级解析函数（`parse_bar` / `from_*` / `load_*` / adapter）接收原始值，返回领域类型或抛 `InvalidInputError` / `SourcePayloadError`，不返回半成品。字段级总转换 helper（如 `core/parse.py` 的 `parse_float`）可在边界返回 `T | None`，由上层解析器决定这是“缺失”还是报错。完成解析后下游直接信任类型，不再重复检查格式。
- **内部只接受领域类型**：领域/分析/计算函数的签名只用 `FiscalQuarter`、`SecID`、`KlinePayload` 等领域类型，不接受原始 `str` / `dict[str, Any]` 再在函数体 parse。内部函数里的重复解析或防御式 `isinstance` 校验视为边界漏解析的缺陷。
- **校验必须转换为类型**：只写 `if` 检查但仍把原始 `str` / `dict` 传给下游，是“validate”不是“parse”，下游仍要面对原始类型。能在边界转换就直接转成领域类型。
- **`Any` 与 `cast` 不跨边界**：`Any` 只作为原始边界输入，解析函数返回具体类型；`TypedDict` / Pydantic 模型是边界契约；禁止用 `cast` 代替解析。
- **本工程结构**：`core/parse.py` 是字段总转换 helper 的边界；`astock_data/sources/*` 的原始响应只在 provider adapter 出现，经解析转成 `KlinePayload` / `SecID` 等领域类型后进入分析层。新增数据源沿用 raw → adapter/parse → 领域类型。
- **时间/日期必须是领域类型**：`date`、`datetime`（tz-aware）、`time` 直接来自 `datetime`，禁止用 `str` 承载日期/时间语义。adapter/parser 在边界解析成 `date` / `datetime` / `time` 并校验；内部模型、分析函数只接收这些类型；只有 JSON/Markdown 序列化边界才输出 ISO 8601 字符串（Pydantic/MCP schema 会声明 `date`/`date-time`/`time`，自定义 serializer 用 `.isoformat()`）。

```python
from collections.abc import Mapping, Sequence


# KlineBar / SourcePayloadError / parse_* 为工程已有类型
def parse_bar(row: Mapping[str, object]) -> KlineBar:
    day = parse_source_date(row["date"])
    close = parse_float(row["close"])
    if day is None or close is None or close < 0:
        raise SourcePayloadError(f"invalid kline row: {row.get('date')}")
    return KlineBar(date=day, close=close)


# 内部：只接收已解析类型，不再检查格式
def compute_ma(rows: Sequence[KlineBar], period: int) -> list[float]: ...
```

## 类型设计

| 场景 | 选择 |
|---|---|
| 多字段值对象 | `@dataclass(frozen=True, slots=True)` + `__post_init__` 不变量 |
| 单字段领域标识 | `NewType` + 边界 smart constructor（如 `SecID`） |
| 闭集取值 | `StrEnum` / `Enum`；极小外部字段可用 `Literal` |
| 日期与时间 | 标准库 `date` / tz-aware `datetime` / `time`；不用 `str` 存日期时间 |
| 已知形状的 JSON-like 映射 | 内部 `TypedDict`（`NotRequired` / `ReadOnly`），不可信边界用 Pydantic |
| 行为接口 | `Protocol`；仅共享实现或运行时注册时用 ABC；简单回调用 `Callable` |
| 泛型与别名 | PEP 695：`[T]`、`[**P, R]`、`type Alias = ...` |
| 互斥联合状态 | 带 `Literal` 标签的 frozen dataclass 联合；Pydantic 用 `Field(discriminator=...)` |
| 可空 / 缺失 | 显式 `T \| None`；不用哨兵值；区分“不存在”与“格式非法” |
| 动态边界值 | `Any` 只留在边界并立刻转换；优先 `object` + 收窄 |

```python
from collections.abc import Sequence
from dataclasses import dataclass
from typing import NewType, Protocol, TypeIs

UserId = NewType("UserId", str)


@dataclass(frozen=True, slots=True)
class FiscalQuarter:
    year: int
    quarter: int

    def __post_init__(self) -> None:
        if not (1 <= self.quarter <= 4):
            raise ValueError(f"quarter must be 1-4, got {self.quarter}")

    @classmethod
    def parse(cls, raw: str) -> FiscalQuarter:
        year, quarter = raw.split("Q")
        return cls(int(year), int(quarter))


class QuoteFetcher(Protocol):  # SecID / QuotePayload 为工程已有领域类型
    async def fetch(self, secid: SecID) -> QuotePayload | None: ...


def first[T](items: Sequence[T]) -> T | None:
    return items[0] if items else None


def is_fiscal_quarter(value: object) -> TypeIs[FiscalQuarter]:
    return isinstance(value, FiscalQuarter)
```

- 不要写 `UserId = str`：类型别名不产生区分。构造校验放 `parse` / `from_*` / `make_*` 边界函数，内部只传领域类型。
- 新 dataclass 默认 `frozen=True, slots=True`；派新值用 `dataclasses.replace`；可变默认值用 `field(default_factory=list)`；字段多到易混淆时用 `kw_only=True`。
- 普通 dataclass 字段上的 `Annotated[T, Field(description=...)]` 只是 schema 元数据，**不做运行时校验**；要校验用 Pydantic 或显式 `__post_init__`。
- 不用 `-1`、`""`、`0` 等哨兵表示缺失：它们与真实值同域，truthiness 会误判，还会让“缺失”和“非法”塌缩。`value or default` 会误伤合法 falsy 值，改 `value if value is not None else default`。`None` 只表示“确实不存在”；解析失败若语义不同，返回带标签的结果或抛 `SourcePayloadError`。
- `Any` 只允许在原始响应/解析边界出现，公共签名和领域模型不得暴露 `Any`。`object` 表示“先证明再用”，`Any` 表示“跳过检查”；`cast` 只能紧邻本地运行时检查并注释依据。
- 公共及模块内函数签名全部注解（无返回值写 `-> None`）；局部变量让推断工作；常量/类属性必要时标 `Final` / `ClassVar`。
- `assert` 只用于内部不变量；用户输入校验用显式 `if ...: raise`（`-O` 会移除 assert）。
- 不要过度包装：仅临时字符串/日志文本不建类型；20 行脚本不要改造成 200 行框架。

## Python 3.14+ 要点

- **PEP 649/749 惰性注解**：前向引用直接写类型，不加引号；**不要新增 `from __future__ import annotations`**（本仓库 `portfolio/*` 中遗留的未来导入在改动时顺手移除）。运行时读注解用 `annotationlib.get_annotations()`。
- **PEP 758 异常语法**：3.14 可省略多异常括号，但仅限不带 `as`：`except OverflowError, OSError, ValueError:`；带 `as exc:` 时必须保留括号。
- **PEP 750 模板字符串**：`t"..."` 仅用于需要安全转义/处理器检查的 HTML/SQL/shell/结构化场景；普通拼接、错误消息、日志仍用 f-string 或 logger `%s`。
- `StrEnum`、`Self`、`@override`、`TypeIs` 直接从标准库导入，不用 `typing_extensions`；不写旧式 `List` / `Dict` / `Optional` / `Union`。
- 命名：文件/变量/函数 `snake_case`，函数用 `<verb>` / `<verb>_<noun>`，常量 `UPPER_CASE`；对外 MCP API 工具名和内部业务库公开 API 函数名必须用 `<domain>_<verb>_<noun>`，不得省略 `<domain>`（如 `stock_get_consensus_forecast`、`market_get_kline`、`portfolio_check_triggers`、`stock_compute_terminal_value`）；模块命名空间已 self-explain 时可省略冗余 `<domain>`。

## 常用库最佳实践

### 标准库

- 参数用最小抽象（`Sequence` / `Mapping` / `Iterable` / `Callable` / `Awaitable`），返回值用具体容器（`list` / `dict` / `tuple`）。
- 路径用 `pathlib.Path`，文本读写显式 `encoding="utf-8"`；资源用 `with` / `async with`；成对获取释放用 `contextmanager` / `asynccontextmanager`；忽略已知异常用 `contextlib.suppress`；多资源用 `ExitStack`。
- 早返回/早抛错保持扁平控制流，避免超过两层条件嵌套；闭集分派和结构化解包用 `match` / `case`；简单转换用推导式/生成器；`:=` 只在避免重复计算且更清晰时用；默认不原地修改共享输入。
- `functools.lru_cache` / `cache` 只缓存纯函数结果并提供清理函数；日志用模块级 `logging.getLogger(__name__)` 与 `%s` 延迟格式化；不记录 `SecretStr`、cookie、token。
- 预期失败继承 `GoldenDuckieError`（`InvalidInputError`、`UpstreamError`、`SourcePayloadError` 等）；包装异常用 `raise ... from exc`；禁止裸 `except` 或吞异常；`ExceptionGroup` 用 `except*` 处理。
- 在拥有协议的边界捕获 `ValidationError` / `ValueError`，返回稳定、有界的字段错误；不得回传或记录完整原始 payload、被拒值、栈轨迹或密钥。
- 性能先写对：成员判断用 `set`/`dict`，大量拼接用 `"".join`，大结果流式处理；没有 profile 不做微优化，不给用户输入挂无界缓存。

### Pydantic v2 与 pydantic-settings

- **只用于外部边界与配置**：HTTP/JSON/环境变量/工具入参出参需要运行时校验或序列化时用；内部领域值用 frozen dataclass。非 `BaseModel` 类型校验用模块级复用的 `TypeAdapter`。
- 配置写 `model_config = ConfigDict(...)` / `SettingsConfigDict(...)`，不写 v1 `class Config`。按边界显式决定：`extra="forbid"` 或 `"ignore"`、是否 `strict=True`、规范化顺序、跨字段不变量、哪些字段永不出进程。
- 不可变用 `frozen=True`；`validate_assignment` 按需开启；默认值用 `Field(default_factory=...)`；复用约束用 `Annotated`；密钥用 `SecretStr`，日志与序列化前不调用 `get_secret_value()`。
- 校验器用 `@field_validator(..., mode="before" | "after")` + `@classmethod`，跨字段用 `@model_validator(mode="after")` 返回 `Self`；不用 `@validator` / `@root_validator`。
- 输入用 `model_validate` / `model_validate_json`，输出用 `model_dump` / `model_dump_json`，局部更新用 `model_copy(update=...)`（不会重新校验 update 字段；需要校验时重新构造/`model_validate`）；不用 v1 `parse_obj` / `dict()`。`model_construct` 只用于可信内部对象，外部输入绝不绕过校验。
- 多态输入用带判别字段的联合，不要“逐个模型试解析”。
- 边界测试至少覆盖：合法样例、缺失/未知字段、强制转换策略、边界值、跨字段不变量、密钥排除。`Field(...)` 已表达的约束不写重复 validator。

### asyncio

- 异步只用于并发 I/O；库函数不调用 `asyncio.run`，循环由 CLI/服务入口拥有。阻塞调用用 `asyncio.to_thread` 或进程池，协程里禁止 `time.sleep`、同步 HTTP、阻塞驱动、长耗时数据处理。`async def` 必须有真实 `await`，不要漏 `await`。
- 并发默认 `TaskGroup`：

```python
async with asyncio.TaskGroup() as tg:
    tasks = [tg.create_task(fetch_one(url)) for url in urls]
results = [task.result() for task in tasks]
```

- `gather(..., return_exceptions=True)` 只在部分失败可接受且调用方显式处理时使用。
- 禁止“发射后不管”的 `create_task`：事件循环只持弱引用，任务可能被 GC 或静默丢异常。后台工作交给 lifespan 持有的 `TaskGroup` / 队列 worker；确需游离任务必须保存强引用、加 done callback 记录异常、关闭时取消并等待。
- 跨 `await` 的 check-then-act 不原子，多步不变量用 `asyncio.Lock` 或单写者设计。并发数用 `Semaphore` / per-host 节流限制。
- 外部操作必须有明确超时：优先由客户端配置（如 `httpx.Timeout`）；组合/逻辑超时用 `asyncio.timeout(...)`（不要因为 Ruff `ASYNC109` 被忽略就省略超时）。超时在边界转领域错误。捕获 `CancelledError` 只能在清理后重抛；`except Exception` 不捕获它是正确的，不要改成 `except BaseException`；`asyncio.shield` 仅用于必须完成的清理/提交。
- 循环绑定对象（`asyncio.Lock`、`Queue`、client）不要在 import 时创建；asyncio 原语不线程安全，跨线程用 `call_soon_threadsafe` / `run_coroutine_threadsafe`。
- 请求级状态用 `contextvars.ContextVar` 并在 `finally` 中 `reset(token)`。异步生成器可能提前退出时用 `contextlib.aclosing` 确保清理。

### httpx

- 进程级共享一个 `httpx.AsyncClient`，在 lifespan 创建、`finally` 中 `aclose()`；显式配置 `httpx.Timeout` 与 `follow_redirects`。
- 重试仅限幂等请求与连接错误/超时/408/429/5xx，有界退避并设置 host 冷却；4xx 非 429 不重试。
- 响应在 adapter 层解析成有类型对象，失败归 `SourcePayloadError` / `UpstreamError`；不要把原始响应 `Any` 传入领域层。

### curl-cffi

- 需要浏览器 TLS 指纹或会话 cookie 时用 `curl_cffi.requests.AsyncSession`，在 `async with` 内使用并显式传 `timeout` / `allow_redirects`。
- `RequestsError`、HTTP 状态失败与解析失败在 adapter 内映射为 `UpstreamError` / `SourcePayloadError`，响应立即解析成领域类型。

### Polars

- 用惰性查询与表达式，避免逐行 Python 循环；显式 schema/列类型与缺失值语义。
- 指标与指标计算细节遵循 `polars_talib` skill；不要在异步函数里阻塞执行长耗时查询。

## 门禁与抑制

- 遵守现有 Ruff 规则集（`UP`、`B`、`SIM`、`RUF`、`ASYNC`、`DTZ`、`PTH`、`RET`、`ANN`、`PYI` 等）；通过修改代码解决告警，不靠增删规则绕过。
- 保留 ty 严格规则：`dynamic-function-decorator-return` / `missing-type-argument` / `unsound-return = "error"`，`possibly-unresolved-reference = "warn"`；CI 使用 `ty check --error-on-warning`。
- 优先 `# ty: ignore[rule]`，可只在单条语句上使用并写明规则与原因；禁止无理由抑制、裸 `# noqa`、裸 `# type: ignore`、整文件/全局关闭规则。临时抑制注明移除条件。

## 自检清单

### 边界解析与类型设计

- [ ] 原始 `str` / `dict` / `Any` 只出现在解析边界；解析函数返回领域类型或显式抛领域错误；内部函数只接收领域类型，不重复解析或格式检查。
- [ ] 没有裸 `str` / `int` 承载领域语义；单字段标识用 `NewType` 并在边界校验。
- [ ] 多字段值对象 `frozen=True, slots=True`，不变量校验齐全，可变默认值已用 `default_factory`。
- [ ] 闭集用 `StrEnum` / `Enum`；联合状态有判别标签；收窄优先 `TypeIs`。
- [ ] 泛型/别名用 PEP 695 语法，没有旧式 `typing` 容器和 `TypeVar` 样板。
- [ ] `Any` 只在边界并立即收窄；没有 `cast` 掩盖未验证数据；公共签名无 `Any`。
- [ ] 可空值显式 `T | None` 并早收窄；没有用 `-1`/`""`/`0` 哨兵；没有用 `or default` 误伤 falsy 值。
- [ ] 函数签名参数与返回值完整注解（含 `-> None`）；常量/类属性必要时 `Final` / `ClassVar`。

### Python 3.14+ 与标准库

- [ ] 没有新增字符串化前向引用或 `from __future__ import annotations`；运行时注解用 `annotationlib`。
- [ ] 抽象参数用 `collections.abc`，返回具体容器；路径/资源/异常按标准库惯用法处理。
- [ ] 异常继承领域基类并保留 `from exc` 因果链；无裸 `except` / 吞异常；用户输入不用 `assert`。
- [ ] 日志用模块级 logger + `%s`，不泄露密钥；校验错误不泄露原始 payload/栈轨迹。

### Pydantic v2 与 pydantic-settings

- [ ] Pydantic 只在边界/配置使用；`ConfigDict` / v2 validator / `model_validate*` / `model_dump*` / 复用 `TypeAdapter`；v1 API 零新增。
- [ ] Pydantic 边界策略明确（extra/strict/规范化/跨字段/序列化排除），密钥用 `SecretStr`，边界测试齐全。

### asyncio 与 httpx

- [ ] 协程无阻塞调用；`TaskGroup` 用于 fail-fast，`gather` 仅显式处理部分失败；无游离 `create_task`。
- [ ] 每个 I/O 有明确超时（`httpx.Timeout` / `asyncio.timeout`）；`CancelledError` 清理后重抛；并发有界；`ContextVar` 正确 reset；异步生成器用 `aclosing`。
- [ ] 共享 `httpx.AsyncClient` 生命周期正确，超时/重试/响应解析在边界完成。

### Polars

- [ ] Polars 用惰性/表达式与显式 schema，不写逐行循环，不在事件循环里阻塞长查询。

### 门禁与抑制

- [ ] 没有无理由 `# ty: ignore`；Ruff + ty 零告警，测试通过。

# Twilight 校验分层落地方案

日期：2026-10-22 · 状态：**A 部分与 B1/B2 已落地，B3/B4 与 A3 按「不冗余」暂缓**

## 落地结果（2026-10-22）

已改：

- `data/quality/__init__.py`：新增 `QualityGateError`，`run_quality_gate(..., raise_on_fail=True)`；`details` 类型收紧为 `dict[str, Any]`。
- `data/update.py`：合并进年分区**之前**对 `new` 跑严格门禁。
- `data/backfill.py`：`consolidate()` 归并前对整批暂存数据跑严格门禁。
- `data/cleaning/__init__.py`：`run()` 入口先跑门禁（此前 docstring 声称阻断但从未调用）。
- `main.py`：`data quality-check` 改为实跑，支持 `--date` / `--dataset` / `--strict`，不通过退出码 1。
- `data/manifest.py`：`PartitionRecordModel` / `ManifestFileModel`（`extra="forbid"` + `strict=True`），读写双向过模型，内部 dataclass 不变。
- `factors/registry.py`：`FactorDefModel` / `FactorsFileModel`，缺字段定位到具体因子，重名不再静默覆盖。
- `data/quality/checks.py`：OHLC 一致性检查跳过 `tradestatus=0` 的停牌行，并在结果里报出跳过条数。

A0 取证结果（脚本：`.work/scripts/validation-plan/measure_quality.py`，全部 27 个分区、17,749,691 行）：

| 指标 | 结果 |
| --- | --- |
| missing_rate 分布 | min 0.03% / p50 0.28% / p90 0.70% / max 1.13% |
| 超过 10% 阈值的分区 | 0/27 |
| OHLC 违约 | 1 行（SH600472 2007-12-26） |
| volume<0 / close<=0 | 0 / 0 |

结论：0.1 阈值无需调整；`strict=True` 对增量窗口安全。

2007 那行的处置留了证据：回源复核（baostock 现返回 `O=H=L=51.82 / C=preclose=49.05 / tradestatus=0`）确认源端停牌日本身自相矛盾，不是入库损坏，因此不改 raw，而是让 OHLC 交叉约束只作用于交易日。全量复跑通过，跳过停牌 586,597 行（3.3%），`exit 0`。

未做（明确暂缓，不是遗漏）：

- **A3 读库后列契约**：`PartitionStore.scan()` 未加 `assert_bars_schema`。`store.verify()` 已覆盖完整性，schema 断言是第二道保险，动的是热读路径，等有真实 dtype 漂移事故再加。
- **B3 模型元数据、B4 update 断点状态**：B3 的 `factor_weights` 消费形态未取证；B4 的 `last_end` 目前只写不读，无实际风险。
- **`data clean` 命令仍是空壳**（`main.py:60-71` 只构造 pipeline 不调用），清洗结果往哪写没有定义，属存储设计问题，不在本次范围。
- **`daily_update.ps1` 未接入 verify/quality-check**：动计划任务入口需你明示。

验证：`137 passed`（新增 18 个用例）、`ruff` 全通过、`uv run pyright src/` 0 error、真实数据 CLI 两个方向各跑一次（全量 17,749,691 行 `exit 0`，单日 5092 行 `exit 0`）。

## 0. 一句话

Pydantic 已在用但只覆盖 1 个边界（`config.py`），还有 4 个同类边界是裸构造；Pandera 没装也不该装（主链路 polars，pandera 的 polars 后端官方 experimental，且它的工位已被手写校验占住）。排查中发现的**质量门禁没接线 + CLI 假通过**比"缺框架"更值钱，所以 Part A 在前、Part B 在后。

本方案的取证口径：每条断言后面跟 `文件:行号`，全部来自本次实际读取；末尾第 6 节单列「未取证」。

---

## 1. 决定：不引入 Pandera

依据（不引入 = 不触碰红线 3，无需体积评估）：

1. `uv.lock` 无 pandera 条目，`.venv/Lib/site-packages` 无 pandera 目录 —— 零使用，不是"替换"而是"新增"。
2. 主链路是 polars 1.43.1，`data/` 全栈 `pl.DataFrame`；pandas 3.0.6 只出现在 `src/twilight/portfolio/optimizer.py:6,47-70`（PyPortfolioOpt 要求），属出口而非管道。pandera 的 polars 后端标 experimental，等于把契约层压在不成熟后端上。
3. 表级契约已有人写：列集常量 `data/sources/base.py:10-28`；源端收口 `data/sources/baostock.py:218`（`df.select(BARS_COLUMNS)`）；逐条违约报告 `data/quality/checks.py`（返回 `name/passed/severity/message/count`，形态等同 pandera failure report）；落库门禁 `data/store.py:71,90,157-172`。两道校验点「外部数据进管道」「落库前」都已存在，替换是零收益重构。
4. 跨行/跨表业务规则（缺失率阈值、schema_version 对账、新鲜度）本来就在领域代码里，pandera 表达不了，不搬。

**因此本方案里所有"管道校验"都用 polars 原生实现，零新依赖。** Pydantic 那半边同样是零新依赖 —— `pydantic 2.13.4` 已随 `pydantic-settings`（`pyproject.toml:19`）在树里，只是没在别处用。

---

## 2. Part A · 质量门禁接线（优先）

现状三处断链，证据：

- `run_quality_gate` 全仓零调用点。grep（含 `*.ps1`）只命中定义 `data/quality/__init__.py:27` 与两条 re-export `data/__init__.py:6,13`。
- `CleaningPipeline.run()`（`data/cleaning/__init__.py:36-72`）没调用它，而同文件 docstring 第 4 行写「质量检查未通过则阻断下游计算」。
- CLI 是硬编码通过：`main.py:202-208` 只 print 两行，不读数据、不调 checker，任何脏数据都输出「质量门禁通过」。`Makefile` 的 `data-quality` 目标跑的就是这个命令，等于每晚一个假绿灯。

### 2.0 前置取证（阻塞项，必须先跑）

不能直接接线。`run_quality_gate(df, strict=True)` 的语义是「任何检查失败都阻断」（`quality/__init__.py:41`），而 `_check_missing_rate` 阈值 0.1 且 severity 是 `warning`（`checks.py:91-113`）。同时 `baostock.py:105` 的注释明确：停牌/退市行的 `volume`、`amount` 本来就是空串 → 转 null（`baostock.py:110`）。也就是说 raw 行情帧天然带 null，接线后每晚大面积阻断是可能结果。

要做的事：写一个一次性只读脚本，对 `data/` 现有分区逐年跑 `QualityChecker(df).run_all()`，输出每条规则的违约分区数与 `missing_rate` 分布（p50/p90/max）。脚本落 `.work/scripts/validation-plan/`，不进主干、不改任何 src。

这一步决定三个后续参数：`missing_rate` 阈值该不该从 0.1 调、`strict` 默认值取 True 还是 False、门禁该放在清洗管道入口还是出口。**没有这份数字，接线等于拿生产批次赌阈值。**

### 2.1 新增契约异常与门禁入口

`src/twilight/data/quality/__init__.py` 追加：

```python
class QualityGateError(RuntimeError):
    """质量门禁阻断。携带逐条问题，供上层按标的跳过而非整晚中止。"""

    def __init__(self, dataset: str, issues: list[str]) -> None: ...


def run_quality_gate(
    df: pl.DataFrame,
    strict: bool = True,
    *,
    dataset: str = "market_daily",
    raise_on_fail: bool = True,
) -> QualityReport: ...
```

`QualityReport`（`quality/__init__.py:16-24`）字段不动，向后兼容；`raise_on_fail=False` 保留旧的"只返回报告"行为，给巡检/取证场景用。

### 2.2 接进 CleaningPipeline

`data/cleaning/__init__.py`：

```python
class CleaningPipeline:
    def __init__(
        self,
        exclude_st: bool = True,
        exclude_new_days: int = 60,
        jump_threshold: float = 0.2,
        quality_strict: bool | None = None,   # None → 由 2.0 取证结论定的模块默认值
    ) -> None: ...

    def run(self, df: pl.DataFrame) -> pl.DataFrame:
        # 入口即门禁：外部数据第一次进管道，此处挡住后下游不再重复判
        run_quality_gate(df, strict=self.quality_strict)
        ...
```

放入口而非出口，与「越往里越不用再判」一致；落库前那道已由 `store.py` 承担，不重复。

**决策点**：异常向上传播会让单只标的的脏帧中止整批。`data/backfill.py:138` 注释显示项目对"把采集故障伪装成数据缺失"敏感，`backfill.py:210` 已有抛错先例。但 backfill/update 的 per-symbol 异常边界本次未读（见第 6 节），接线时必须一并确认「抛错由谁接、批次怎么记 failed」，`data/update.py:63` 的 `failed` 字典是现成的记录位。

### 2.3 CLI 实装

`src/twilight/main.py:202-208` 替换为真调用，沿用同文件 `verify` 命令的失败约定（`main.py:195-199`：打印问题清单后 `raise typer.Exit(code=1)`）：

```python
@data_app.command("quality-check")
def data_quality_check(
    dt: str = typer.Option(None, help="检查日期 YYYY-MM-DD，缺省检查整个数据集"),
    dataset: str = typer.Option("market_daily", help="数据集名"),
    strict: bool = typer.Option(True, help="严格模式：任何检查失败即非零退出"),
) -> None:
    """数据质量检查（实跑，不再硬编码通过）。"""
```

读取路径复用 `PartitionStore.scan()`（`store.py:113-135`），输出复用 `generate_quality_report()`（`quality/report.py:12-48`，已支持 `output_path` 落 JSON，本次 CLI 未接它，保持输出精简）。

### 2.4 补读库后的列契约校验

门禁现在只覆盖写入与 CLI，`store.scan()` 读到的 parquet 实际 schema 无人比对（`store.py:113-135` 只钉了 hive 分区键 `dt` 为 Utf8，`store.py:135`）。这是 pandera 的第三道工位，用 polars 原生补齐：

`data/sources/base.py` 现有列清单旁边落契约表（按 `baostock.py:65-86` 的 `_FLOAT_FIELDS/_INT_FIELDS/_DATE_FIELDS` 与 `_to_frame` 产出对齐）：

```python
BARS_DTYPES: dict[str, pl.DataType] = {
    "symbol": pl.Utf8, "date": pl.Date,
    "open": pl.Float64, "high": pl.Float64, "low": pl.Float64, "close": pl.Float64,
    "preclose": pl.Float64, "volume": pl.Float64, "amount": pl.Float64, "turn": pl.Float64,
    "tradestatus": pl.Int64, "pct_chg": pl.Float64, "is_st": pl.Int64,
}


class SchemaContractError(RuntimeError): ...


def assert_bars_schema(schema: dict[str, pl.DataType]) -> None:
    """列缺失/多余/dtype 漂移即抛，错误信息逐列列出差异。"""
```

`PartitionStore.scan()` 收集前按 lazy schema 调用一次。注意 `volume` 在现契约里是 Float64（`baostock.py:71` 归在 `_FLOAT_FIELDS`），要不要收进 Int64 属口径变更，本方案不动它，只如实登记。

### 2.5 测试（`tests/test_data/test_quality/` 目前只有一个空 `__init__.py`）

| 用例 | 钉住的行为 |
| --- | --- |
| `test_missing_column_is_critical` | 缺 `high` → `ohlc_consistency.passed=False`、`severity=critical`（`checks.py:34-39` 分支） |
| `test_ohlc_violation_counts_rows` | 构造 2 行 `high<low` → `count==2` |
| `test_volume_negative_and_price_nonpositive` | `volume<0`、`close<=0` 各自计数（`checks.py:59-89`） |
| `test_missing_rate_blocks_when_strict` | null 占比 >0.1 且 `strict=True` → `passed=False` |
| `test_warning_passes_when_not_strict` | 同上数据 `strict=False` → `passed=True`（`quality/__init__.py:41-43` 的两支语义） |
| `test_empty_frame_not_false_pass` | 零行帧 `missing_rate` 走 `checks.py:94-96` 的"空数据"支，确认 `run()` 入口另有 `store.py:71` 的空分区拒绝兜底 |
| `test_pipeline_raises_before_cleaning` | `CleaningPipeline.run()` 对脏帧抛 `QualityGateError`，且 `remove_duplicates` 未被调用（证明门禁在段 1 之前） |
| `test_cli_quality_check_exit1` | 参照 `tests/test_data/test_cli_verify.py` 的写法，脏数据 → exit code 1 |
| `test_assert_bars_schema_*` | 缺列 / 多列 / `date` 漂成 Utf8 / `volume` 漂成 Int64 四类各一 |

---

## 3. Part B · Pydantic 边界校验层

原则：**pydantic 只做 YAML→对象的入口校验，校验通过再构造原来的 dataclass。** 内部领域对象保持纯净，`FactorMeta`/`PartitionRecord` 跨 6 个文件共 24 处引用零改动（grep 计数），也避开 frozen dataclass→BaseModel 在相等性、hash、`asdict()` 上的语义变更。

共性约定（四处一致）：`model_config = ConfigDict(extra="forbid", strict=True)`、`to_xxx()` 落地为原对象、失败抛 `ValidationError` 且信息含定位（哪条因子、哪个分区）。`extra="forbid"` 与 `store.py:157-161`「校验和不符即判定内容不可信」是同一种立场 —— 宁可当场失败，不静默降级。

### B1 `data/manifest.py` —— 优先级最高

现状：`PartitionRecord.from_dict` 是 `cls(**payload)`（`manifest.py:50-54`），零校验；`Manifest._load()` 用 `yaml.safe_load` + `setdefault`（`manifest.py:67-74`）。而 `store.verify()` 的整套对账（字节数/魔数/校验和/行数/schema 版本，`store.py:144-172`）全建立在 `PartitionRecord` 字段可信之上。它自己的 docstring 称 manifest 是「数据层唯一的完整性事实源」。

```python
class PartitionRecordModel(BaseModel):
    dataset: str
    partition: str
    file: str
    rows: int = Field(ge=0)
    bytes: int = Field(ge=0)
    checksum: str = Field(pattern=r"^blake2b:[0-9a-f]{128}$")   # 对齐 manifest.py:19,23-27
    source: str
    schema_version: int
    written_at: str
    issues: list[str] = Field(default_factory=list)

    def to_record(self) -> PartitionRecord: ...


class ManifestFileModel(BaseModel):
    version: int = MANIFEST_VERSION          # manifest.py:20
    datasets: dict[str, dict[str, PartitionRecordModel]] = Field(default_factory=dict)
```

改动落点：`Manifest.records()`（`manifest.py:80-87`）与 `_load()`（`manifest.py:67-74`）走模型；写入侧 `upsert()`（`manifest.py:89-93`）建议同样 round-trip 过模型，保证「写得出就一定读得回」。`to_dict()`/`asdict` 保留，调用方不破坏。

### B2 `config/factors.yaml` → FactorMeta

现状：`registry.py:27-35` 逐项手工取键。缺 `name`/`expression` 抛裸 `KeyError`（不含是哪个因子）；`Frequency(item.get(...))`（`registry.py:31`）是唯一硬约束；`registry.py:35` 同名因子**后者静默覆盖前者**。

```python
class FactorDefModel(BaseModel):
    name: str = Field(min_length=1)
    expression: str = Field(min_length=1)
    frequency: Frequency = Frequency.DAILY
    description: str = ""
    params: dict[str, Any] = Field(default_factory=dict)

    def to_meta(self) -> FactorMeta: ...      # core/types.py:44-52


class FactorsFileModel(BaseModel):
    factors: list[FactorDefModel] = Field(default_factory=list)

    @model_validator(mode="after")
    def _unique_names(self) -> "FactorsFileModel": ...   # 堵住静默覆盖
```

改动落点仅 `registry.py:22-37`，`_factors` 仍存 `FactorMeta`，`get/register/list_*` 全部不动。

### B3 模型元数据 `models/train.py`

现状：`_load_impl`（`train.py:138-145`）读 `model_data["factor_names"]` 裸 KeyError；`factor_weights` 无校验，而 `train.py:115` 只判"为空"。若 `factor_weights` 的键与 `factor_names` 漂移，合成打分静默错位。

```python
class StoredModelModel(BaseModel):
    factor_names: list[str] = Field(min_length=1)
    factor_weights: dict[str, float]
    frequency: Frequency = Frequency.DAILY
    meta: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _weights_match_names(self) -> "StoredModelModel": ...   # 键集相等 + 权重有限
```

写侧 `save`（`train.py:125-135`）的 payload 形状即此模型，读写对称。落地前需确认 `_load_impl` 之后 `frequency` 的消费方（`train.py:145`）无 tuple/numpy 标量等特殊类型期望 —— 见第 6 节。

### B4 `data/update.py` 断点状态

现状：`update.py:60-64` 裸读 `failed`/`last_end`，`last_end: str | None`（`update.py:59`）。

```python
class UpdateStateModel(BaseModel):
    version: int = UPDATE_STATE_VERSION
    dataset: str
    updated_at: str
    failed: dict[str, str] = Field(default_factory=dict)
    last_end: date | None = None
```

诚实降级：grep `last_end` 只有 4 处（`update.py:59,64,71,174`），**写了没人读** —— 今天脏值不影响增量区间。所以 B4 是"为将来接上消费逻辑兜住"的一致性补全，优先级排 B1-B3 之后，也可以整块推后。

---

## 4. 落地顺序与验收

```
A0 取证脚本（只读，出阈值数字）        ← 卡住 A1/A2 的参数
  → A1+A2+A3 门禁接线 + CLI 实装 + 读库契约
  → make test / make lint            绿
  → B1 manifest → B2 factors → B3 模型元数据 → B4 update 状态
  → make test / make lint / uv run pyright src/
  → 手工抽验：twilight data quality-check --dt <脏数据日> 必须 exit 1
```

验收看四条，不看自述：`make test`（`Makefile:15`，`uv run pytest tests/ -v`）、`make lint`（`Makefile:8-10`，ruff + pyright）、新增 `test_quality/` 用例实跑通过数、CLI 对脏数据返回非零。**`pydantic` / `pydantic-settings` 已在树里，全程不新增依赖，`pyproject.toml` 不动。**

## 5. 需要你定的三件事

1. `missing_rate` 阈值 0.1 与 `strict` 默认值，以 A0 取证数字为准 —— 我不替你猜。
2. 门禁抛错后批次怎么处理：整批中止，还是记进 `update.py:63` 的 `failed` 跳过该标的继续跑。
3. `daily_update.ps1` 现在只跑 `twilight data update`（`scripts/daily_update.ps1:30`），不含 `verify` 也不含 `quality-check`。要不要把它接进每晚任务 —— 这动的是 Windows 计划任务入口，我不擅自改。

## 6. 未取证（落地时必须先补）

- backfill / update 的 per-symbol 异常边界与批次失败记录方式（只读了 `backfill.py:138,210` 与 `update.py:55-70` 两段）。
- `models/train.py` 里 `factor_weights` 在合成打分处的实际消费形态（`train.py:115` 附近未展开读）。
- B1-B4 各 YAML 文件在 `data/` 盘上的真实样本，`extra="forbid"` 会不会当场打死现存文件 —— 必须在改之前用只读脚本对现存文件跑一遍模型校验。
- A0 的分区质量分布数字；本方案对"接线后会不会大面积阻断"只提出了风险，没有结论。
- pandas 3.0.6 / polars 1.43.1 与 pandera 的兼容性未验证 —— 因为本方案不引入，所以没必要验证。

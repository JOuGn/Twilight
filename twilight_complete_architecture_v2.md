# 晨昏线（Twilight）— 个人量化研究系统完整架构方案 v2

> **晨昏线** = 地球上昼夜分界线，光暗转换的动态边界  
> 寓意：捕捉市场状态的转折点，在模糊地带做出清晰判断  
> 英文名：Twilight  
> 定位：纯研究，不交易。A/H 股量化 + 场外基金净值分析  
> 包管理：**miniforge + mamba**，pip 仅用于金融数据类库

---

## 一、核心决策

| 决策 | 选择 | 理由 |
|------|------|------|
| 项目布局 | `src/` layout + 独立 `tests/` | 源码与测试物理分离，pytest 官方推荐 |
| 包管理 | `miniforge` + `mamba` | 科学计算栈二进制预编译，稳定；pip 仅补金融数据类库 |
| 研究范围 | A/H 股 + 场外基金 | 共用 Polars 计算引擎，独立数据源适配器 |
| 期货 | 预留接口，不实现 | 交易机制差异大，未来独立填充 `futures/` 子包 |
| 回测类型 | 组合回测（基于净值曲线） | 不交易，无需撮合引擎；股票用 Bar 序列，基金用 NAV 序列 |
| 数据存储 | `Parquet` + `SQLite` | 股票 OHLCV + 基金净值 + 研究元数据 |
| 依赖注入 | 手动工厂容器（`di.py`） | 个人项目 <20 个服务，重框架收益不大；超过 20 个 provider 时再迁移到 dependency-injector |
| 事件系统 | `blinker` | Flask 同源，核心代码极小，零学习成本，线程安全 |
| 插件系统 | `pluggy` | pytest 同源，核心 <2000 行，个人项目完全可审计 |
| 缓存 | `functools.lru_cache` + `diskcache` | 内置 + 一个库，零冗余 |
| 日志 | `loguru`（单一方案） | `serialize=True` 已支持 JSON 结构化输出，一人维护越简单越好 |
| 数据校验 | `pandera[polars]` | DataFrame 级验证，一条 `schema.validate(df)` 替代散落各处的 if |
| CLI | `typer` | 基于类型提示，自动生成帮助，Shell 补全 |
| 数据采集 | `httpx` + `asyncio` | 中高频采集需要异步；研究/回测层保持同步（CPU 密集型） |
| 流水线 | 自研轻量流水线（装饰器） | Prefect/Dagster 对个人研究项目过重，预留适配接口 |
| 质量门禁 | `ruff` + `pyright` + `pytest` + `syrupy` + `pre-commit` | 覆盖率目标 85%，快照测试防回归 |

---

## 二、完整目录结构

```
twilight/
├── .editorconfig                     # 编辑器统一配置（换行符、缩进）
├── .env.example                      # 敏感配置模板（API Token 等）
├── .gitattributes                    # Git 换行符统一（LF）
├── .gitignore                        # Git 忽略规则（data/、notebooks/、__pycache__ 等）
├── .pre-commit-config.yaml           # 提交前自动检查（ruff、pyright、pytest-fast）
├── Makefile                          # 常用命令封装
├── README.md
├── environment.yml                   # mamba 环境定义
├── environment.lock.yml              # 锁定环境（mamba env export）
├── pyproject.toml                    # 项目元数据 + 工具配置（ruff/pyright/pytest/jupytext）
├── configs/                          # 研究配置（YAML 分层）
│   ├── default.yml
│   ├── equity_research.yml
│   └── fund_research.yml
├── data/                             # 运行时数据，全 gitignored
│   ├── .gitkeep
│   ├── raw/
│   ├── processed/
│   │   └── bars/                     # Parquet 按日期频率分区
│   │       └── 1d/
│   │           └── year=2024/
│   │               └── month=01/
│   │                   └── data.parquet
│   ├── cache/                        # diskcache 本地缓存
│   └── twilight.db                   # SQLite 研究元数据（WAL 模式）
├── docs/                             # 项目文档（架构决策记录 ADR）
│   ├── adr/                          # Architecture Decision Records
│   │   ├── 001-why-polars-over-pandas.md
│   │   ├── 002-why-manual-di.md
│   │   └── 003-parquet-partitioning.md
│   └── setup.md                      # 环境搭建指南
├── notebooks/                        # 研究笔记本，gitignored
│   └── .gitkeep
├── scripts/                          # 一次性脚本、数据迁移、工具脚本
│   └── init_db.py                    # 初始化 SQLite 数据库
├── strategies/                       # 股票策略插件（通过 pluggy 注册）
│   ├── __init__.py
│   └── cross_sectional.py
├── fund_strategies/                  # 基金策略插件（通过 pluggy 注册）
│   ├── __init__.py
│   └── core_satellite.py
├── src/
│   └── twilight/
│       ├── __init__.py
│       ├── core/                     # 契约层：所有模块共享
│       │   ├── __init__.py
│       │   ├── interfaces.py         # typing.Protocol：IDataSource, IStrategy, IFundStrategy
│       │   ├── models.py             # Pydantic v2：Bar, FundNAV, Signal, RebalanceAction, PortfolioState
│       │   ├── events.py             # blinker 信号定义
│       │   ├── config.py             # Pydantic Settings + YAML 分层 + .env
│       │   ├── di.py                 # 手动工厂容器（类型安全，<100 行）
│       │   ├── plugins.py            # pluggy 钩子规范 + 插件管理器
│       │   ├── cache.py              # lru_cache + diskcache 二级缓存
│       │   └── exceptions.py         # 业务异常体系
│       ├── data/                     # 数据采集与存储
│       │   ├── __init__.py
│       │   ├── adapters/             # 适配器模式：第三方库关在笼子里
│       │   │   ├── __init__.py
│       │   │   ├── base.py           # Protocol 定义 + BaseAdapter（熔断/错误计数）
│       │   │   ├── manager.py        # AdapterManager：优先级 + 降级 + 重试
│       │   │   ├── equity/           # A/H 股数据源
│       │   │   │   ├── __init__.py
│       │   │   │   ├── akshare.py
│       │   │   │   ├── tushare.py
│       │   │   │   └── baostock.py
│       │   │   ├── fund/             # 场外基金数据源
│       │   │   │   ├── __init__.py
│       │   │   │   ├── ttfund.py
│       │   │   │   ├── howbuy.py
│       │   │   │   └── eastmoney.py
│       │   │   └── futures/          # 期货数据源（预留接口）
│       │   │       └── placeholder.py
│       │   ├── schemas.py            # pandera DataFrame Schema 校验
│       │   ├── storage.py            # Parquet 分区读写 + SQLite 元数据
│       │   └── pipeline.py           # 采集 -> 校验 -> 清洗 -> 存储 流水线
│       ├── research/                 # 研究层
│       │   ├── __init__.py
│       │   ├── equity/               # A/H 股研究
│       │   │   ├── __init__.py
│       │   │   ├── strategy_base.py
│       │   │   ├── factor_engine.py
│       │   │   └── cross_sectional.py
│       │   ├── fund/                 # 场外基金研究
│       │   │   ├── __init__.py
│       │   │   ├── nav_analyzer.py
│       │   │   ├── style_attribution.py
│       │   │   ├── fund_scorer.py
│       │   │   └── fund_strategy_base.py
│       │   └── futures/              # 期货研究（预留接口）
│       │       └── placeholder.py
│       ├── backtest/                 # 组合回测（非撮合引擎）
│       │   ├── __init__.py
│       │   ├── equity/               # 股票组合回测
│       │   │   ├── __init__.py
│       │   │   ├── engine.py
│       │   │   ├── slippage.py
│       │   │   ├── evaluator.py
│       │   │   └── report.py
│       │   ├── fund/                 # 基金组合回测
│       │   │   ├── __init__.py
│       │   │   ├── engine.py
│       │   │   ├── fee_model.py
│       │   │   └── evaluator.py
│       │   └── futures/              # 期货回测（预留接口）
│       │       └── placeholder.py
│       ├── portfolio/                # 组合簿记（研究用，非交易）
│       │   ├── __init__.py
│       │   ├── equity_book.py
│       │   ├── fund_book.py
│       │   └── futures_book.py       # 期货组合（预留接口）
│       ├── cli/                      # CLI 工具
│       │   ├── __init__.py
│       │   └── main.py               # typer 应用
│       └── monitor/                  # 监控（完全共用）
│           ├── __init__.py
│           ├── logger.py             # loguru 结构化日志
│           ├── dashboard.py          # rich 终端实时面板
│           └── alerter.py            # 数据异常告警、回撤阈值提醒
└── tests/                            # 独立测试目录
    ├── conftest.py                   # 全局 fixtures + pytest 标记注册
    ├── strategies/                   # Hypothesis 自定义策略
    │   ├── bar_strategy.py
    │   ├── nav_strategy.py
    │   └── weight_strategy.py
    ├── factories/                    # factory-boy 测试数据工厂
    │   ├── bar_factory.py
    │   ├── nav_factory.py
    │   └── signal_factory.py
    ├── fixtures/                     # 预置数据文件
    │   ├── equity/
    │   │   ├── bars_normal.parquet
    │   │   ├── bars_limit_up.parquet
    │   │   ├── bars_limit_down.parquet
    │   │   ├── bars_suspended.parquet
    │   │   ├── bars_gap_up.parquet
    │   │   └── bars_rights_issue.parquet
    │   ├── fund/
    │   │   ├── nav_daily_3y.parquet
    │   │   └── fund_info.yml
    │   └── risk/
    │       └── rules_equity.yml
    ├── unit/                         # 单元测试：与 src/ 镜像
    │   ├── test_core/
    │   │   ├── test_interfaces.py
    │   │   ├── models/
    │   │   │   ├── test_bar.py
    │   │   │   ├── test_fund_nav.py
    │   │   │   ├── test_order.py
    │   │   │   ├── test_trade.py
    │   │   │   ├── test_signal.py
    │   │   │   ├── test_rebalance_action.py
    │   │   │   ├── test_position.py
    │   │   │   └── test_portfolio_state.py
    │   │   ├── test_di.py
    │   │   ├── test_config.py
    │   │   ├── test_events.py
    │   │   ├── test_cache.py
    │   │   └── test_plugins.py
    │   ├── test_data/
    │   │   ├── test_storage.py
    │   │   ├── test_schemas.py
    │   │   ├── test_pipeline.py
    │   │   └── adapters/
    │   │       ├── equity/
    │   │       │   ├── test_akshare.py
    │   │       │   ├── test_tushare.py
    │   │       │   └── test_baostock.py
    │   │       ├── fund/
    │   │       │   ├── test_ttfund.py
    │   │       │   ├── test_howbuy.py
    │   │       │   └── test_eastmoney.py
    │   │       └── test_manager.py
    │   ├── test_research/
    │   │   ├── equity/
    │   │   │   ├── test_factor_engine.py
    │   │   │   ├── test_strategy_base.py
    │   │   │   └── test_cross_sectional.py
    │   │   └── fund/
    │   │       ├── test_nav_analyzer.py
    │   │       ├── test_style_attribution.py
    │   │       ├── test_fund_scorer.py
    │   │       └── test_fund_strategy_base.py
    │   ├── test_backtest/
    │   │   ├── equity/
    │   │   │   ├── engine/
    │   │   │   │   ├── test_run.py
    │   │   │   │   ├── test_no_signal.py
    │   │   │   │   ├── test_multiple_signals.py
    │   │   │   │   ├── test_limit_up.py
    │   │   │   │   ├── test_limit_down.py
    │   │   │   │   ├── test_suspension.py
    │   │   │   │   ├── test_t1_rule.py
    │   │   │   │   ├── test_slippage.py
    │   │   │   │   └── test_rights_issue.py
    │   │   │   ├── slippage/
    │   │   │   │   ├── test_fixed.py
    │   │   │   │   ├── test_percentage.py
    │   │   │   │   └── test_volume_weighted.py
    │   │   │   └── evaluator/
    │   │   │       ├── test_sharpe.py
    │   │   │       ├── test_calmar.py
    │   │   │       ├── test_max_drawdown.py
    │   │   │       ├── test_information_ratio.py
    │   │   │       └── test_annual_return.py
    │   │   └── fund/
    │   │       ├── test_engine.py
    │   │       ├── test_fee_model.py
    │   │       └── test_evaluator.py
    │   ├── test_portfolio/
    │   │   ├── test_equity_book.py
    │   │   ├── test_fund_book.py
    │   │   └── test_cash_flow.py
    │   ├── test_cli/
    │   │   └── test_commands.py
    │   └── test_monitor/
    │       ├── test_logger.py
    │       ├── test_dashboard.py
    │       ├── test_alerter.py
    │       └── test_scheduler.py
    ├── integration/                  # 集成测试：跨模块
    │   ├── test_equity_pipeline.py
    │   ├── test_fund_pipeline.py
    │   ├── test_adapter_fallback.py
    │   └── test_data_consistency.py
    ├── e2e/                          # 端到端
    │   ├── test_equity_research_day.py
    │   └── test_fund_research_month.py
    ├── benchmarks/                   # 性能基准
    │   ├── test_factor_perf.py
    │   ├── test_backtest_perf.py
    │   └── test_fund_analysis_perf.py
    └── snapshots/                    # syrupy 快照基准数据
        ├── test_backtest_report.ambr
        └── test_factor_metrics.ambr
```

---

## 三、库的有机结合：适配器模式

**所有第三方库关在 `adapters/` 里，业务代码只依赖 `core/interfaces.py`。**

```
第三方库 -> 适配器（Protocol 实现）-> 统一接口（core/interfaces.py）-> 业务模块
```

### 3.1 环境依赖（environment.yml）

```yaml
name: twilight
channels:
  - conda-forge
  - defaults
dependencies:
  # Python 运行时
  - python=3.11

  # === 核心数据与计算（mamba 预编译二进制）===
  - numpy>=1.26
  - pandas>=2.0             # 仅用于第三方库兼容层（akshare 返回 pandas）
  - polars>=1.0             # 主计算引擎，比 Pandas 快 5-30 倍，内存低 50%+
  - pyarrow>=19.0           # Parquet 读写，Zstd 压缩
  - pydantic>=2.11
  - pydantic-settings>=2.8
  - pyyaml>=6.0

  # === 插件与事件 ===
  - pluggy>=1.5             # 策略插件系统（pytest 同源，核心 <2000 行）
  - blinker>=1.9            # 事件信号（Flask 同源，零学习成本）

  # === 缓存与存储 ===
  - diskcache>=5.6          # L2 磁盘缓存（L1 用内置 functools.lru_cache）
  - sqlite-utils>=3.36      # SQLite schema 管理简化

  # === 数据校验 ===
  - pandera>=0.26           # DataFrame 级 schema 验证（Polars 原生支持）

  # === HTTP（异步数据采集）===
  - httpx>=0.28

  # === CLI ===
  - typer>=0.15

  # === 监控与工具（mamba）===
  - loguru>=0.7             # 结构化日志，自动轮转
  - rich>=13.0              # 终端实时面板
  - schedule>=1.2           # 定时任务
  - tenacity>=8.2           # 自适应重试（指数退避）

  # === 测试工具（mamba）===
  - pytest>=8.0
  - pytest-cov>=5.0         # 覆盖率
  - pytest-xdist>=3.6       # 多进程并行
  - pytest-asyncio>=0.25
  - pytest-mock>=3.14       # Mock 简化
  - pytest-rerunfailures>=15.0  # 失败自动重试（网络测试）
  - hypothesis>=6.100       # 属性测试，穷举边界
  - factory-boy>=3.3        # 测试数据工厂
  - freezegun>=1.5          # 时间冻结
  - responses>=0.25         # HTTP Mock
  - syrupy>=4.6             # 快照测试

  # === Notebook ===
  - jupytext>=1.16          # .ipynb ↔ .py:percent 双向同步

  # === 代码质量（mamba）===
  - ruff>=0.4
  - pyright>=1.1.0
  - pre-commit>=3.7

  # pip 仅用于 mamba 无包的金融数据类库
  - pip
  - pip:
    # A/H 股数据（pip only）
    - akshare>=1.14         # 免费数据，接口偶有变动
    - tushare>=1.3          # 专业数据，复权准确，需 token
    - baostock>=0.8         # 稳定 fallback
```

---

## 四、六大模块详解

### 4.1 Core 模块

#### 依赖注入容器（di.py）

```python
# src/twilight/core/di.py
"""
手动工厂容器 —— 类型安全、<100 行、IDE 友好
当容器超过 20 个 provider 时，考虑迁移到 dependency-injector
"""
from __future__ import annotations
from dataclasses import dataclass, field
from typing import TypeVar, Type, Callable, Any

T = TypeVar("T")

@dataclass
class Container:
    """类型安全的依赖注入容器"""
    _providers: dict[type, Callable[[], Any]] = field(default_factory=dict)
    _singletons: dict[type, Any] = field(default_factory=dict)

    def register(self, interface: type[T], factory: Callable[[], T]) -> None:
        """注册工厂函数"""
        self._providers[interface] = factory

    def register_singleton(self, interface: type[T], instance: T) -> None:
        """注册单例实例"""
        self._singletons[interface] = instance

    def resolve(self, interface: type[T]) -> T:
        """解析依赖：优先单例，其次工厂"""
        if interface in self._singletons:
            return self._singletons[interface]
        if interface in self._providers:
            instance = self._providers[interface]()
            return instance
        raise KeyError(f"No provider registered for {interface.__name__}")

# 全局容器实例
container = Container()
```

#### 事件系统（events.py）

```python
# src/twilight/core/events.py
"""事件信号 —— blinker 实现，零学习成本"""
from blinker import signal
from dataclasses import dataclass
from datetime import datetime

# 定义信号（发布订阅解耦）
data_fetched = signal("data-fetched")
factor_computed = signal("factor-computed")
signal_generated = signal("signal-generated")
backtest_completed = signal("backtest-completed")
rebalance_triggered = signal("rebalance-triggered")

@dataclass
class DataFetchedEvent:
    symbol: str
    source: str
    rows: int
    timestamp: datetime = field(default_factory=datetime.now)

@dataclass
class SignalGeneratedEvent:
    strategy_name: str
    symbol: str
    action: str  # "buy" | "sell"
    weight: float
    timestamp: datetime = field(default_factory=datetime.now)

# 使用示例：
# >>> data_fetched.send(None, event=DataFetchedEvent("000001.SZ", "akshare", 252))
# >>> @data_fetched.connect
# ... def on_data_fetched(sender, event): ...
```

#### 配置管理（config.py）

```python
# src/twilight/core/config.py
"""
配置管理 —— Pydantic Settings + YAML 分层 + .env 覆盖
优先级：环境变量 > .env > local.yaml > default.yaml
"""
from __future__ import annotations
from pathlib import Path
from typing import Literal
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict
import yaml

class DataConfig(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="TWILIGHT_DATA_")
    source: Literal["akshare", "tushare", "baostock"] = "akshare"
    cache_ttl: int = Field(default=3600, description="缓存过期时间(秒)")
    retry_times: int = 3
    concurrency: int = Field(default=10, description="异步采集并发数")

class StorageConfig(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="TWILIGHT_STORAGE_")
    parquet_path: Path = Path("./data/processed")
    sqlite_path: Path = Path("./data/twilight.db")
    compression: Literal["zstd", "lz4", "snappy"] = "zstd"

class TwilightConfig(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="TWILIGHT_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="forbid",
    )
    env: Literal["dev", "test", "prod"] = "dev"
    data: DataConfig = Field(default_factory=DataConfig)
    storage: StorageConfig = Field(default_factory=StorageConfig)

    @classmethod
    def from_yaml(cls, path: str | Path) -> TwilightConfig:
        """从 YAML 文件加载，环境变量仍可覆盖"""
        with open(path) as f:
            data = yaml.safe_load(f) or {}
        return cls(**data)

# 使用：
# config = TwilightConfig.from_yaml("configs/equity_research.yml")
# print(config.data.source)  # 可被 TWILIGHT_DATA_SOURCE 环境变量覆盖
```

#### 插件系统（plugins.py）

```python
# src/twilight/core/plugins.py
"""策略插件系统 —— pluggy 钩子规范"""
from __future__ import annotations
import pluggy

# 钩子标记
hookspec = pluggy.HookspecMarker("twilight")
hookimpl = pluggy.HookimplMarker("twilight")

class StrategySpec:
    """策略插件钩子规范"""

    @hookspec
    def get_strategy(self):
        """返回策略实例"""

    @hookspec(firstresult=True)
    def get_strategy_name(self) -> str:
        """返回策略名称"""

class PluginManager:
    """Twilight 插件管理器"""

    def __init__(self):
        self.pm = pluggy.PluginManager("twilight")
        self.pm.add_hookspecs(StrategySpec)
        # 从 pyproject.toml 的 entry_points 自动发现插件
        self.pm.load_setuptools_entrypoints("twilight.plugins")

    def register(self, plugin) -> None:
        """手动注册插件（开发/测试用）"""
        self.pm.register(plugin)

    def get_all_strategies(self) -> list:
        """获取所有已注册策略"""
        return self.pm.hook.get_strategy()
```

#### 二级缓存（cache.py）

```python
# src/twilight/core/cache.py
"""
二级缓存 —— functools.lru_cache (L1) + diskcache (L2)
零额外依赖（lru_cache 内置），缓存键自动哈希
"""
from __future__ import annotations
import functools
import hashlib
import json
from functools import lru_cache
from typing import Any, Callable
from diskcache import Cache

_disk_cache = Cache("./data/cache")

def disk_cached(ttl: int = 3600):
    """磁盘缓存装饰器（L2），支持 TTL"""
    def decorator(func: Callable) -> Callable:
        @functools.wraps(func)
        def wrapper(*args, **kwargs):
            key = _make_key(func.__name__, args, kwargs)
            if (result := _disk_cache.get(key)) is not None:
                return result
            result = func(*args, **kwargs)
            _disk_cache.set(key, result, expire=ttl)
            return result
        return wrapper
    return decorator

def memory_cached(maxsize: int = 128):
    """内存缓存装饰器（L1），进程内热点数据"""
    def decorator(func: Callable) -> Callable:
        return lru_cache(maxsize=maxsize)(func)
    return decorator

def _make_key(name: str, args: tuple, kwargs: dict) -> str:
    raw = json.dumps({"name": name, "args": args, "kwargs": kwargs},
                     sort_keys=True, default=str)
    return hashlib.sha256(raw.encode()).hexdigest()

# 使用：
# @memory_cached(maxsize=256)          # L1: 热点因子数据
# @disk_cached(ttl=86400)              # L2: 日线数据（1天 TTL）
# def fetch_daily_bars(symbol: str, date: str) -> pl.DataFrame: ...
```

### 4.2 Data 模块

#### 适配器 Protocol（adapters/base.py）

```python
# src/twilight/data/adapters/base.py
from __future__ import annotations
from typing import Protocol, runtime_checkable
from datetime import date
from enum import Enum
import polars as pl

class AdapterStatus(Enum):
    HEALTHY = "healthy"
    DEGRADED = "degraded"
    DOWN = "down"

@runtime_checkable
class IEquityDataSource(Protocol):
    """股票数据源协议 —— 所有适配器必须实现"""
    name: str
    priority: int  # 数字越小优先级越高

    async def fetch_bars(self, symbol: str, start: date, end: date,
                         freq: str = "1d") -> pl.DataFrame: ...

    async def fetch_symbol_list(self) -> pl.DataFrame: ...

@runtime_checkable
class IFundDataSource(Protocol):
    """基金数据源协议"""
    name: str
    priority: int

    async def fetch_nav(self, fund_code: str, start: date, end: date) -> pl.DataFrame: ...

class BaseAdapter:
    """适配器基类 —— 提供熔断和错误计数"""

    def __init__(self):
        self.status = AdapterStatus.HEALTHY
        self._error_count: int = 0
        self._max_errors: int = 5

    @property
    def is_available(self) -> bool:
        return self.status != AdapterStatus.DOWN

    def record_error(self) -> None:
        self._error_count += 1
        if self._error_count >= self._max_errors:
            self.status = AdapterStatus.DOWN

    def record_success(self) -> None:
        self._error_count = max(0, self._error_count - 1)
        if self._error_count == 0:
            self.status = AdapterStatus.HEALTHY
```

#### 适配器管理器（adapters/manager.py）

```python
# src/twilight/data/adapters/manager.py
"""适配器管理器 —— 优先级 + 降级 + tenacity 重试"""
from __future__ import annotations
from typing import Any
import polars as pl
from loguru import logger
from tenacity import retry, stop_after_attempt, wait_exponential, retry_if_exception_type
from .base import IEquityDataSource, IFundDataSource, BaseAdapter

class AdapterManager:
    def __init__(self):
        self._equity_adapters: list[IEquityDataSource] = []
        self._fund_adapters: list[IFundDataSource] = []

    def register_equity(self, adapter: IEquityDataSource) -> None:
        self._equity_adapters.append(adapter)
        self._equity_adapters.sort(key=lambda a: a.priority)

    def register_fund(self, adapter: IFundDataSource) -> None:
        self._fund_adapters.append(adapter)
        self._fund_adapters.sort(key=lambda a: a.priority)

    @retry(
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=1, max=30),
        retry=retry_if_exception_type((ConnectionError, TimeoutError)),
    )
    async def fetch_bars_with_fallback(self, *args, **kwargs) -> pl.DataFrame:
        """带降级和重试的 K 线获取"""
        errors: list[str] = []
        for adapter in self._equity_adapters:
            if isinstance(adapter, BaseAdapter) and not adapter.is_available:
                logger.warning(f"Adapter {adapter.name} is DOWN, skipping")
                continue
            try:
                result = await adapter.fetch_bars(*args, **kwargs)
                if isinstance(adapter, BaseAdapter):
                    adapter.record_success()
                logger.info(f"Fetched bars from {adapter.name}")
                return result
            except Exception as e:
                if isinstance(adapter, BaseAdapter):
                    adapter.record_error()
                errors.append(f"{adapter.name}: {e}")
                logger.error(f"Adapter {adapter.name} failed: {e}")
        raise RuntimeError(f"All adapters failed: {'; '.join(errors)}")
```

#### Akshare 适配器（异步 + tenacity 重试）

```python
# src/twilight/data/adapters/equity/akshare.py
import asyncio
from datetime import date
import polars as pl
import akshare as ak
from ..base import BaseAdapter

class AkshareAdapter(BaseAdapter):
    """akshare 适配器 —— 同步库在线程池中执行"""
    name = "akshare"
    priority = 1  # 最高优先级

    async def fetch_bars(self, symbol: str, start: date, end: date,
                         freq: str = "1d") -> pl.DataFrame:
        loop = asyncio.get_event_loop()
        df = await loop.run_in_executor(
            None,
            lambda: ak.stock_zh_a_hist(
                symbol=symbol, period=freq,
                start_date=start.strftime("%Y%m%d"),
                end_date=end.strftime("%Y%m%d"),
                adjust="qfq",  # 前复权
            ),
        )
        return self._transform(df)

    def _transform(self, df) -> pl.DataFrame:
        """pandas -> Polars，统一字段名"""
        result = pl.from_pandas(df).rename({
            "日期": "date", "开盘": "open", "收盘": "close",
            "最高": "high", "最低": "low",
            "成交量": "volume", "成交额": "amount",
        })
        # A 股特化：标记停牌
        result = result.with_columns(
            ((pl.col("volume") == 0) | (pl.col("close") == 0)).alias("is_suspended")
        )
        return result
```

#### Pandera DataFrame 校验（schemas.py）

```python
# src/twilight/data/schemas.py
"""DataFrame 级 schema 校验 —— 一条语句替代散落各处的 if"""
import pandera.polars as pa
from pandera.polars import Column, Check
import polars as pl

class EquityDailySchema(pa.DataFrameModel):
    """A 股日线数据 Schema"""
    symbol: str = pa.Field(nullable=False)
    date: pl.Date = pa.Field(nullable=False)
    open: float = pa.Field(gt=0)
    high: float = pa.Field(gt=0)
    low: float = pa.Field(gt=0)
    close: float = pa.Field(gt=0)
    volume: int = pa.Field(ge=0)
    amount: float = pa.Field(ge=0, nullable=True)

    @pa.dataframe_check
    def check_ohlc_consistency(cls, df: pl.DataFrame) -> pl.Series:
        """high >= low（OHLC 一致性）"""
        return df["high"] >= df["low"]

    @pa.dataframe_check
    def check_close_in_range(cls, df: pl.DataFrame) -> pl.Series:
        """low <= close <= high"""
        return (df["close"] >= df["low"]) & (df["close"] <= df["high"])

class FundNAVSchema(pa.DataFrameModel):
    """基金净值数据 Schema"""
    code: str = pa.Field(nullable=False)
    date: pl.Date = pa.Field(nullable=False)
    nav: float = pa.Field(gt=0)
    acc_nav: float = pa.Field(gt=0)

    @pa.dataframe_check
    def check_acc_nav_ge_nav(cls, df: pl.DataFrame) -> pl.Series:
        """累计净值 >= 单位净值"""
        return df["acc_nav"] >= df["nav"]

# 使用：
# validated_df = EquityDailySchema.validate(df)  # 不符合即抛 SchemaError
```

#### Parquet 存储（按日期分区）

```python
# src/twilight/data/storage.py
import polars as pl
from pathlib import Path

class ParquetStorage:
    """
    Parquet 存储 —— 按日期频率分区（非 symbol）
    路径格式：data/processed/bars/1d/year=2024/month=01/data.parquet
    不按 symbol 分区：几千只股票 = 几千个小文件，文件系统灾难
    """
    DEFAULT_CONFIG = {
        "compression": "zstd",
        "compression_level": 3,
        "row_group_size": 128_000,
        "statistics": True,  # 启用统计信息（谓词下推）
    }

    def save_partitioned(self, df: pl.DataFrame, base_path: Path,
                         freq: str = "1d") -> None:
        """按 year/month 分区写入"""
        target = base_path / "bars" / freq
        df.write_parquet(target, partition_by=["year", "month"],
                         **self.DEFAULT_CONFIG)

    def load_range(self, base_path: Path, freq: str,
                   start_year: int, end_year: int) -> pl.LazyFrame:
        """Lazy 加载指定年份范围"""
        pattern = base_path / "bars" / freq / "**" / "*.parquet"
        return (
            pl.scan_parquet(str(pattern))
            .filter(pl.col("year") >= start_year)
            .filter(pl.col("year") <= end_year)
        )
```

### 4.3 Research 模块

```python
# src/twilight/research/equity/factor_engine.py
import polars as pl

class FactorEngine:
    """A/H 股因子计算 —— Polars Lazy 模式，流式处理"""

    def compute_momentum(self, lf: pl.LazyFrame, lookback: int = 20) -> pl.LazyFrame:
        return lf.with_columns(
            (pl.col("close") / pl.col("close").shift(lookback).over("symbol") - 1)
            .alias("momentum")
        )

    def compute_rsi(self, lf: pl.LazyFrame, period: int = 14) -> pl.LazyFrame:
        delta = pl.col("close").diff().over("symbol")
        gain = delta.clip(lower_bound=0)
        loss = (-delta).clip(lower_bound=0)
        avg_gain = gain.rolling_mean(period).over("symbol")
        avg_loss = loss.rolling_mean(period).over("symbol")
        rs = avg_gain / avg_loss
        return lf.with_columns((100 - 100 / (1 + rs)).alias("rsi"))

    def compute_all(self, lf: pl.LazyFrame) -> pl.DataFrame:
        """计算所有因子，仅在最后 collect() 一次"""
        result = (
            self.compute_momentum(lf)
            .pipe(self.compute_rsi)
        )
        return result.collect(engine="streaming")  # 流式引擎
```

```python
# src/twilight/research/fund/nav_analyzer.py
class NAVAnalyzer:
    """基金净值分析器"""

    def sharpe_ratio(self, nav: pl.DataFrame, risk_free: float = 0.03) -> float:
        returns = nav["acc_nav"].pct_change().drop_nulls()
        if returns.std() == 0:
            return 0.0  # 零波动率边界处理
        excess = returns - risk_free / 252
        return float(excess.mean() / returns.std() * (252 ** 0.5))

    def max_drawdown(self, nav: pl.DataFrame) -> float:
        cumulative = nav["acc_nav"] / nav["acc_nav"].first()
        peak = cumulative.cum_max()
        drawdown = (cumulative - peak) / peak
        return float(drawdown.min())  # 最大回撤恒 <= 0

    def calmar_ratio(self, nav: pl.DataFrame) -> float:
        mdd = self.max_drawdown(nav)
        if mdd == 0:
            return 0.0
        annual_return = self._annual_return(nav)
        return annual_return / abs(mdd)
```

### 4.4 CLI 模块

```python
# src/twilight/cli/main.py
import typer
from pathlib import Path
from datetime import date
from typing import Optional

app = typer.Typer(
    name="twilight",
    help="晨昏线（Twilight）量化研究系统",
    rich_markup_mode="rich",
)

@app.command()
def fetch(
    symbol: str = typer.Argument(..., help="股票代码，如 000001.SZ"),
    start: Optional[date] = typer.Option(None, "--start", "-s"),
    end: Optional[date] = typer.Option(None, "--end", "-e"),
    source: str = typer.Option("akshare", help="数据源"),
):
    """采集股票历史数据"""
    from twilight.data.pipeline import DataPipeline
    pipeline = DataPipeline()
    result = pipeline.run_fetch(symbol, start, end, source)
    typer.echo(f"✓ 采集完成: {symbol}, {len(result)} 条记录")

@app.command()
def backtest(
    strategy: str = typer.Argument(..., help="策略名称"),
    config: Path = typer.Option("configs/equity_research.yml"),
    output: Path = typer.Option("results/"),
):
    """执行回测"""
    ...

@app.command()
def factor(
    name: str = typer.Argument(..., help="因子名称"),
    universe: str = typer.Option("hs300", help="股票池"),
    plot: bool = typer.Option(False, "--plot", "-p"),
):
    """计算并分析单个因子"""
    ...

@app.command()
def dashboard():
    """启动监控面板"""
    from twilight.monitor.dashboard import Dashboard
    Dashboard().run()

if __name__ == "__main__":
    app()
```

### 4.5 Monitor 模块

```python
# src/twilight/monitor/logger.py
from loguru import logger
import sys

def setup_logger(env: str = "dev"):
    logger.remove()
    if env == "dev":
        logger.add(sys.stdout, level="DEBUG",
                   format="<green>{time:HH:mm:ss}</green> | <level>{level}</level> | {message}")
    else:
        logger.add(sys.stdout, level="INFO",
                   format="{time:YYYY-MM-DD HH:mm:ss} | {level} | {message}")
    logger.add(
        "data/logs/twilight_{time:YYYY-MM-DD}.json",
        rotation="10 MB", retention="30 days", level="DEBUG",
        serialize=True,  # JSON 结构化输出
    )
    return logger

# src/twilight/monitor/dashboard.py
from rich.live import Live
from rich.table import Table

class Dashboard:
    """rich 终端实时面板"""

    def update(self, state: dict):
        table = Table(title="晨昏线研究状态")
        table.add_column("模块", style="cyan")
        table.add_column("状态", style="magenta")
        table.add_row("数据更新", state.get("data_status", "-"))
        table.add_row("回测进度", f"{state.get('backtest_progress', 0):.1%}")
        table.add_row("缓存命中率", f"{state.get('cache_hit_rate', 0):.1%}")
        return table
```

---

## 五、测试架构详解

### 5.1 测试分层（4 层）

| 层级 | 范围 | 速度 | 占比 |
|------|------|------|------|
| Unit | 单函数/单类 | 毫秒 | 65% |
| Integration | 跨模块（内存 SQLite + 真实 Polars） | 百毫秒 | 20% |
| E2E | 完整研究流程 | 秒级 | 5% |
| Benchmark | 性能基准 | 分钟级 | 10% |

> 不设契约测试层：适配器数量 <10 个，集成测试足以覆盖接口契约。

### 5.2 测试工具链

| 工具 | 用途 | 场景 |
|------|------|------|
| `pytest` | 测试框架 | 核心 |
| `pytest-cov` | 覆盖率 | 目标 85%+，核心业务 95%+ |
| `pytest-xdist` | 并行执行 | `-n auto` 加速单元测试 |
| `pytest-mock` | Mock 简化 | 替代 `unittest.mock` 手写 |
| `pytest-rerunfailures` | 失败自动重试 | 网络相关集成测试减少误报 |
| `pytest-asyncio` | 异步测试 | 数据采集层异步适配器测试 |
| `hypothesis` | 属性测试 | 自动生成涨跌停/停牌/分红等边界数据 |
| `factory-boy` | 测试数据工厂 | 批量生成 Bar/FundNAV/Signal |
| `freezegun` | 时间冻结 | 测试 T+1、定时任务 |
| `responses` | HTTP Mock | 拦截 akshare/tushare，不测真实 API |
| `syrupy` | 快照测试 | 回测报告、绩效指标防回归 |

### 5.3 Hypothesis 属性测试（A 股量化场景）

```python
# tests/strategies/bar_strategy.py
from hypothesis import strategies as st
from twilight.core.models import Bar
from datetime import date

# A 股价格：正数，最多 2 位小数
price_strategy = st.floats(min_value=0.01, max_value=9999.99, width=32)
volume_strategy = st.integers(min_value=0, max_value=10_000_000_000)

@st.composite
def bar_strategy(draw):
    """生成符合 A 股规则的 Bar（含涨跌停约束）"""
    open_price = draw(price_strategy)
    low = draw(st.floats(min_value=open_price * 0.9, max_value=open_price, width=32))
    high = draw(st.floats(min_value=open_price, max_value=open_price * 1.1, width=32))
    close = draw(st.floats(min_value=low, max_value=high, width=32))
    return Bar(
        symbol="000001.SZ",
        trade_date=draw(st.dates(min_value=date(2015, 1, 1), max_value=date(2025, 12, 31))),
        open=round(open_price, 2),
        high=round(high, 2),
        low=round(low, 2),
        close=round(close, 2),
        volume=draw(volume_strategy),
    )

@st.composite
def suspended_bar_strategy(draw):
    """停牌日 Bar：volume=0, OHLC 相等"""
    price = draw(price_strategy)
    return Bar(
        symbol="000001.SZ",
        trade_date=draw(st.dates(min_value=date(2015, 1, 1))),
        open=price, high=price, low=price, close=price,
        volume=0,
        is_suspended=True,
    )

@st.composite
def portfolio_weights_strategy(draw, n_assets: int = 10):
    """组合权重：和为 1，非负"""
    raw = [draw(st.floats(min_value=0, max_value=1, width=32)) for _ in range(n_assets)]
    total = sum(raw)
    if total == 0:
        return [1.0 / n_assets] * n_assets
    return [w / total for w in raw]

@st.composite
def nav_series_strategy(draw, min_length: int = 10):
    """基金净值序列：单调递增趋势 + 随机波动 + 分红跳变"""
    import polars as pl
    length = draw(st.integers(min_value=min_length, max_value=500))
    base = 1.0
    navs = []
    for _ in range(length):
        change = draw(st.floats(min_value=-0.05, max_value=0.05, width=32))
        base = max(0.1, base * (1 + change))  # 净值不低于 0.1
        navs.append(round(base, 4))
    return pl.DataFrame({"acc_nav": navs})
```

**典型属性测试示例：**

```python
# 最大回撤不可能为正数
@given(nav_series_strategy())
def test_max_drawdown_is_always_non_positive(nav_df):
    analyzer = NAVAnalyzer()
    assert analyzer.max_drawdown(nav_df) <= 0

# 波动率为零时，夏普比率应返回约定值而非 NaN/Inf
@given(nav_series_strategy(min_length=252))
def test_sharpe_ratio_handles_zero_volatility(nav_df):
    analyzer = NAVAnalyzer()
    result = analyzer.sharpe_ratio(nav_df)
    assert not math.isnan(result) and not math.isinf(result)

# 组合权重之和恒为 1
@given(portfolio_weights_strategy())
def test_weights_always_sum_to_one(weights):
    assert abs(sum(weights) - 1.0) < 1e-9

# 涨停日买入信号应被拦截
@given(suspended_bar_strategy())
def test_buy_at_suspension_is_blocked(bar):
    engine = EquityBacktestEngine(...)
    signals = engine.process_bar(bar)
    buy_signals = [s for s in signals if s.action == "buy"]
    assert len(buy_signals) == 0
```

### 5.4 快照测试

```python
# tests/unit/test_backtest/equity/evaluator/test_sharpe.py
import pytest
from syrupy.assertion import snapshot

def test_backtest_report_snapshot(snapshot):
    """回测报告输出与快照一致"""
    report = BacktestEvaluator().generate_report(sample_result)
    assert report == snapshot  # 首次运行生成基准，后续对比
```

### 5.5 测试文件命名规范

```python
# 差：描述被测对象
def test_bar(): ...

# 好：描述行为
def test_bar_rejects_negative_price(): ...
def test_buy_at_limit_up_is_blocked(): ...
def test_fund_nav_handles_dividend_jump(): ...
```

### 5.6 覆盖率目标

| 模块 | 目标 | 策略 |
|------|------|------|
| `core/` | **95%** | 模型、接口、DI、配置、事件、缓存、插件 — 地基必须全覆盖 |
| `data/adapters/` | **60%** | Mock 第三方库，只测转换逻辑 |
| `data/storage/` | **85%** | 分区读写、WAL、压缩 |
| `data/schemas/` | **90%** | pandera 校验规则 |
| `research/` | **90%** | 因子计算、策略基类 — 数学公式确定性断言 |
| `backtest/equity/` | **90%** | 再平衡引擎、滑点、绩效 — A 股规则每条至少一测 |
| `backtest/fund/` | **85%** | 费率模型、Brinson 归因 |
| `portfolio/` | **85%** | 簿记、盈亏 — 边界条件全覆盖 |
| `monitor/` | **75%** | 日志、面板、告警 — 事件触发路径覆盖 |
| `cli/` | **70%** | 命令注册、参数解析 |
| `futures/` | **0%** | 预留接口，不实现，不测试 |
| 总体 | **85%** | — |

### 5.7 本地验证流程

日常开发验证命令：

```bash
make lint      # ruff + pyright
make test-fast # 单元测试（并行）
make test-cov  # 全量测试 + 覆盖率
```

> 不需要 CI。GitHub Actions 对公开仓库免费，但配置维护有成本。个人项目以本地 `make lint && make test` 为主。

---

## 六、Makefile

```makefile
.PHONY: env env-lock test test-cov test-fast test-unit test-integration test-e2e lint format snapshot-update run-equity run-fund clean

env:
	mamba env create -f environment.yml

env-lock:
	mamba env export --no-builds > environment.lock.yml

test:
	pytest tests/ -q --tb=short

test-cov:
	pytest tests/ \
		--cov=src/twilight \
		--cov-report=term-missing \
		--cov-report=html \
		--cov-fail-under=85

test-fast:
	pytest tests/unit/ -q --tb=short -n auto

test-unit:
	pytest tests/unit/ -q --tb=short

test-integration:
	pytest tests/integration/ -q --tb=short

test-e2e:
	pytest tests/e2e/ -v --tb=short

snapshot-update:
	pytest tests/ --snapshot-update

lint:
	ruff check src/ tests/
	pyright src/  # 类型检查

format:
	ruff format src/ tests/

run-equity:
	python -m twilight.cli.main fetch --help

run-fund:
	python -m twilight.cli.main fetch --help

clean:
	powershell -Command "Get-ChildItem -Recurse -Directory -Filter __pycache__ | Remove-Item -Recurse -Force"
	powershell -Command "Get-ChildItem -Recurse -Filter *.pyc | Remove-Item -Force"
```

---

## 七、pyproject.toml 配置

```toml
[build-system]
requires = ["hatchling"]
build-backend = "hatchling.build"

[project]
name = "twilight"
version = "0.1.0"
description = "晨昏线 - 个人量化研究系统"
requires-python = ">=3.11"

[project.scripts]
twilight = "twilight.cli.main:app"

[project.entry-points."twilight.plugins"]
# 策略插件通过此处注册
cross_sectional = "strategies.cross_sectional:CrossSectionalPlugin"
core_satellite = "fund_strategies.core_satellite:CoreSatellitePlugin"

[tool.ruff]
target-version = "py311"
line-length = 100

[tool.ruff.lint]
select = ["E", "F", "I", "N", "W", "UP", "B", "C4", "SIM"]
ignore = ["E501"]

[tool.pyright]
pythonVersion = "3.11"
pythonPlatform = "Windows"
typeCheckingMode = "strict"
# Pydantic v2 和 Polars 的复杂类型推断由 pyright 原生支持更好
# 相比 mypy，pyright 对 Protocol、泛型、dataclass_transform 的支持更完善
reportMissingTypeStubs = "warning"
reportUnknownMemberType = "warning"
reportUnknownVariableType = "warning"
reportMissingParameterType = "error"
reportMissingReturnType = "error"
# 忽略第三方库缺失的类型存根（akshare、tushare 等无类型）
reportMissingModuleSource = "none"
# 启用基于类型的代码补全和诊断
useLibraryCodeForTypes = true
# 排除 futures 预留目录
exclude = ["**/futures/**", "**/placeholder.py"]

[tool.pytest.ini_options]
asyncio_mode = "auto"
testpaths = ["tests"]
markers = [
    "slow: 标记慢速测试（性能基准等）",
    "network: 标记需要网络的测试",
]

[tool.jupytext]
formats = "ipynb,py:percent"

[tool.coverage.run]
source = ["src/twilight"]
omit = ["*/futures/*", "*/placeholder.py"]

[tool.coverage.report]
fail_under = 85
show_missing = true
```

---

## 八、项目规则与约定

### 8.1 模块边界与导入规则

```
┌─────────────────────────────────────────────────────────────┐
│  导入方向（只能向下，不能向上）                                │
│                                                             │
│  cli/  ->  core/  ->  data/  ->  research/  ->  backtest/    │
│  monitor/  ->  core/                                        │
│  portfolio/  <-  backtest/                                  │
│                                                             │
│  禁止：research 导入 backtest；data 导入 research              │
│  允许：backtest 导入 research（回测需要因子/策略）              │
│  允许：任何模块导入 core/（契约层）                            │
│  允许：adapters/ 只被 data/ 导入                             │
└─────────────────────────────────────────────────────────────┘
```

**具体规则：**
- `core/` 是最底层，任何模块都可以导入它，但它不导入任何业务模块
- `data/` 只被 `research/` 和 `pipeline/` 导入，不主动导入上层
- `research/` 的因子引擎可以被 `backtest/` 导入，但 `research/` 不导入 `backtest/`
- `adapters/` 只被 `data/` 导入，业务代码永远看不到 `akshare`、`tushare` 等第三方库
- `cli/` 可以导入任何模块，但只用于命令分发，不包含业务逻辑

### 8.2 命名约定

| 类型 | 命名 | 示例 |
|------|------|------|
| 模块 | 小写 + 下划线 | `factor_engine.py`, `nav_analyzer.py` |
| 类 | PascalCase | `FactorEngine`, `NAVAnalyzer` |
| 函数/方法 | snake_case | `compute_momentum`, `sharpe_ratio` |
| 常量 | UPPER_SNAKE_CASE | `MAX_RETRY_ATTEMPTS`, `DEFAULT_CACHE_TTL` |
| 私有 | 单下划线前缀 | `_transform`, `_raw_get` |
| 测试文件 | `test_` + 被测对象 + 行为 | `test_bar_rejects_negative_price.py` |
| 测试函数 | `test_` + 行为描述 | `test_buy_at_limit_up_is_blocked` |
| Protocol | `I` + PascalCase | `IDataSource`, `IFundStrategy` |
| 异常 | `Twilight` + 描述 + `Error` | `TwilightDataError`, `TwilightValidationError` |

### 8.3 数据流约定

**LazyFrame 使用规则：**
- `data/storage.py` 的 `load_range()` 返回 `pl.LazyFrame`
- `research/equity/factor_engine.py` 全程保持 Lazy，仅在 `compute_all()` 最后 `collect()`
- `backtest/` 层接收 `pl.DataFrame`（已 collect），不处理 LazyFrame
- 禁止在循环中逐行 `collect()`，每次 `collect()` 必须有明确理由

**Pydantic 模型使用规则：**
- 数据边界（API 输入、配置加载、CLI 参数）用 Pydantic 校验
- 内部计算传递用原生类型（`pl.DataFrame`, `float`, `list`），不包装成 Pydantic 对象
- 事件对象（`DataFetchedEvent`, `SignalGeneratedEvent`）用 `dataclass`，不用 Pydantic（性能）

**Parquet 分区规则：**
- 按 `year/month` 分区，不按 `symbol`（避免数千小文件）
- 每个分区文件控制在 128MB-1GB
- 写入时按 `symbol` 排序，利于谓词下推

### 8.4 异常处理规则

- 适配器层：网络错误用 `tenacity` 重试，重试失败后抛 `TwilightDataError`
- 数据校验层：pandera `SchemaError` 捕获后转换为 `TwilightValidationError`
- 业务层：不捕获通用 `Exception`，只捕获明确的业务异常
- 测试层：`pytest.raises(TwilightValidationError)` 精确匹配异常类型

### 8.5 日志规则

- 开发环境：`logger.debug()` 记录详细数据流
- 研究环境：`logger.info()` 记录关键节点，`logger.bind()` 附加上下文（symbol、strategy）
- 错误：`logger.exception()` 自动捕获堆栈
- 禁止：在循环中高频 `logger.debug()`（性能），用 `logger.bind()` + 外部统计

### 8.6 缓存规则

- 热点数据（最近 100 个 symbol 的因子值）：`@lru_cache(maxsize=256)`
- 日线数据（历史 K 线）：`@disk_cached(ttl=86400)`（1 天）
- 股票列表（变化缓慢）：`@disk_cached(ttl=604800)`（1 周）
- 禁止：缓存 mutable 对象（`pl.DataFrame` 可变，缓存前确认不可变或复制）

### 8.7 测试规则

- 单元测试：全部 Mock，不碰真实 API、不读写真实文件
- 集成测试：内存 SQLite + 预置 parquet fixtures，不碰网络
- E2E 测试：可以碰本地文件系统，不碰网络
- 属性测试：Hypothesis 策略必须覆盖边界（零、负数、空值、极大值）
- 快照测试：回测报告、绩效指标输出用 syrupy 锁定，变更需显式更新

---

## 九、关键纪律

1. **所有第三方库关在 `adapters/` 里**：业务代码只依赖 `core/interfaces.py`，换库零改动
2. **测试文件数量 >= 2x 源码文件**：一个源码模块拆成一个测试包，一个类/方法拆成独立测试文件
3. **Mock 外部依赖，不测第三方库**：不测 akshare 内部逻辑，只测适配器转换是否正确
4. **先写测试，后写实现**（TDD）：接口定义后，先写 `test_xxx.py` 中的 `assert False`，再填充实现
5. **每个 bug 必须对应一个回归测试**：修复前写测试复现，修复后测试通过
6. **期货预留接口，不实现**：`futures/` 下只放占位文件，不投入代码，不测试
7. **每个依赖回答一个问题**：「一个人维护时，这比不用它更好吗？」—— 如果答不上来，去掉它
8. **数据校验在边界处**：适配器输出 + 存储写入时做 pandera 校验，内部计算不做（性能）
9. **缓存策略分层**：热点数据用 `lru_cache`（内存），冷数据用 `diskcache`（磁盘），不混用
10. **本地验证优先**：`make lint && make test` 是日常，不需要 CI

---

> *"晨昏线是光与暗的边界，市场在模糊中转换状态，系统在清晰中捕获信号。*  
> *测试是系统的风控，没有测试，代码就是裸奔的策略。"*

---

> *"晨昏线是光与暗的边界，市场在模糊中转换状态，系统在清晰中捕获信号。*  
> *测试是系统的风控，没有测试，代码就是裸奔的策略。"*

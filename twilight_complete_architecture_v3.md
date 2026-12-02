# 晨昏线（Twilight）— 个人量化研究系统架构 v3

> **晨昏线** = 昼夜分界线，捕捉市场状态转折
> 英文名：Twilight
> 定位：A股量化研究，日线信号，主观日内交易
> 核心：因子研究 + 统计套利 + Barra风控 + 组合优化
> 包管理：**uv**（替代 mamba/conda）

---

## 一、核心决策

| 决策 | 选择 | 理由 |
|------|------|------|
| 包管理 | uv | 所有依赖 PyPI 可装；一个工具搞定 |
| 研究引擎 | Qlib (pyqlib) | 因子表达式、IC分析、模型训练、A股数据开箱即用 |
| 数据计算 | Polars | Barra 横截面计算、数据清洗、去极值 |
| 统计推断 | statsmodels | WLS 回归、Newey-West、Fama-MacBeth |
| 风险模型 | 自研 Barra CNE5 | 无成熟开源库；Polars + statsmodels 实现 |
| 组合优化 | PyPortfolioOpt 封装 | 均值-方差、风险平价；自研 A股约束配置 |
| 回测 | Qlib + 自研 | Qlib 做组合回测；自研单因子分层/成本模型 |
| 信号 | 日线打分排序 | 不做自动交易，输出供主观参考 |
| 交易成本 | 券商差异化配置 | 佣金率、最低5元、印花税、过户费 |
| 数据质量 | 清洗 + 检验 + 门禁 | OHLC一致性、缺失值、异常值检查 |
| 可视化 | Streamlit 本地看板 | 纯 Python，无需前端代码 |
| 质量门禁 | ruff + pyright + pytest | 本地 `make lint && make test` |
| 日志 | loguru | 结构化 JSON，记录全过程 |

---

## 二、研究/生产隔离架构（核心设计）

### 2.1 三阶段生命周期

| 阶段 | 目标 | 能否改模型 | 产物保留 |
|-----|------|-----------|---------|
| 探索 (exploration) | 快速验证想法 | 可以 | 7天自动清理 |
| 验证 (validation) | 样本外测试 | 不能，只评估 | 30天 |
| 生产 (production) | 每日信号输出 | 不能，只运行 | 永久 |

### 2.2 代码共享与隔离

**共享层（基础设施）：**
```
core/        — 类型定义、日志、存储（共享）
data/        — 数据获取、清洗、质检（共享）
factors/     — 因子计算（共享）
research/    — 统计检验工具（共享）
risk/        — Barra 风险模型（共享）
portfolio/   — 组合优化算法（共享）
models/      — 模型定义（共享接口）
```

**隔离层（运行入口）：**
```
strategies/multi_factor/
  ├── research.py    — 研究入口：train() + 回测
  └── production.py  — 生产入口：load() + predict()
```

### 2.3 数据流

```
研究阶段：
  原始数据 → 清洗/质检 → 因子计算 → 模型训练(train) → 回测验证 → 保存模型
                                                          ↓
生产阶段：                                              模型文件
  今日数据 → 清洗/质检 → 因子计算 → 加载模型(load) → 预测(predict) → 组合优化 → 风控检查 → 信号输出
```

### 2.4 物理隔离

```
data/
├── experiments/           # 研究产物（可删除）
│   └── a1b2c3d4/
│       ├── model.pkl      # 模型权重
│       ├── params.yaml    # 参数记录
│       └── report.html    # 回测报告
└── production/            # 生产信号（永久保留）
    └── multi_factor/
        └── 2026-06-21_signal.parquet
```

### 2.5 关键代码示例

```python
# models/base.py — 共享接口
class Model:
    def train(self, data): ...      # 研究阶段调用
    def predict(self, data): ...    # 生产阶段调用
    def save(self, path): ...       # 研究 → 生产交接
    def load(self, path): ...       # 生产加载

# strategies/multi_factor/research.py — 研究入口
def run_research():
    model = Model()
    model.train(training_data)      # 可以训练
    model.save("data/experiments/a1b2c3d4/model.pkl")
    backtest_result = backtest(model)
    return backtest_result

# strategies/multi_factor/production.py — 生产入口
def run_production(date: str):
    model = Model.load("data/experiments/a1b2c3d4/model.pkl")
    predictions = model.predict(today_data)  # 只预测，不训练
    weights = optimize_portfolio(predictions)
    signals = generate_signals(weights)
    return signals
```

---

## 三、完整目录结构

```
twilight/
├── .venv/                       # uv 虚拟环境（gitignore）
├── pyproject.toml               # 项目元数据 + 依赖 + 工具配置
├── uv.lock                      # 锁定依赖版本
├── .python-version              # Python 3.11
├── Makefile                     # make lint / test / data / signal / dashboard
├── config/
│   ├── settings.yaml            # 全局配置
│   └── factors.yaml             # 因子注册表
├── src/twilight/
│   ├── __init__.py
│   ├── main.py                  # typer CLI
│   ├── config.py                # pydantic-settings
│   ├── core/                    # 基础设施（共享）
│   │   ├── types.py             # 共享数据类型
│   │   ├── logger.py            # loguru 配置
│   │   └── storage.py           # Parquet + YAML 读写
│   ├── data/                    # 数据层（共享）
│   │   ├── qlib_init.py
│   │   ├── provider.py
│   │   ├── cache.py
│   │   ├── cleaning/            # 数据清洗
│   │   │   ├── outliers.py
│   │   │   ├── missing.py
│   │   │   ├── duplicates.py
│   │   │   ├── adjustments.py
│   │   │   └── filters.py
│   │   └── quality/             # 质量检验
│   │       ├── checks.py
│   │       ├── report.py
│   │       └── alerts.py
│   ├── factors/                 # 因子库（共享）
│   │   ├── registry.py
│   │   ├── expressions.py
│   │   ├── custom.py
│   │   └── store.py
│   ├── research/                # 统计研究（共享）
│   │   ├── ic_analysis.py
│   │   ├── factor_test.py
│   │   ├── turnover.py
│   │   └── report.py
│   ├── backtest/                # 回测
│   │   ├── single_factor.py
│   │   ├── combined.py
│   │   ├── metrics.py
│   │   ├── costs.py             # 交易成本模型
│   │   └── store.py
│   ├── risk/                    # Barra CNE5
│   │   ├── descriptors.py
│   │   ├── standardize.py
│   │   ├── regression.py
│   │   ├── covariance.py
│   │   ├── attribution.py
│   │   └── store.py
│   ├── models/                  # 预测模型（共享接口）
│   │   ├── base.py              # Model 基类
│   │   ├── train.py
│   │   ├── predict.py
│   │   └── store.py
│   ├── strategies/              # 策略目录（一等公民）
│   │   ├── base.py              # 策略基类 + 生命周期
│   │   ├── registry.py
│   │   ├── multi_factor/        # 多因子选股
│   │   │   ├── config.yaml
│   │   │   ├── research.py      # 研究入口
│   │   │   ├── production.py    # 生产入口
│   │   │   └── signal.py
│   │   └── stat_arb_pairs/      # 统计套利
│   │       ├── config.yaml
│   │       ├── research.py
│   │       ├── production.py
│   │       └── signal.py
│   ├── portfolio/               # 组合管理（共享）
│   │   ├── optimizer.py
│   │   ├── constraints.py
│   │   ├── weights.py
│   │   ├── rebalancer.py
│   │   └── attribution.py
│   ├── signals/                 # 信号输出
│   │   ├── generator.py
│   │   ├── formatter.py
│   │   └── export.py
│   └── dashboard/               # Streamlit 看板
│       ├── app.py
│       ├── pages/
│       │   ├── 01_factor_research.py
│       │   ├── 02_backtest.py
│       │   ├── 03_barra.py
│       │   ├── 04_signals.py
│       │   └── 05_stat_arb.py
│       └── components/
│           ├── chart.py
│           └── table.py
├── tests/
│   ├── conftest.py
│   ├── test_core/
│   ├── test_data/
│   ├── test_factors/
│   ├── test_research/
│   ├── test_backtest/
│   ├── test_risk/
│   ├── test_models/
│   ├── test_strategies/
│   ├── test_portfolio/
│   └── test_signals/
├── notebooks/
│   ├── factor_exploration/
│   ├── model_experiments/
│   └── signal_review/
└── data/                        # gitignore
    ├── qlib_data/
    ├── factors/
    ├── experiments/             # 研究产物
    ├── barra/
    ├── models/
    ├── backtest/
    ├── production/              # 生产信号
    └── signals/
```

---

## 四、依赖清单

```toml
[project]
name = "twilight"
requires-python = ">=3.11"
dependencies = [
    "pyqlib",            # Qlib 研究引擎
    "polars",            # 数据计算
    "numpy", "pandas", "scipy",
    "statsmodels",       # 统计推断
    "scikit-learn",
    "lightgbm",          # 默认模型
    "matplotlib",
    "typer",             # CLI
    "rich",              # 终端表格
    "pydantic-settings", # 配置
    "streamlit",         # 看板
    "plotly",            # 交互图表
    "pypfopt",          # 组合优化
]

[project.optional-dependencies]
dev = ["ruff", "pyright", "pytest", "pytest-cov", "hypothesis"]

[tool.uv]
dev-dependencies = ["ruff", "pyright", "pytest", "pytest-cov", "hypothesis"]
```

---

## 五、CLI 工作流

```bash
# 研究阶段
uv run twilight experiment create --strategy=multi_factor --stage=exploration
uv run twilight run --experiment-id=a1b2c3d4        # 内部调用 research.py，可 train

# 验证阶段
uv run twilight experiment promote a1b2c3d4 --to=validation
uv run twilight run --experiment-id=a1b2c3d4        # 调用 production.py，只 predict

# 生产阶段
uv run twilight experiment promote a1b2c3d4 --to=production
uv run twilight signal --experiment-id=a1b2c3d4     # 每日信号

# 数据
uv run twilight data clean --source=akshare
uv run twilight data quality-check --date=2026-06-21

# 看板
uv run streamlit run src/twilight/dashboard/app.py
```

---

## 六、关键纪律

1. **生产代码禁止调用 train()** — 只能 load() + predict()
2. **实验产物 7 天自动清理** — 防止磁盘爆炸
3. **质量检查未通过阻断下游** — 脏数据不进模型
4. **每个策略独立目录** — 增删不影响其他
5. **模型文件是研究到生产的唯一交接物** — 参数、代码、数据版本全记录

# quant-handbook 知识框架索引（Twilight 工作区）

> **定位**：《量化研究手册》（QuantMLResearch/quant-handbook，2026-10-29 提交 29665c7）是本项目量化开发的**高优先级参考框架**。用户明确要求：除非有非常确信的证据证明其谬误，量化设计与实现一律以该框架为准。
>
> **双落位**：
> - 本地全量源码：`F:\Code\quant-handbook`（git clone，90 文件，31 讲 md + 41 个 py 示例 + 离线测试）
> - QMind 知识库：「散户能力边界下的量化选股与风控策略」→ `quant-handbook（QuantMLResearch）`，36 篇 Markdown 按模块分目录，全部可检索
>
> **边界声明**：该手册是教学/工程框架，示例数据是合成的；其方法论（时点一致性、摩擦建模、防泄漏）是结论级规范，但其示例代码与参数不是生产收益承诺。

## 模块 → Twilight 代码映射

| 手册模块 | 对应 Twilight 包 | 用途 |
| --- | --- | --- |
| M1 工程与认知（1–4 讲） | `twilight.core` + 全局 | 技术栈选型（uv/Polars/DuckDB/Parquet）、回测四大死因、数据落库 |
| M2 数据工程与 PIT（5–8 讲） | `twilight.data` | 复权、动态股票池、PIT 财报对齐、行业分类版本、PIT 检索引擎 |
| M3 特征与因子挖掘（9–13 讲） | `twilight.factors` + `twilight.signals` | 量价/基本面/高频低频化因子、预处理四步法、正交化 |
| M4 因子评估与验证（14–17 讲） | `twilight.research` | IC/RankIC/ICIR、分层回测、Alpha 衰减、假因子排查 |
| M5 金融机器学习（18–22 讲） | `twilight.models` | Purged CV、LightGBM 排序、SHAP、深度学习边界、选股流水线 |
| M6 风险模型与优化（23–26 讲） | `twilight.risk` + `twilight.portfolio` | Barra 结构化风险、cvxpy 组合优化、换手约束、RP/HRP |
| M7 全真回测与执行（27–29 讲） | `twilight.backtest` | 向量化 vs 事件驱动、交易摩擦、涨跌停/停牌/分红撮合 |
| M8 绩效归因与监控（30–31 讲） | `twilight.dashboard` | Brinson/Barra 归因、TE 监控、三级熔断、PSI 漂移预警 |

## 全书硬规则（设计决策时先对照，违者需举证）

1. **时点一致性是一切的前提**：任何历史时点 t 只能使用 t 时刻已可得的数据。财报用「公告日」而非「报告期」对齐（join_asof），修订版本按可用时刻选择（第 6、8 讲）。
2. **回测四大死因**必查：前瞻偏差（含全样本标准化泄漏）、幸存者偏差（静态池伪超额）、不可成交撮合（一字板伪胜率）、过拟合/数据窥探（DSR/PBO 检验）（第 2 讲）。
3. **动态 Universe**：上市天数过滤、ST/退市风险剔除、停牌处理，产出逐日可重建的 Trading Mask（第 5 讲）。
4. **因子预处理四步法**：去极值（MAD 优先）→ 缺失处理 → 截面 Z-Score → 行业/市值 WLS 中性化；变换参数只能用训练段拟合（第 12 讲）。
5. **因子评估不用固定门槛**：IC/ICIR 无通用"优秀线"，必须报效应大小 + 不确定性（HAC t 值、样本长度、自相关、多重试验、样本外）（第 14 讲）。高 IC 不等于可交易收益（第 15、17 讲）。
6. **时序 CV 必须 Purged + Embargoed**，普通 K-Fold 在量化中是致命毒药（第 18 讲）。
7. **排序分数不能直送优化器**：先经样本外成熟标签校准成预期收益，再接组合优化；训练/验证/校准/测试时间物理隔离（第 22 讲）。
8. **回测双架构分工**：向量化用于因子粗筛，事件驱动（复式记账：现金/持仓/订单守恒）用于精细仿真（第 27 讲）。
9. **交易摩擦必须全真**：线性税费 + 平方根冲击；涨跌停开盘保守拒单，不读当日高低价；停牌成为死仓；分红送转四时点状态机（第 28、29 讲）。
10. **归因与监控闭环**：Brinson + Barra 因子归因须与账户损益闭合；TE、风格暴露、相对净值三级熔断（带滞回）；PSI 只作预警，不能单独证明概念漂移或触发重训（第 30、31 讲）。

## 逐讲索引

本地路径前缀 `F:\Code\quant-handbook\`；QMind 目录前缀 `quant-handbook（QuantMLResearch）\`。

### 00-总览与学习路径（5 篇）
| 文件 | 定位 |
| --- | --- |
| README.md | 项目总览、31 讲-源码映射、快速上手、PIT 数据契约规范、工程边界 |
| index.md | VitePress 站点入口 |
| learning_path.md | 能力拆解、入门自测、逐章深化标准、三个毕业项目（中证1000指增 / 高频L2选股 / 中性对冲） |
| syllabus.md | 课程全景路线图与 31 讲大纲 |
| resources.md | 教材/课程/数据/工具公开资源导读 |

### M1-工程与认知（4 讲）
| 讲 | 文件 | 要点 |
| --- | --- | --- |
| 1 | module_01/01_ashare_quant_landscape.md | A 股量化策略谱系（指增/中性/T0/CTA）、T+1 与涨跌停物理红线、FLAM 成本测算 |
| 2 | module_01/02_backtest_pitfalls.md | 回测四大死因、Pre-Flight 自检清单 |
| 3 | module_01/03_modern_quant_stack.md | uv + Polars + DuckDB + 分区 Parquet 数据湖 |
| 4 | module_01/04_data_acquisition_pipeline.md | 多源数据接入、复权机制、增量落库与原子写入 |

### M2-数据工程与PIT（4 讲）
| 讲 | 文件 | 要点 |
| --- | --- | --- |
| 5 | module_02/05_universe_filtering.md | 动态股票池过滤漏斗与 Trading Mask |
| 6 | module_02/06_pit_financials.md | PIT 财报三时间戳、四月大堵车、版本更正 |
| 7 | module_02/07_industry_classification.md | 申万/中信体系、2021 改版未来函数、哑变量陷阱 |
| 8 | module_02/08_pit_engine_practice.md | PIT 检索引擎契约与时间穿梭渗透测试 |

### M3-特征与因子挖掘（5 讲）
| 讲 | 文件 | 要点 |
| --- | --- | --- |
| 9 | module_03/09_price_volume_factors.md | 动量/反转/波动/流动性五大类量价因子（Polars 向量化） |
| 10 | module_03/10_fundamental_factors.md | EP/BP/ROE 杜邦、SUE、低估值陷阱 |
| 11 | module_03/11_high_freq_to_low_freq.md | OFI、聪明钱、高频快照低频聚合 |
| 12 | module_03/12_factor_preprocessing_pipeline.md | 工业级四步法 |
| 13 | module_03/13_factor_orthogonalization.md | 施密特/对称正交化、大类因子合成 |

### M4-因子评估与验证（4 讲）
| 讲 | 文件 | 要点 |
| --- | --- | --- |
| 14 | module_04/14_factor_ic_metrics.md | Pearson vs Spearman、ICIR、Newey-West HAC |
| 15 | module_04/15_quantile_and_monotonicity.md | 分层回测、单调性评分、多空利差 vs 多头超额分离 |
| 16 | module_04/16_turnover_and_alpha_decay.md | 两种换手口径、Alpha 半衰期指数拟合 |
| 17 | module_04/17_fake_alpha_forensics.md | 市值寄生、涨停可交易性、容量审计三案例 |

### M5-金融机器学习（5 讲）
| 讲 | 文件 | 要点 |
| --- | --- | --- |
| 18 | module_05/18_financial_cv_purging_embargo.md | Purging/Embargoing、CPCV |
| 19 | module_05/19_lightgbm_catboost_ranking.md | LambdaMART 排序、Walk-forward 滚训 |
| 20 | module_05/20_shap_interpretability.md | TreeSHAP、三层解释架构、对抗验证 |
| 21 | module_05/21_deep_learning_boundaries.md | 样本量幻觉、深度模型边界（做特征提取器而非直接预测） |
| 22 | module_05/22_ml_stock_selection_pipeline.md | 端到端流水线、排序→收益校准→权重 |

### M6-风险模型与优化（4 讲）
| 讲 | 文件 | 要点 |
| --- | --- | --- |
| 23 | module_06/23_barra_risk_model_architecture.md | Barra/CNE5 十大风格、受限 WLS、偏差统计量与 MRAD |
| 24 | module_06/24_cvxpy_portfolio_optimization.md | 指增优化建模、Barra 低维加速、Clarabel/OSQP/MOSEK 选型 |
| 25 | module_06/25_turnover_constraints_and_costs.md | 摩擦凸函数化、换手-超额帕累托前沿 |
| 26 | module_06/26_risk_parity_and_hrp.md | ERC、HRP、四大配置方案对比 |

### M7-全真回测与执行（3 讲）
| 讲 | 文件 | 要点 |
| --- | --- | --- |
| 27 | module_07/27_vectorized_vs_event_driven_backtest.md | 双架构权衡、复式记账状态机 |
| 28 | module_07/28_transaction_friction_and_market_impact.md | 显性规费+平方根冲击、AUM 容量测算 |
| 29 | module_07/29_matching_rules_limits_suspensions.md | 涨跌停/2%价格笼子/停牌盯市/分红四阶段 |

### M8-绩效归因与监控（2 讲）
| 讲 | 文件 | 要点 |
| --- | --- | --- |
| 30 | module_08/30_performance_attribution_brinson_barra.md | Brinson-Fachler、Carino 多期链接、FMCAR 风险归因 |
| 31 | module_08/31_live_monitoring_risk_dashboard.md | TE 漂移、CNE5 精度检验、三级熔断、PSI |

## 开发时的使用方式

1. 改数据层 → 先查第 3/4/5/6/8 讲；新因子 → 先查第 9–13 讲并跑第 14–17 讲评估链；改模型 → 第 18–22 讲；改组合 → 第 23–26 讲；改回测/撮合 → 第 27–29 讲；改监控 → 第 30–31 讲。
2. 细节精确检索走 QMind 知识库（`quant-handbook（QuantMLResearch）` 目录）；工程实现与可运行示例走本地 `F:\Code\quant-handbook\examples\lecture_XX_*.py`。
3. 与框架冲突的设计必须给出可复现的反证实验（第 17 讲方法论），否则按框架执行。

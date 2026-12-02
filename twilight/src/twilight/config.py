"""pydantic-settings 配置管理。

从 config/settings.yaml 加载配置，支持环境变量覆盖。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml
from pydantic import Field
from pydantic_settings import BaseSettings

# 项目根目录（pyproject.toml 所在位置）
PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
CONFIG_DIR = PROJECT_ROOT / "config"
DATA_DIR = PROJECT_ROOT / "data"


class QlibConfig(BaseSettings):
    """Qlib 相关配置。"""

    provider_uri: str = str(DATA_DIR / "qlib_data")
    region: str = "cn"
    expression_cache: bool = True


class BrokerConfig(BaseSettings):
    """券商交易成本配置。"""

    name: str = "东方财富"
    commission_rate: float = 0.00025  # 万2.5
    commission_min: float = 5.0  # 最低5元
    stamp_tax_rate: float = 0.0005  # 印花税（卖出）
    transfer_fee_rate: float = 0.00001  # 过户费
    slippage_rate: float = 0.001  # 滑点


class BarraConfig(BaseSettings):
    """Barra CNE5 参数。"""

    style_factors: list[str] = Field(
        default_factory=lambda: [
            "Size",
            "Beta",
            "Momentum",
            "ResidualVolatility",
            "NonLinearSize",
            "BookToPrice",
            "Liquidity",
            "EarningsYield",
            "Growth",
            "Leverage",
        ]
    )
    industry_count: int = 28  # 申万一级行业数
    half_life: int = 90  # 指数加权半衰期（天）
    winsorize_std: float = 3.0  # 去极值标准差倍数


class IfindConfig(BaseSettings):
    """同花顺 iFinD MCP 取数配置。

    令牌不进仓库：传输复用 ifind-finance-data skill 的 call-node.js，
    密钥由该 skill 自己的 mcp_config.json 持有，这里只记录 skill 目录位置。
    """

    skill_dir: Path = Path("C:/Users/G/.qoder-cn/skills/ifind-finance-data")
    node_bin: str = "node"
    # 并发上限按权益分档：免费 2/s、个人版 5/s、企业版 10/s（见 skill SKILL.md）。
    # 默认按最保守的免费档，确认权益后再改。
    rate_limit_per_second: float = 2.0
    # get_stock_performance 单次 markdown 应答硬上限 100 行（2026-11-04 实测），
    # 超限服务端返回「以下为部分数据」静默抽样，必须按此约束切窗口。
    performance_max_rows: int = 100
    daily_max_symbols: int = 5
    highfreq_max_symbols: int = 10
    highfreq_interval_minutes: int = 60
    request_timeout_seconds: int = 60
    retry_attempts: int = 3
    max_consecutive_failures: int = 10


class DataConfig(BaseSettings):
    """数据层配置。"""

    data_dir: Path = DATA_DIR
    qlib: QlibConfig = Field(default_factory=QlibConfig)
    ifind: IfindConfig = Field(default_factory=IfindConfig)
    default_frequency: str = "daily"
    # 股票池过滤
    exclude_st: bool = True
    exclude_new_days: int = 60  # 上市不满N天排除
    exclude_suspended: bool = True


class Settings(BaseSettings):
    """全局配置入口。"""

    project_root: Path = PROJECT_ROOT
    data: DataConfig = Field(default_factory=DataConfig)
    barra: BarraConfig = Field(default_factory=BarraConfig)
    brokers: list[BrokerConfig] = Field(
        default_factory=lambda: [
            BrokerConfig(name="东方财富", commission_rate=0.00025),
            BrokerConfig(name="国金证券", commission_rate=0.00025),
        ]
    )
    default_broker: str = "东方财富"
    # 资金规模
    capital: float = 100_000.0  # 默认10万
    max_positions: int = 20  # 最大持仓数
    # 日志
    log_level: str = "INFO"
    log_dir: Path = DATA_DIR / "logs"

    model_config = {"env_prefix": "TWILIGHT_"}


def load_settings(config_path: Path | None = None) -> Settings:
    """加载配置。

    优先从 YAML 文件加载，环境变量可覆盖。
    """
    if config_path is None:
        config_path = CONFIG_DIR / "settings.yaml"

    overrides: dict[str, Any] = {}
    if config_path.exists():
        with open(config_path, encoding="utf-8") as f:
            overrides = yaml.safe_load(f) or {}

    return Settings(**overrides)


# 全局单例（延迟初始化）
_settings: Settings | None = None


def get_settings() -> Settings:
    """获取全局配置单例。"""
    global _settings
    if _settings is None:
        _settings = load_settings()
    return _settings

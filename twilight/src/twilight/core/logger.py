"""loguru 日志配置。

结构化 JSON 日志，支持文件轮转和控制台彩色输出。
"""

from __future__ import annotations

import sys
from pathlib import Path

from loguru import logger

# 移除默认 handler
logger.remove()

# 控制台输出（彩色、人类可读）
logger.add(
    sys.stderr,
    format=(
        "<green>{time:YYYY-MM-DD HH:mm:ss}</green> | "
        "<level>{level: <8}</level> | "
        "<cyan>{name}</cyan>:<cyan>{function}</cyan>:<cyan>{line}</cyan> - "
        "<level>{message}</level>"
    ),
    level="INFO",
    colorize=True,
)


def setup_file_logging(log_dir: Path, level: str = "DEBUG") -> None:
    """配置文件日志（结构化 JSON，按天轮转）。

    Args:
        log_dir: 日志目录
        level: 最低记录级别
    """
    log_dir.mkdir(parents=True, exist_ok=True)
    logger.add(
        log_dir / "twilight_{time:YYYY-MM-DD}.jsonl",
        format="{message}",
        level=level,
        rotation="00:00",
        retention="30 days",
        serialize=True,  # 结构化 JSON
        enqueue=True,  # 线程安全
    )


__all__ = ["logger", "setup_file_logging"]

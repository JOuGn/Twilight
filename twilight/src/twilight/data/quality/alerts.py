"""异常告警（loguru）。"""

from __future__ import annotations

from twilight.core.logger import logger


def alert_critical(check_name: str, message: str) -> None:
    """严重告警：数据质量关键检查失败。"""
    logger.critical(f"[数据告警] {check_name}: {message}")


def alert_warning(check_name: str, message: str) -> None:
    """警告：数据质量非关键问题。"""
    logger.warning(f"[数据警告] {check_name}: {message}")


def alert_data_gap(symbol: str, expected_date: str) -> None:
    """数据缺失告警。"""
    logger.warning(f"[数据缺失] {symbol}: 预期 {expected_date} 无数据")

"""Qlib 初始化封装。"""

from __future__ import annotations

from pathlib import Path

from twilight.core.logger import logger


def init_qlib(provider_uri: str | Path | None = None, region: str = "cn") -> None:
    """初始化 Qlib 数据引擎。

    Args:
        provider_uri: Qlib 数据目录路径
        region: 市场区域（cn=中国A股）
    """
    import qlib

    if provider_uri is None:
        from twilight.config import get_settings

        settings = get_settings()
        provider_uri = settings.data.qlib.provider_uri

    qlib.init(provider_uri=str(provider_uri), region=region)
    logger.info(f"Qlib 初始化完成: provider_uri={provider_uri}, region={region}")

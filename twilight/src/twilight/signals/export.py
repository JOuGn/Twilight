"""信号导出（CSV/Excel）。"""

from __future__ import annotations

from pathlib import Path

from twilight.core.logger import logger
from twilight.core.types import SignalBatch


def export_csv(batch: SignalBatch, output_path: Path) -> Path:
    """导出信号为 CSV。"""
    df = batch.to_polars()
    output_path.parent.mkdir(parents=True, exist_ok=True)
    df.write_csv(output_path)
    logger.info(f"信号导出 CSV: {output_path}")
    return output_path


def export_excel(batch: SignalBatch, output_path: Path) -> Path:
    """导出信号为 Excel。"""
    df = batch.to_polars()
    output_path.parent.mkdir(parents=True, exist_ok=True)
    df.write_excel(output_path)
    logger.info(f"信号导出 Excel: {output_path}")
    return output_path

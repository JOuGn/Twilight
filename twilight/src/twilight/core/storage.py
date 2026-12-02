"""研究产物读写：Parquet 数据 + YAML 元数据。

统一的存储接口，所有模块通过此模块持久化产物。
"""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any

import polars as pl
import yaml

from twilight.core.logger import logger


class Storage:
    """研究产物存储管理器。

    目录约定：
        data/factors/          因子值 Parquet（按日期分区）
        data/experiments/      实验产物（按日期+实验ID）
        data/models/           模型权重
        data/backtest/         回测结果
        data/production/       生产信号（永久保留）
        data/barra/            Barra 中间产物
    """

    def __init__(self, data_dir: Path) -> None:
        self.data_dir = data_dir
        self.data_dir.mkdir(parents=True, exist_ok=True)

    # ─── Parquet 读写 ────────────────────────────────────────────────────

    def write_parquet(self, df: pl.DataFrame, relative_path: str | Path) -> Path:
        """写入 Parquet 文件。

        Args:
            df: Polars DataFrame
            relative_path: 相对于 data_dir 的路径

        Returns:
            写入的完整路径
        """
        path = self.data_dir / relative_path
        path.parent.mkdir(parents=True, exist_ok=True)
        df.write_parquet(path)
        logger.debug(f"写入 Parquet: {path} ({df.height} 行)")
        return path

    def read_parquet(self, relative_path: str | Path) -> pl.DataFrame:
        """读取 Parquet 文件。"""
        path = self.data_dir / relative_path
        if not path.exists():
            raise FileNotFoundError(f"Parquet 文件不存在: {path}")
        df = pl.read_parquet(path)
        logger.debug(f"读取 Parquet: {path} ({df.height} 行)")
        return df

    def write_partitioned(
        self,
        df: pl.DataFrame,
        relative_dir: str | Path,
        partition_by: list[str],
    ) -> Path:
        """按分区写入 Parquet（Hive 分区格式）。

        Args:
            df: 数据
            relative_dir: 目标目录
            partition_by: 分区列名列表
        """
        path = self.data_dir / relative_dir
        path.mkdir(parents=True, exist_ok=True)
        df.write_parquet(path, partition_by=partition_by)
        logger.debug(f"写入分区 Parquet: {path} (分区: {partition_by})")
        return path

    # ─── YAML 元数据 ─────────────────────────────────────────────────────

    def write_yaml(self, data: dict[str, Any], relative_path: str | Path) -> Path:
        """写入 YAML 元数据。"""
        path = self.data_dir / relative_path
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            yaml.dump(data, f, allow_unicode=True, default_flow_style=False, sort_keys=False)
        logger.debug(f"写入 YAML: {path}")
        return path

    def read_yaml(self, relative_path: str | Path) -> dict[str, Any]:
        """读取 YAML 元数据。"""
        path = self.data_dir / relative_path
        if not path.exists():
            raise FileNotFoundError(f"YAML 文件不存在: {path}")
        with open(path, encoding="utf-8") as f:
            data = yaml.safe_load(f)
        return data or {}

    # ─── 实验追踪 ────────────────────────────────────────────────────────

    def experiment_dir(self, experiment_id: str, dt: date | None = None) -> Path:
        """获取实验目录路径。

        格式: data/experiments/{date}/{experiment_id}/
        """
        if dt is None:
            dt = date.today()
        path = self.data_dir / "experiments" / dt.isoformat() / experiment_id
        path.mkdir(parents=True, exist_ok=True)
        return path

    def save_experiment(
        self,
        experiment_id: str,
        params: dict[str, Any],
        metrics: dict[str, Any] | None = None,
        artifacts: dict[str, pl.DataFrame] | None = None,
        dt: date | None = None,
    ) -> Path:
        """保存完整实验产物。

        Args:
            experiment_id: 实验 ID
            params: 参数记录
            metrics: 指标记录
            artifacts: 数据产物（名称 -> DataFrame）
            dt: 日期（默认今天）

        Returns:
            实验目录路径
        """
        exp_dir = self.experiment_dir(experiment_id, dt)

        # 参数
        self.write_yaml(params, exp_dir.relative_to(self.data_dir) / "params.yaml")

        # 指标
        if metrics:
            import json

            metrics_path = exp_dir / "metrics.json"
            with open(metrics_path, "w", encoding="utf-8") as f:
                json.dump(metrics, f, ensure_ascii=False, indent=2, default=str)

        # 数据产物
        if artifacts:
            for name, df in artifacts.items():
                df.write_parquet(exp_dir / f"{name}.parquet")

        logger.info(f"实验保存完成: {exp_dir}")
        return exp_dir

    # ─── 生产信号 ────────────────────────────────────────────────────────

    def save_production_signal(
        self,
        strategy: str,
        df: pl.DataFrame,
        dt: date | None = None,
    ) -> Path:
        """保存生产信号（永久保留）。

        格式: data/production/{strategy}/{date}_signal.parquet
        """
        if dt is None:
            dt = date.today()
        rel_path = Path("production") / strategy / f"{dt.isoformat()}_signal.parquet"
        return self.write_parquet(df, rel_path)

    # ─── 工具方法 ────────────────────────────────────────────────────────

    def exists(self, relative_path: str | Path) -> bool:
        """检查路径是否存在。"""
        return (self.data_dir / relative_path).exists()

    def list_experiments(self, dt: date | None = None) -> list[str]:
        """列出某日的所有实验 ID。"""
        if dt is None:
            dt = date.today()
        exp_base = self.data_dir / "experiments" / dt.isoformat()
        if not exp_base.exists():
            return []
        return [d.name for d in exp_base.iterdir() if d.is_dir()]

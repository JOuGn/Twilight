"""模型持久化（YAML 元数据 + 权重文件）。"""

from __future__ import annotations

from pathlib import Path

from twilight.core.logger import logger
from twilight.core.storage import Storage


class ModelStore:
    """模型文件管理。

    存储路径: data/models/{strategy}/{model_id}.yaml
    """

    def __init__(self, storage: Storage) -> None:
        self.storage = storage

    def model_path(self, strategy: str, model_id: str) -> Path:
        """获取模型文件路径。"""
        return self.storage.data_dir / "models" / strategy / f"{model_id}.yaml"

    def list_models(self, strategy: str) -> list[str]:
        """列出某策略的所有模型。"""
        model_dir = self.storage.data_dir / "models" / strategy
        if not model_dir.exists():
            return []
        return [f.stem for f in model_dir.glob("*.yaml")]

    def delete_model(self, strategy: str, model_id: str) -> None:
        """删除模型文件。"""
        path = self.model_path(strategy, model_id)
        if path.exists():
            path.unlink()
            logger.info(f"模型删除: {path}")

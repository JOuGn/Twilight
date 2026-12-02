"""分区清单：每个 Parquet 分区的完整性与来源记录。

损坏只有先被记录下来才可能被发现。manifest 是数据层唯一的完整性事实源，
自身也走原子写入，因此不会出现"清单写了一半"的状态。
"""

from __future__ import annotations

import hashlib
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, ConfigDict, Field

from twilight.core.atomic import atomic_write_bytes

CHECKSUM_ALGORITHM = "blake2b"
MANIFEST_VERSION = 1


def checksum_file(path: Path) -> str:
    """返回 "blake2b:<hexdigest>"。"""
    with Path(path).open("rb") as fh:
        digest = hashlib.file_digest(fh, CHECKSUM_ALGORITHM).hexdigest()
    return f"{CHECKSUM_ALGORITHM}:{digest}"


@dataclass(frozen=True)
class PartitionRecord:
    """一个分区的落盘事实。"""

    dataset: str
    partition: str
    file: str
    rows: int
    bytes: int
    checksum: str
    source: str
    schema_version: int
    written_at: str
    issues: tuple[str, ...] = field(default_factory=tuple)

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["issues"] = list(self.issues)
        return data

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> PartitionRecord:
        payload = dict(data)
        payload["issues"] = tuple(payload.get("issues") or ())
        return cls(**payload)


class PartitionRecordModel(BaseModel):
    """manifest 回读契约：与 PartitionRecord 字段一一对应，多字段/类型漂移即拒。

    manifest 是数据层唯一的完整性事实源，回读必须比 dataclass 构造更严；
    写入侧同样过一遍本模型，保证"写得出就一定读得回"。
    """

    model_config = ConfigDict(extra="forbid", strict=True)

    dataset: str
    partition: str
    file: str
    rows: int = Field(ge=0)
    bytes: int = Field(ge=0)
    checksum: str = Field(pattern=r"^blake2b:[0-9a-f]{128}$")
    source: str
    schema_version: int
    written_at: str
    issues: list[str] = Field(default_factory=list)

    def to_record(self) -> PartitionRecord:
        return PartitionRecord(
            dataset=self.dataset,
            partition=self.partition,
            file=self.file,
            rows=self.rows,
            bytes=self.bytes,
            checksum=self.checksum,
            source=self.source,
            schema_version=self.schema_version,
            written_at=self.written_at,
            issues=tuple(self.issues),
        )


class ManifestFileModel(BaseModel):
    """manifest 文件顶层结构。"""

    model_config = ConfigDict(extra="forbid", strict=True)

    version: int = MANIFEST_VERSION
    datasets: dict[str, dict[str, PartitionRecordModel]] = Field(default_factory=dict)


def utc_now_stamp() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


class Manifest:
    """datasets -> partition -> PartitionRecord 的持久化视图。"""

    def __init__(self, path: Path) -> None:
        self.path = Path(path)

    def _load(self) -> ManifestFileModel:
        if not self.path.exists():
            return ManifestFileModel()
        with self.path.open(encoding="utf-8") as fh:
            data = yaml.safe_load(fh) or {}
        return ManifestFileModel.model_validate(data)

    def _dump(self, data: ManifestFileModel) -> None:
        payload = yaml.safe_dump(
            data.model_dump(), allow_unicode=True, sort_keys=True
        ).encode("utf-8")
        atomic_write_bytes(self.path, payload)

    def records(self, dataset: str | None = None) -> list[PartitionRecord]:
        out: list[PartitionRecord] = []
        for name, parts in self._load().datasets.items():
            if dataset is not None and name != dataset:
                continue
            for record in parts.values():
                out.append(record.to_record())
        return sorted(out, key=lambda r: (r.dataset, r.partition))

    def upsert(self, record: PartitionRecord) -> None:
        data = self._load()
        data.datasets.setdefault(record.dataset, {})[record.partition] = (
            PartitionRecordModel.model_validate(record.to_dict())
        )
        self._dump(data)

    def drop(self, dataset: str, partition: str) -> bool:
        data = self._load()
        parts = data.datasets.get(dataset) or {}
        if partition not in parts:
            return False
        parts.pop(partition)
        self._dump(data)
        return True

"""factors.yaml 的加载契约：缺字段、非法频率、重名都在加载时报错。"""

from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError

from twilight.core.types import CalculationEngine
from twilight.factors.registry import FactorRegistry


def _write(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "factors.yaml"
    path.write_text(text, encoding="utf-8")
    return path


def test_loads_valid_definitions(tmp_path: Path) -> None:
    path = _write(
        tmp_path,
        """
factors:
  - name: MOM_20
    expression: "Ref($close, -20) / $close - 1"
    frequency: daily
    description: "20日动量"
  - name: BP
    expression: "$pb_lf"
""",
    )
    registry = FactorRegistry()

    registry.load_from_yaml(path)

    assert len(registry) == 2
    assert registry.get("MOM_20").description == "20日动量"
    assert registry.get("BP").frequency.value == "daily"


def test_engine_defaults_to_polars_and_accepts_qlib(tmp_path: Path) -> None:
    path = _write(
        tmp_path,
        """
factors:
  - name: VOL_YZ_20
    expression: $close
  - name: ROE
    expression: $roe
    engine: qlib
""",
    )
    registry = FactorRegistry()

    registry.load_from_yaml(path)

    assert registry.get("VOL_YZ_20").engine is CalculationEngine.POLARS
    assert registry.get("ROE").engine is CalculationEngine.QLIB


def test_missing_expression_names_the_factor(tmp_path: Path) -> None:
    path = _write(tmp_path, "factors:\n  - name: BROKEN\n")

    with pytest.raises(ValidationError) as excinfo:
        FactorRegistry().load_from_yaml(path)

    assert "expression" in str(excinfo.value)


def test_invalid_frequency_rejected(tmp_path: Path) -> None:
    path = _write(
        tmp_path,
        "factors:\n  - name: X\n    expression: $close\n    frequency: hourly\n",
    )

    with pytest.raises(ValidationError):
        FactorRegistry().load_from_yaml(path)


def test_duplicate_names_rejected(tmp_path: Path) -> None:
    path = _write(
        tmp_path,
        """
factors:
  - name: MOM_20
    expression: $close
  - name: MOM_20
    expression: $open
""",
    )

    with pytest.raises(ValidationError) as excinfo:
        FactorRegistry().load_from_yaml(path)

    assert "因子名重复" in str(excinfo.value)


def test_unknown_top_level_key_rejected(tmp_path: Path) -> None:
    path = _write(tmp_path, "factors: []\nversions: 2\n")

    with pytest.raises(ValidationError):
        FactorRegistry().load_from_yaml(path)

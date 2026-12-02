"""门禁语义：strict 与非 strict 的阻断边界，以及管道入口是否真的先跑门禁。"""

from __future__ import annotations

from datetime import date

import polars as pl
import pytest

import twilight.data.cleaning as cleaning_module
from twilight.data.cleaning import CleaningPipeline
from twilight.data.quality import QualityGateError, run_quality_gate


def _good() -> pl.DataFrame:
    return pl.DataFrame(
        {
            "symbol": ["SH600000", "SH600000"],
            "date": [date(2024, 1, 2), date(2024, 1, 3)],
            "open": [10.0, 10.1],
            "high": [10.5, 10.6],
            "low": [9.8, 9.9],
            "close": [10.2, 10.3],
            "volume": [1000, 1100],
        }
    )


def _warning_only() -> pl.DataFrame:
    """只有缺失率超阈值（warning），没有 critical 违约。"""
    return _good().with_columns(pl.lit(None, dtype=pl.Float64).alias("extra"))


def _critical() -> pl.DataFrame:
    return _good().with_columns(pl.Series("high", [9.0, 10.6]))


def test_warning_blocks_in_strict_mode() -> None:
    report = run_quality_gate(_warning_only(), strict=True, raise_on_fail=False)

    assert report.passed is False
    assert any("缺失率" in issue for issue in report.issues)


def test_warning_passes_in_non_strict_mode() -> None:
    report = run_quality_gate(_warning_only(), strict=False, raise_on_fail=False)

    assert report.passed is True


def test_gate_raises_with_report_attached() -> None:
    with pytest.raises(QualityGateError) as excinfo:
        run_quality_gate(_critical())

    assert excinfo.value.report.failed_checks >= 1
    assert excinfo.value.report.details["results"]


def test_pipeline_gate_runs_before_any_cleaning_step(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    called: list[str] = []

    def _spy(df: pl.DataFrame) -> pl.DataFrame:
        called.append("remove_duplicates")
        return df

    monkeypatch.setattr(cleaning_module, "remove_duplicates", _spy)

    with pytest.raises(QualityGateError):
        CleaningPipeline().run(_critical())

    assert called == [], "门禁未通过时不应进入任何清洗步骤"


def test_pipeline_passes_clean_frame(monkeypatch: pytest.MonkeyPatch) -> None:
    called: list[str] = []
    monkeypatch.setattr(
        cleaning_module,
        "remove_duplicates",
        lambda df: (called.append("remove_duplicates"), df)[1],
    )

    out = CleaningPipeline().run(_good())

    assert called == ["remove_duplicates"]
    assert out.height == 2

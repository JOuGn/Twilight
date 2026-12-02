"""数据质量检验。

质量检查未通过则阻断下游计算（门禁机制）。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import polars as pl

from twilight.core.logger import logger
from twilight.data.quality.checks import QualityChecker


@dataclass
class QualityReport:
    """质量检查报告。"""

    passed: bool
    total_checks: int = 0
    failed_checks: int = 0
    issues: list[str] = field(default_factory=list)
    details: dict[str, Any] = field(default_factory=dict)


class QualityGateError(RuntimeError):
    """质量门禁阻断。携带完整报告，供上层决定中止还是跳过。"""

    def __init__(self, report: QualityReport) -> None:
        super().__init__(f"质量门禁未通过: {report.failed_checks} 项: {'; '.join(report.issues)}")
        self.report = report


def run_quality_gate(
    df: pl.DataFrame,
    strict: bool = True,
    *,
    raise_on_fail: bool = True,
) -> QualityReport:
    """执行质量门禁检查。

    Args:
        df: 待检查数据
        strict: 严格模式下任何检查失败都阻断；非严格只阻断 critical
        raise_on_fail: 未通过时抛 QualityGateError；False 则只返回报告

    Returns:
        QualityReport，passed=False 时下游应阻断

    Raises:
        QualityGateError: raise_on_fail=True 且未通过
    """
    checker = QualityChecker(df)
    results = checker.run_all()

    issues = [r["message"] for r in results if not r["passed"]]
    passed = len(issues) == 0 if strict else all(
        r["severity"] != "critical" for r in results if not r["passed"]
    )

    report = QualityReport(
        passed=passed,
        total_checks=len(results),
        failed_checks=len(issues),
        issues=issues,
        details={"results": results},
    )

    if not passed:
        logger.error(f"质量门禁未通过: {len(issues)} 个问题")
        for issue in issues:
            logger.error(f"  - {issue}")
    else:
        logger.info(f"质量门禁通过: {report.total_checks} 项检查全部通过")

    if not passed and raise_on_fail:
        raise QualityGateError(report)
    return report

"""质量报告生成。"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any

from twilight.core.logger import logger


def generate_quality_report(
    results: list[dict[str, Any]],
    output_path: Path | None = None,
) -> dict[str, Any]:
    """生成数据质量报告。

    Args:
        results: QualityChecker.run_all() 的输出
        output_path: 可选，保存报告到文件

    Returns:
        报告摘要
    """
    total = len(results)
    passed = sum(1 for r in results if r["passed"])
    failed = total - passed
    critical = sum(1 for r in results if not r["passed"] and r.get("severity") == "critical")

    report = {
        "timestamp": datetime.now().isoformat(),
        "total_checks": total,
        "passed": passed,
        "failed": failed,
        "critical_failures": critical,
        "overall_status": "PASS" if failed == 0 else ("CRITICAL" if critical > 0 else "WARNING"),
        "details": results,
    }

    if output_path:
        import json

        output_path.parent.mkdir(parents=True, exist_ok=True)
        with open(output_path, "w", encoding="utf-8") as f:
            json.dump(report, f, ensure_ascii=False, indent=2, default=str)
        logger.info(f"质量报告保存: {output_path}")

    return report

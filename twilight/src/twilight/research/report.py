"""研究报告生成（rich 表格 + 保存）。"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from rich.console import Console
from rich.table import Table

from twilight.core.logger import logger
from twilight.research.factor_test import FactorTestResult
from twilight.research.ic_analysis import ICResult


def print_ic_report(results: list[ICResult]) -> None:
    """打印 IC 分析报告到终端。"""
    console = Console()
    table = Table(title="因子 IC 分析报告")

    table.add_column("因子", style="cyan")
    table.add_column("IC均值", justify="right")
    table.add_column("IC标准差", justify="right")
    table.add_column("IR", justify="right", style="green")
    table.add_column("IC>0比例", justify="right")

    for r in results:
        ir_style = "green" if abs(r.ir) > 0.5 else "yellow" if abs(r.ir) > 0.3 else "red"
        table.add_row(
            r.factor_name,
            f"{r.ic_mean:.4f}",
            f"{r.ic_std:.4f}",
            f"[{ir_style}]{r.ir:.4f}[/{ir_style}]",
            f"{r.ic_positive_rate:.1%}",
        )

    console.print(table)


def print_factor_test_report(results: list[FactorTestResult]) -> None:
    """打印 Fama-MacBeth 检验报告。"""
    console = Console()
    table = Table(title="Fama-MacBeth 因子检验")

    table.add_column("因子", style="cyan")
    table.add_column("系数均值", justify="right")
    table.add_column("t统计量", justify="right")
    table.add_column("p值", justify="right")
    table.add_column("显著性", justify="center")

    for r in results:
        sig = (
            "[green]***[/green]"
            if r.p_value < 0.01
            else "[yellow]*[/yellow]"
            if r.p_value < 0.05
            else "[dim]-[/dim]"
        )
        table.add_row(
            r.factor_name,
            f"{r.coef_mean:.6f}",
            f"{r.t_stat:.2f}",
            f"{r.p_value:.4f}",
            sig,
        )

    console.print(table)


def save_report(content: dict[str, Any], output_path: Path) -> None:
    """保存研究报告为 JSON。"""
    import json

    output_path.parent.mkdir(parents=True, exist_ok=True)
    with open(output_path, "w", encoding="utf-8") as f:
        json.dump(content, f, ensure_ascii=False, indent=2, default=str)
    logger.info(f"研究报告保存: {output_path}")

"""信号格式化：rich 终端表格。"""

from __future__ import annotations

from rich.console import Console
from rich.table import Table

from twilight.core.types import SignalBatch


def format_signal_table(batch: SignalBatch) -> Table:
    """将信号批次格式化为 rich 表格。"""
    table = Table(
        title=f"交易信号 | {batch.strategy} | {batch.date}",
        show_lines=True,
    )

    table.add_column("#", style="dim", width=4)
    table.add_column("代码", style="cyan")
    table.add_column("得分", justify="right", style="green")
    table.add_column("权重", justify="right", style="yellow")
    table.add_column("方向", justify="center")

    for i, signal in enumerate(batch.signals, 1):
        direction_style = "green" if signal.direction.value == "long" else "red"
        table.add_row(
            str(i),
            signal.symbol,
            f"{signal.score:.4f}",
            f"{signal.weight:.2%}",
            f"[{direction_style}]{signal.direction.value}[/{direction_style}]",
        )

    return table


def print_signals(batch: SignalBatch) -> None:
    """打印信号到终端。"""
    console = Console()
    console.print(format_signal_table(batch))
    console.print(f"\n共 {len(batch.signals)} 只股票", style="dim")

"""Twilight CLI 入口（typer）。

工作流编排：研究 → 验证 → 生产。
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from pathlib import Path
from typing import TYPE_CHECKING

import typer
from rich.console import Console

if TYPE_CHECKING:
    from twilight.data.store import PartitionStore

app = typer.Typer(
    name="twilight",
    help="A股量化研究系统：因子研究 + 统计套利 + Barra风控 + 组合优化",
    no_args_is_help=True,
)
console = Console()

# ─── 子命令组 ────────────────────────────────────────────────────────────────

data_app = typer.Typer(help="数据管理")
pipeline_app = typer.Typer(help="云端 PG 数据管道")
data_app.add_typer(pipeline_app, name="pipeline")
experiment_app = typer.Typer(help="实验管理")
signal_app = typer.Typer(help="信号生成")
research_app = typer.Typer(help="研究工具")
notify_app = typer.Typer(help="消息通知")
compute_app = typer.Typer(help="云端 PG 因子计算")

app.add_typer(data_app, name="data")
app.add_typer(compute_app, name="compute")
app.add_typer(experiment_app, name="experiment")
app.add_typer(signal_app, name="signal")
app.add_typer(research_app, name="research")
app.add_typer(notify_app, name="notify")


# ─── data 命令 ───────────────────────────────────────────────────────────────


def _market_store() -> PartitionStore:
    from twilight.config import get_settings
    from twilight.data.store import PartitionStore

    return PartitionStore(get_settings().data.data_dir / "market")


def _universe(path: Path) -> list[str]:
    """从文件读票号清单：每行一个代码，# 开头忽略。"""
    from twilight.data.sources.symbols import normalize

    codes = []
    for line in path.read_text(encoding="utf-8").splitlines():
        text = line.strip()
        if text and not text.startswith("#"):
            codes.append(normalize(text))
    return sorted(set(codes))


def _bars_source(name: str, *, universe_query: str = ""):
    """按名字构造日线取数源。iFinD 源不需要登录会话，baostock 需要（见调用处）。"""
    from twilight.data.sources import BaostockSource, IfindDailySource

    if name == "baostock":
        return BaostockSource()
    if name == "ifind":
        return IfindDailySource(universe_query=universe_query)
    raise typer.BadParameter(f"暂不支持取数源: {name}")


def _source_context(name: str, *, universe_query: str = ""):
    """把取数源包进上下文：baostock 走登录/登出，iFinD 一次调用一个进程、无会话资源。"""
    import contextlib

    if name == "baostock":
        from twilight.data.sources import BaostockSource

        return BaostockSource()
    return contextlib.nullcontext(_bars_source(name, universe_query=universe_query))


def _resolve_universe(
    src, symbols: Path | None, source_name: str, *, listed_only: bool = True
) -> list[str]:
    """票号清单：优先文件，否则问取数源要主档。

    listed_only 默认剔除已退市股票：退市后没有行情，留在需求集合里只会让缺口永远挂着。
    显式给 --symbols 时以文件为准，不做二次过滤（那是调用方的明确选择）。

    iFinD 没有"全市场证券主档"工具（实测只有 10 个工具，均为指标查询类），
    所以缺文件时必须报清下一步该做什么，而不是抛一个裸的 NotImplementedError。
    """
    if symbols:
        return _universe(symbols)
    try:
        return src.fetch_instruments(listed_only=listed_only)["symbol"].to_list()
    except NotImplementedError as exc:
        raise typer.BadParameter(
            f"{source_name} 取数源拿不到证券主档，请传 --symbols 票号文件"
            f"（iFinD 也可用 --universe-query 走智能选股）。原始错误：{exc}"
        ) from exc


def _raw_dataset_for(source_name: str) -> str:
    """每个源各自的 append-only raw 数据集；统一发生在 canonical 层，不在 raw 层混写。"""
    from twilight.data.backfill import RAW_DATASET
    from twilight.data.canonical import IFIND_RAW_DATASET

    return RAW_DATASET if source_name == "baostock" else IFIND_RAW_DATASET


@data_app.command("clean")
def data_clean(
    source: str = typer.Option("qlib", help="数据源"),
    start: str = typer.Option("2020-01-01", help="起始日期"),
    end: str = typer.Option(None, help="结束日期"),
) -> None:
    """数据清洗。"""
    from twilight.data import CleaningPipeline

    console.print(f"[bold]数据清洗[/bold]: source={source}, {start} ~ {end or 'today'}")
    CleaningPipeline()
    console.print("[green]清洗完成[/green]")


@data_app.command("staging-expiry")
def data_staging_expiry(
    limit: int = typer.Option(100, help="最多展示多少条到期暂存记录"),
) -> None:
    """只读展示已到期暂存；不删除任何记录。"""
    from twilight.data.pg.repository import ConfigurationError, PgRepository

    repository = None
    try:
        repository = PgRepository()
        rows = repository.list_expired_staging(datetime.now(UTC), limit=limit)
    except ConfigurationError as exc:
        console.print(f"[red]无法连接 PostgreSQL[/red]: {exc}", markup=False)
        raise typer.Exit(code=1) from exc
    finally:
        if repository is not None:
            repository.close()

    console.print(f"[bold]到期暂存[/bold]: {len(rows)} 条（只读，未删除）")
    for row in rows:
        console.print(
            f"  - {row['dataset']} {row['run_id']} {row['source']} "
            f"{row['payload_hash']} expires={row['expires_at'].isoformat()}",
            markup=False,
        )


@pipeline_app.command("run")
def data_pipeline_run(
    start: str = typer.Option("2024-11-30", help="起始日期 YYYY-MM-DD"),
    end: str = typer.Option(None, "--end", help="结束日期，默认今天"),
    source: str = typer.Option("baostock", help="取数源：baostock"),
    symbols: Path = typer.Option(None, help="票号清单；默认取主档"),
    limit: int = typer.Option(100, help="最多处理多少只，0 表示不限制"),
    include_delisted: bool = typer.Option(False, "--include-delisted", help="包含已退市股票"),
    staging_days: int = typer.Option(3, help="原始导入暂存保留天数"),
) -> None:
    """采集 A 股日线，经质量门禁后写入 PostgreSQL，并生成 Server 酱日报。"""
    from twilight.data.pg.repository import ConfigurationError, PgRepository
    from twilight.data.pipeline import EquityPgPipeline

    try:
        start_date = date.fromisoformat(start)
        end_date = date.fromisoformat(end) if end else date.today()
    except ValueError as exc:
        raise typer.BadParameter(f"日期格式应为 YYYY-MM-DD: {exc}") from exc
    if end_date < start_date:
        raise typer.BadParameter("结束日期不能早于起始日期")
    if limit < 0:
        raise typer.BadParameter("limit 不能为负数")

    repository = None
    try:
        repository = PgRepository()
        with _source_context(source) as src:
            universe = _resolve_universe(
                src,
                symbols,
                source,
                listed_only=not include_delisted,
            )
            if limit:
                universe = universe[:limit]
            report = EquityPgPipeline(src, repository).run(
                universe,
                start_date,
                end_date,
                staging_days=staging_days,
            )
    except ConfigurationError as exc:
        console.print(f"[red]PG 配置错误[/red]: {exc}", markup=False)
        raise typer.Exit(code=1) from exc
    except Exception as exc:
        console.print(f"[red]数据管道失败[/red]: {type(exc).__name__}: {exc}", markup=False)
        raise typer.Exit(code=1) from exc
    finally:
        if repository is not None:
            repository.close()

    console.print(f"[green]PG 数据管道完成[/green]: {report.summary()}")
    if report.failed_count or report.missing_count:
        raise typer.Exit(code=1)


@data_app.command("backfill")
def data_backfill(
    start: str = typer.Option("2000-01-01", help="起始日期"),
    end: str = typer.Option(None, help="结束日期，默认今天"),
    source: str = typer.Option("baostock", help="取数源：baostock / ifind"),
    symbols: Path = typer.Option(None, help="票号清单文件，不填则取取数源在市股票（默认剔除退市）"),
    limit: int = typer.Option(0, help="只回填前 N 只，用于试点；0 表示不限制"),
    batch_size: int = typer.Option(200, help="累计多少票冲刷一个暂存批次"),
    universe_query: str = typer.Option(
        "", help="iFinD 智能选股清单查询（该源无证券主档工具时用，仍建议配 --symbols）"
    ),
    include_delisted: bool = typer.Option(
        False, "--include-delisted", help="把已退市股票也纳入回填（默认剔除）"
    ),
    force: bool = typer.Option(
        False,
        "--force",
        help="忽略已完成登记、按清单整票重拉（done 不记区间，修历史中段缺口用）",
    ),
) -> None:
    """拉不复权日线到暂存区。中断后重跑会自动跳过已完成的票。"""
    from twilight.data.backfill import BarsBackfill

    dataset = _raw_dataset_for(source)
    store = _market_store()
    start_date = date.fromisoformat(start)
    end_date = date.fromisoformat(end) if end else date.today()

    with _source_context(source, universe_query=universe_query) as src:
        job = BarsBackfill(store, src, dataset=dataset)
        # 默认剔除已退市股票：退市后没有行情，回填它们只会制造永远补不上的"缺口"。
        # 需要无幸存者偏差的历史票池时显式加 --include-delisted。
        universe = _resolve_universe(
            src, symbols, source, listed_only=not include_delisted
        )
        if limit:
            universe = universe[:limit]
        todo = job.pending(universe)
        console.print(
            f"待回填 {len(todo)}/{len(universe)} 只，区间 {start_date} ~ {end_date}，"
            f"源 {source} -> {dataset}"
        )
        fetched = job.run(
            universe, start_date, end_date, batch_size=batch_size, force=force
        )

    console.print(f"[green]本次取数成功 {fetched} 只[/green]，失败登记 {len(job.state.failed)} 只")
    failed = sorted(job.state.failed.items())
    for symbol, reason in failed[:20]:
        console.print(f"  - {symbol}: {reason}", markup=False)
    if len(failed) > 20:
        console.print(f"  …其余 {len(failed) - 20} 只见 _meta/{dataset}_state.yaml")
    if job.abort_reason:
        console.print(f"[red]作业未跑完[/red]：{job.abort_reason}，重跑本命令会自动只补未完成票")
        raise typer.Exit(code=1)
    console.print(f"下一步：twilight data finalize --source {source} 归并成年度分区")


@data_app.command("finalize")
def data_finalize(
    source: str = typer.Option("baostock", help="写入 manifest 的取数源名"),
    overwrite_existing: bool = typer.Option(
        False,
        "--overwrite-existing",
        help="确认整分区重建：本批没覆盖到的历史行会消失。日常补数请用 data update",
    ),
    merge_existing: bool = typer.Option(
        False,
        "--merge-existing",
        help="按 (symbol,date) 并进既有分区，本批覆盖同键旧行（补单票历史缺口用）",
    ),
) -> None:
    """把暂存批次归并成 dt=YYYY 分区，批次文件归档不删除。"""
    from twilight.data.backfill import BarsBackfill

    dataset = _raw_dataset_for(source)
    store = _market_store()
    # 归并不取数，只需要 source.name 落进 manifest，所以不建会话也能用
    job = BarsBackfill(store, _bars_source(source), dataset=dataset)
    try:
        written = job.consolidate(
            strict_gate=source == "baostock",
            overwrite_existing=overwrite_existing,
            merge_existing=merge_existing,
        )
    except RuntimeError as exc:
        console.print(f"[red]归并被打断[/red]: {exc}", markup=False)
        raise typer.Exit(code=1) from exc
    console.print("[green]归并完成[/green]")
    for year, rows in sorted(written.items()):
        console.print(f"  {dataset}/dt={year}: {rows} 行")
    console.print("下一步：twilight data verify 对账")


@data_app.command("update")
def data_update(
    day: str = typer.Option(None, "--date", help="目标日期，默认今天"),
    lookback: int = typer.Option(10, help="回溯自然日窗口，用于吸收源端当日修订/补发"),
    symbols: Path = typer.Option(None, help="票号清单，默认取取数源全市场股票"),
    source: str = typer.Option("baostock", help="取数源：baostock / ifind"),
    universe_query: str = typer.Option("", help="iFinD 智能选股清单查询（缺 --symbols 时）"),
) -> None:
    """增量补窗口内交易日的全部日线并合并进年分区。定时任务入口。"""
    from twilight.data.update import BarsUpdater

    dataset = _raw_dataset_for(source)
    store = _market_store()
    run_date = date.fromisoformat(day) if day else date.today()
    with _source_context(source, universe_query=universe_query) as src:
        job = BarsUpdater(store, src, dataset=dataset)
        universe = _resolve_universe(src, symbols, source)
        console.print(f"增量更新: 股票池 {len(universe)} 只, 目标日 {run_date}, 源 {source}")
        # iFinD 的日频应答结构上没有停牌/ST 两列，缺失率软检查对它必然超阈（见 update.py）
        report = job.run(
            universe, run_date, lookback_days=lookback, strict_gate=source == "baostock"
        )

    if report.skipped_reason:
        console.print(f"[yellow]无需更新[/yellow]: {report.skipped_reason}")
        return

    console.print(
        f"窗口 {report.start}~{report.end}，交易日 {len(report.target_dates)} 个，"
        f"取数 {report.fetched} 只，新行 {report.added_rows}"
    )
    for year, rows in sorted(report.rows_by_year.items()):
        console.print(f"  {dataset}/dt={year}: {rows} 行")
    failures = sorted(report.failed.items())
    for symbol, reason in failures[:20]:
        console.print(f"  - {symbol}: {reason}", markup=False)
    if len(failures) > 20:
        console.print(f"  …其余 {len(failures) - 20} 只见 _meta/{dataset}_update.yaml")
    if report.aborted:
        console.print(f"[red]增量更新中止[/red]：连续取数失败，剩余 {len(failures)} 只见清单")
        raise typer.Exit(code=1)
    if failures:
        console.print(f"[red]{len(failures)} 只取数失败[/red]")
        raise typer.Exit(code=1)
    console.print("[green]增量更新完成[/green]")


@data_app.command("export-universe")
def data_export_universe(
    out: Path = typer.Option(Path("config/universe.txt"), help="输出票号清单"),
    source: str = typer.Option("baostock", help="取数源：baostock / ifind"),
    universe_query: str = typer.Option("", help="iFinD 智能选股清单查询"),
    include_delisted: bool = typer.Option(
        False, "--include-delisted", help="把已退市股票也导出（默认只导在市）"
    ),
) -> None:
    """导出股票池到文件，供日内捕获等"取数源没有主档工具"的作业当 --symbols 用。

    baostock 走 query_stock_basic（只有 sh/sz 前缀，北交所 0 只），默认按 out_date
    剔除已退市股票 —— 退市后没有行情，留在票池里只会让缺口永远挂着。
    iFinD 只能靠智能选股，清单是文本解析结果，导出后要先抽查。
    """
    with _source_context(source, universe_query=universe_query) as src:
        symbols = _resolve_universe(
            src, None, source, listed_only=not include_delisted
        )
    out.parent.mkdir(parents=True, exist_ok=True)
    scope = "含退市" if include_delisted else "仅在市"
    header = (
        f"# 生成于 {date.today().isoformat()}，源 {source}，{len(symbols)} 只，{scope}。\n"
        "# baostock 不含北交所；北交所请用 --source ifind --universe-query 或手工补录。\n"
    )
    out.write_text(header + "\n".join(symbols) + "\n", encoding="utf-8")
    console.print(f"[green]已导出 {len(symbols)} 只[/green] -> {out}")


@data_app.command("ifind-hourly")
def data_ifind_hourly(
    day: str = typer.Option(None, "--date", help="目标交易日，默认今天（源侧只给当日 bar）"),
    symbols: Path = typer.Option(..., help="票号清单文件（日内源没有主档工具，必须显式给）"),
    interval: int = typer.Option(0, help="bar 周期分钟数，0 表示用配置默认（60）"),
    force: bool = typer.Option(False, "--force", help="目标日已捕获过时强制重抓覆盖"),
) -> None:
    """捕获当日 60 分钟 bar 落 hourly_bars_raw。

    边界（实测）：iFinD 高频工具无日期参数、只返回当前交易日，传日期也会被忽略。
    所以这一层没有历史回填 —— 小时线只能从开通之日起逐日累积，且必须收盘后跑
    （盘中 bar 是 provisional 值）。
    """
    from twilight.data.hourly import HourlyCapture
    from twilight.data.sources import IfindHourlySource

    run_date = date.fromisoformat(day) if day else date.today()
    store = _market_store()
    src = IfindHourlySource(interval=interval or None)
    universe = _universe(symbols)
    console.print(
        f"日内线捕获: {len(universe)} 只 / {len(src.batches(universe))} 批, "
        f"目标日 {run_date}, interval={src.interval}m"
    )
    job = HourlyCapture(store, src, interval=src.interval)
    report = job.run(universe, run_date, force=force)

    console.print(report.summary())
    if report.partial:
        console.print(f"[yellow]bar 根数不足 {len(report.partial)} 只[/yellow]（半天市/临时停牌）")
        for symbol, bars in sorted(report.partial.items())[:10]:
            console.print(f"  - {symbol}: {bars} 根")
    if report.missing:
        console.print(f"  当日无 bar {len(report.missing)} 只，前 10: {report.missing[:10]}")
    failures = sorted(report.failed.items())
    for symbol, reason in failures[:10]:
        console.print(f"  - {symbol}: {reason}", markup=False)
    if report.aborted:
        console.print("[red]捕获中止[/red]：连续批次失败，剩余见清单")
        raise typer.Exit(code=1)
    if failures:
        console.print(f"[red]{len(failures)} 只取数失败[/red]")
        raise typer.Exit(code=1)
    if not report.skipped_reason:
        console.print("[green]日内线捕获完成[/green]")


@data_app.command("unify-daily")
def data_unify_daily(
    start_year: int = typer.Option(0, help="起始年份，0 表示不限制"),
    end_year: int = typer.Option(0, help="结束年份，0 表示不限制"),
    aliases: Path = typer.Option(
        None, help="北交所等代码映射表 `源代码: 规范代码`（iFinD 实测会返回新代码）"
    ),
    dry_run: bool = typer.Option(False, "--dry-run/--write", help="只统计不落盘"),
) -> None:
    """多源日线 raw → daily_bars_canonical（沪深取 baostock、北交所取 iFinD）。"""
    from twilight.data.canonical import DailyCanonicalizer, load_aliases

    store = _market_store()
    job = DailyCanonicalizer(store)
    report = job.run(
        start_year=start_year or None,
        end_year=end_year or None,
        aliases=load_aliases(aliases),
        write=not dry_run,
    )
    if report.skipped_reason:
        console.print(f"[yellow]未落盘[/yellow]: {report.skipped_reason}")
        raise typer.Exit(code=1)
    console.print(f"[green]{'预演' if dry_run else '归并'}完成[/green]: {report.summary()}")
    for year, rows in sorted(report.rows_by_partition.items()):
        console.print(f"  daily_bars_canonical/dt={year}: {rows} 行")
    if report.unresolved_alias:
        console.print(f"[red]alias 映射后主键冲突[/red]: {report.unresolved_alias[:10]}")
        raise typer.Exit(code=1)


@data_app.command("ifind-reconcile")
def data_ifind_reconcile(
    start_year: int = typer.Option(0, help="起始年份，0 表示不限制"),
    end_year: int = typer.Option(0, help="结束年份，0 表示不限制"),
) -> None:
    """两源重叠行的逐字段偏差统计（不是归并，是回答"两个源到底差多少"）。"""
    from twilight.data.canonical import DailyCanonicalizer

    store = _market_store()
    job = DailyCanonicalizer(store)
    try:
        table = job.reconcile(start_year=start_year or None, end_year=end_year or None)
    except FileNotFoundError as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(code=1) from exc
    console.print("[bold]iFinD vs baostock 逐字段偏差[/bold]")
    console.print(table.write_csv(), end="")


@data_app.command("verify")
def data_verify(
    dataset: str = typer.Option(None, help="只校验指定数据集"),
) -> None:
    """分区完整性对账：磁盘实况 vs manifest 登记。"""
    store = _market_store()
    problems = store.verify(dataset)
    if problems:
        console.print(f"[red]发现 {len(problems)} 处完整性偏差[/red]")
        for problem in problems:
            # 问题文本以 [dataset/partition] 开头，rich 会把方括号当样式标签吞掉
            console.print(f"  - {problem}", markup=False)
        raise typer.Exit(code=1)
    console.print("[green]完整性对账通过[/green]")


@data_app.command("coverage")
def data_coverage(
    start: str = typer.Option("2000-01-01", help="起始日期"),
    end: str = typer.Option(None, "--end", help="结束日期，默认今天"),
    source: str = typer.Option("", help="只看某个源；留空看全部已登记源"),
    dataset: str = typer.Option("", help="只看某个数据集；留空看全部"),
) -> None:
    """各源各数据集在窗口内的落盘概况（只读本地分区，不联网、不发任何请求）。

    行数只算通过锚列检查的行：源侧占位行在这里不算"有数据"，与覆盖度引擎同一口径。
    """
    from twilight.data.coverage import describe_coverage
    from twilight.data.sources.registry import Registry

    try:
        start_date = date.fromisoformat(start)
        end_date = date.fromisoformat(end) if end else date.today()
    except ValueError as exc:
        raise typer.BadParameter(f"日期格式应为 YYYY-MM-DD: {exc}") from exc
    if end_date < start_date:
        raise typer.BadParameter(f"结束日期 {end_date} 早于起始日期 {start_date}")

    registry = Registry()
    caps = [registry.get(source)] if source else list(registry.sources.values())
    store = _market_store()
    seen: set[tuple[str, str]] = set()
    shown = 0
    for cap in caps:
        for bundle in cap.bundles:
            if dataset and bundle.dataset != dataset:
                continue
            if (cap.name, bundle.dataset) in seen:  # 同一源两个 bundle 落一张表时只报一次
                continue
            seen.add((cap.name, bundle.dataset))
            stats = describe_coverage(
                store, bundle, source=cap.name, start=start_date, end=end_date
            )
            span = (
                f"{stats.first}~{stats.last}" if stats.first and stats.last else "无有效行"
            )
            quota = "已核实" if cap.quota_verified and cap.available else "未核实/不可用"
            console.print(
                f"{stats.dataset:<24} source={cap.name:<9} rows={stats.rows:>10,} "
                f"symbols={stats.symbols:>5}  {span}  锚列={'/'.join(stats.anchors) or '无'} "
                f" 额度={quota}",
                markup=False,
            )
            shown += 1
    if not shown:
        console.print("[yellow]没有匹配的数据集[/yellow]（检查 --source / --dataset）")
        raise typer.Exit(code=1)


@data_app.command("plan")
def data_plan(
    start: str = typer.Option(..., help="起始日期"),
    end: str = typer.Option(None, "--end", help="结束日期，默认今天"),
    symbols: Path = typer.Option(Path("config/universe.txt"), help="票号清单文件"),
    fields: str = typer.Option("", help="逗号分隔的字段；缺省为日线全字段"),
    calendar_file: Path = typer.Option(
        None, help="交易日清单（每行 YYYY-MM-DD）；缺省从盘上分区反推"
    ),
) -> None:
    """产出调取计划：缺多少行、从哪个源、要几次、额度装不装得下。

    **本命令不发任何请求**。它只读本地分区；计划被额度闸门拦下时以非零退出，
    这样定时任务里"先 plan 再 fetch"不会在额度不够时硬发。
    """
    from twilight.data.backfill import RAW_DATASET
    from twilight.data.canonical import CANONICAL_DATASET, IFIND_RAW_DATASET
    from twilight.data.coverage import build_plan, observed_trading_days
    from twilight.data.sources.base import BARS_COLUMNS

    try:
        start_date = date.fromisoformat(start)
        end_date = date.fromisoformat(end) if end else date.today()
    except ValueError as exc:
        raise typer.BadParameter(f"日期格式应为 YYYY-MM-DD: {exc}") from exc
    if not symbols.exists():
        raise typer.BadParameter(f"票号清单不存在: {symbols}（可用 data export-universe 生成）")

    selected: tuple[str, ...] = tuple(BARS_COLUMNS)
    if fields.strip():
        selected = tuple(f.strip() for f in fields.split(",") if f.strip())
        unknown = [f for f in selected if f not in BARS_COLUMNS]
        if unknown:
            raise typer.BadParameter(f"未知字段: {unknown}；可选 {list(BARS_COLUMNS)}")

    store = _market_store()
    if calendar_file:
        try:
            calendar = sorted(
                {
                    date.fromisoformat(line.strip())
                    for line in calendar_file.read_text(encoding="utf-8").splitlines()
                    if line.strip() and not line.strip().startswith("#")
                }
            )
        except ValueError as exc:
            raise typer.BadParameter(f"交易日清单里有非 YYYY-MM-DD 行: {exc}") from exc
        calendar = [d for d in calendar if start_date <= d <= end_date]
        calendar_note = f"来自 {calendar_file}"
    else:
        calendar = observed_trading_days(
            store,
            [CANONICAL_DATASET, RAW_DATASET, IFIND_RAW_DATASET],
            start=start_date,
            end=end_date,
        )
        calendar_note = "由盘上分区反推"

    if not calendar:
        console.print(
            f"[red]{start_date}~{end_date} 盘上没有任何交易日[/red]（{calendar_note}），"
            "无法确定需求集合；首次回填请直接用 data backfill，或用 --calendar-file 给日历"
        )
        raise typer.Exit(code=1)

    universe = _universe(symbols)
    plan = build_plan(
        store,
        universe=universe,
        calendar=calendar,
        start=start_date,
        end=end_date,
        fields=selected,
    )
    console.print(f"[bold]调取计划[/bold]（{calendar_note}，未发任何请求）")
    console.print(f"  {plan.summary()}", markup=False)
    for gap in plan.gaps:
        console.print(f"  - {gap.describe()}", markup=False)
        if gap.sample:
            console.print(f"    样例: {', '.join(gap.sample)}", markup=False)
    for exchange, missing in plan.unfillable.items():
        console.print(f"  [yellow]{exchange} 结构性无源可填[/yellow]: {', '.join(missing)}")
    for reason in plan.blocked:
        console.print(f"  [red]额度闸门拦下[/red]: {reason}")
    if plan.blocked:
        raise typer.Exit(code=1)
    if not plan.gaps:
        console.print("  [green]无缺口，不需要任何调取[/green]")


@data_app.command("quality-check")
def data_quality_check(
    dt: str = typer.Option(None, "--date", help="只检查该日 YYYY-MM-DD；缺省检查整个数据集"),
    dataset: str = typer.Option("daily_bars_raw", help="数据集名"),
    strict: bool = typer.Option(True, "--strict/--no-strict", help="任何检查失败即非零退出"),
) -> None:
    """数据质量检查：实跑规则并逐条输出结果。"""
    import polars as pl

    from twilight.data.quality import run_quality_gate

    if dt:
        try:
            target = date.fromisoformat(dt)
        except ValueError as exc:
            raise typer.BadParameter(f"日期格式应为 YYYY-MM-DD: {dt}") from exc
    else:
        target = None

    store = _market_store()
    try:
        lf = store.scan(dataset)
        if target is not None:
            lf = lf.filter(pl.col("date") == target)
        df = lf.collect()
    except FileNotFoundError as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(code=1) from exc

    scope = f"date={target}" if target else "全量"
    if df.height == 0:
        console.print(f"[yellow]无数据可检[/yellow]: {dataset} {scope}")
        raise typer.Exit(code=1)

    report = run_quality_gate(df, strict=strict, raise_on_fail=False)
    console.print(
        f"[bold]质量检查[/bold]: {dataset} {scope}, {df.height} 行, {report.total_checks} 项"
    )
    for item in report.details["results"]:
        mark = "PASS" if item["passed"] else "FAIL"
        console.print(f"  {mark}  {item['name']}: {item['message']}", markup=False)
    if not report.passed:
        console.print(f"[red]质量门禁未通过[/red]: {report.failed_checks} 项失败")
        raise typer.Exit(code=1)
    console.print("[green]质量门禁通过[/green]")


# ─── compute 命令 ──────────────────────────────────────────────────────────


@compute_app.command("factors")
def compute_factors_pg(
    start: str = typer.Option(..., help="输出起始日期 YYYY-MM-DD"),
    end: str = typer.Option(..., help="输出结束日期 YYYY-MM-DD"),
    symbols: Path = typer.Option(None, help="票号清单；默认取区间内有行情的全部标的"),
    factors: str = typer.Option(
        "VOL_YZ_20,VOL_YZ_60", help="逗号分隔的注册因子名"
    ),
    version: str = typer.Option("v1", help="因子版本"),
    price_type: str = typer.Option("raw", help="价格类型：raw/forward_adjusted/backward_adjusted"),
    batch_size: int = typer.Option(50, help="每批标的数"),
    warmup_days: int = typer.Option(2200, help="前置自然日数，覆盖 5 年分位所需历史"),
    no_derive: bool = typer.Option(False, "--no-derive", help="不派生长短比/变化率/分位"),
) -> None:
    """从 PG 读取 canonical 行情，使用 Polars 计算因子并写回 PG。"""
    from twilight.data.pg.repository import ConfigurationError, PgRepository
    from twilight.factors.registry import get_registry
    from twilight.jobs.compute import PgFactorJob

    try:
        start_date = date.fromisoformat(start)
        end_date = date.fromisoformat(end)
    except ValueError as exc:
        raise typer.BadParameter(f"日期格式应为 YYYY-MM-DD: {exc}") from exc
    if end_date < start_date:
        raise typer.BadParameter("结束日期不能早于起始日期")
    if batch_size <= 0 or warmup_days < 0:
        raise typer.BadParameter("batch_size 必须为正，warmup_days 不能为负")
    names = [name.strip() for name in factors.split(",") if name.strip()]
    if not names:
        raise typer.BadParameter("至少指定一个因子")

    repository = None
    try:
        repository = PgRepository()
        universe = (
            _universe(symbols)
            if symbols
            else repository.list_equity_symbols(
                start_date=start_date, end_date=end_date, price_type=price_type
            )
        )
        if not universe:
            console.print("[yellow]区间内没有可计算的标的[/yellow]")
            raise typer.Exit(code=1)
        report = PgFactorJob(
            repository, get_registry(), batch_size=batch_size, warmup_days=warmup_days
        ).run(
            universe,
            names,
            start_date,
            end_date,
            price_type=price_type,
            factor_version=version,
            derive=not no_derive,
        )
    except (ConfigurationError, KeyError, ValueError) as exc:
        console.print(f"[red]因子计算失败[/red]: {exc}", markup=False)
        raise typer.Exit(code=1) from exc
    finally:
        if repository is not None:
            repository.close()

    console.print(f"[green]PG 因子计算完成[/green]: {report.summary()}")


# ─── experiment 命令 ─────────────────────────────────────────────────────────


@experiment_app.command("create")
def experiment_create(
    strategy: str = typer.Option(..., help="策略名称"),
    stage: str = typer.Option("exploration", help="阶段"),
) -> None:
    """创建实验。"""
    import uuid

    exp_id = uuid.uuid4().hex[:8]
    console.print(f"[bold]创建实验[/bold]: {exp_id}")
    console.print(f"  策略: {strategy}")
    console.print(f"  阶段: {stage}")
    console.print(f"  路径: data/experiments/{date.today()}/{exp_id}/")


@experiment_app.command("promote")
def experiment_promote(
    experiment_id: str = typer.Argument(..., help="实验ID"),
    to: str = typer.Option(..., help="目标阶段"),
) -> None:
    """提升实验阶段。"""
    console.print(f"[bold]阶段提升[/bold]: {experiment_id} → {to}")


@experiment_app.command("list")
def experiment_list(
    dt: str = typer.Option(None, help="日期"),
) -> None:
    """列出实验。"""
    console.print(f"[bold]实验列表[/bold]: date={dt or 'today'}")


# ─── signal 命令 ─────────────────────────────────────────────────────────────


@signal_app.command("run")
def signal_run(
    strategy: str = typer.Option("multi_factor", help="策略名称"),
    dt: str = typer.Option(None, help="信号日期"),
    top_n: int = typer.Option(20, help="选股数量"),
) -> None:
    """生成交易信号。"""
    run_date = date.fromisoformat(dt) if dt else date.today()
    console.print(f"[bold]信号生成[/bold]: {strategy}, {run_date}, top_{top_n}")
    console.print("[yellow]TODO: 接入实际模型[/yellow]")


@signal_app.command("export")
def signal_export(
    strategy: str = typer.Option("multi_factor", help="策略名称"),
    format: str = typer.Option("csv", help="导出格式"),
) -> None:
    """导出信号。"""
    console.print(f"[bold]导出信号[/bold]: {strategy}, format={format}")


# ─── research 命令 ───────────────────────────────────────────────────────────


@research_app.command("ic")
def research_ic(
    factor: str = typer.Option(..., help="因子名称"),
    start: str = typer.Option("2020-01-01", help="起始日期"),
    end: str = typer.Option("2025-12-31", help="结束日期"),
) -> None:
    """IC 分析。"""
    console.print(f"[bold]IC分析[/bold]: {factor}, {start} ~ {end}")
    console.print("[yellow]TODO: 接入实际计算[/yellow]")


@research_app.command("backtest")
def research_backtest(
    strategy: str = typer.Option("multi_factor", help="策略名称"),
    start: str = typer.Option("2020-01-01", help="起始日期"),
    end: str = typer.Option("2025-12-31", help="结束日期"),
) -> None:
    """回测。"""
    console.print(f"[bold]回测[/bold]: {strategy}, {start} ~ {end}")
    console.print("[yellow]TODO: 接入实际回测[/yellow]")


# ─── notify 命令 ─────────────────────────────────────────────────────────


@notify_app.command("daily")
def notify_daily(
    day: str = typer.Option(None, "--date", help="目标交易日 YYYY-MM-DD，默认今天"),
    dry_run: bool = typer.Option(False, "--dry-run", help="只渲染到期消息，不发送、不更新状态"),
) -> None:
    """发送到期通知；失败记录按退避时间等待下次重试。"""
    from twilight.data.pg.repository import ConfigurationError, PgRepository
    from twilight.jobs.notify import DailyNotifyJob
    from twilight.notifications.serverchan import SendError, ServerChanClient

    try:
        run_date = date.fromisoformat(day) if day else None
    except ValueError as exc:
        raise typer.BadParameter(f"日期格式应为 YYYY-MM-DD: {exc}") from exc

    repository = None
    try:
        repository = PgRepository()
        sender = None if dry_run else ServerChanClient(max_attempts=1)
        result = DailyNotifyJob(repository, sender).run(
            trade_date=run_date,
            dry_run=dry_run,
        )
    except (ConfigurationError, SendError) as exc:
        console.print(f"[red]通知任务无法启动[/red]: {exc}", markup=False)
        raise typer.Exit(code=1) from exc
    finally:
        if repository is not None:
            repository.close()

    if dry_run:
        scope = run_date.isoformat() if run_date else "全部到期"
        console.print(f"[bold]通知预演[/bold]: {scope}，到期 {len(result.rendered)} 条")
        for message in result.rendered:
            console.print(f"\n{message.title}", markup=False)
            console.print(message.desp, markup=False)
        return

    console.print(
        f"[bold]通知任务[/bold]: 领取 {result.claimed}，成功 {result.sent}，"
        f"失败 {result.failed}，跳过 {result.skipped}"
    )
    if result.failed:
        raise typer.Exit(code=1)


# ─── dashboard 命令 ──────────────────────────────────────────────────────────


@app.command("dashboard")
def dashboard() -> None:
    """启动 Streamlit 看板。"""
    import subprocess
    import sys

    app_path = Path(__file__).parent / "dashboard" / "app.py"
    subprocess.run(
        [
            sys.executable,
            "-m",
            "streamlit",
            "run",
            str(app_path),
            "--server.address",
            "127.0.0.1",
            "--server.port",
            "8501",
        ]
    )


# ─── 入口 ────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    app()

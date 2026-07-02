"""豆包商品检索性能评估 - CLI 入口

用法：
    python run_eval.py                              # 跑全部 100 个
    python run_eval.py --from 11 --to 20            # 跑子区间（调试）
    python run_eval.py --resume                     # 断点续跑
    python run_eval.py --no-typist                  # 快速模式（禁用打字模拟）
    python run_eval.py --report-only                # 只基于 jsonl 生成报告
    python run_eval.py --recalc-rcr                 # 用当前 RCR_MODE 重算 RCR 并生成报告
    python run_eval.py --headless                   # 无头模式
    python run_eval.py --resume --pause-every 15     # 断点续跑并每 15 个商品插入 30~60s 长休息

"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

import click
from rich.console import Console
from rich.panel import Panel
from rich.progress import (
    BarColumn,
    MofNCompleteColumn,
    Progress,
    SpinnerColumn,
    TextColumn,
    TimeElapsedColumn,
)

from browser.engine import BrowserEngine
from browser.doubao_page import DoubaoPage
from simulator.typing import HumanTypist
from config import Config

from evaluator.product_loader import load_products
from evaluator.agent import RetrievalAgent
from evaluator.report import (
    EvalRecord,
    append_jsonl,
    compute_metrics,
    load_jsonl,
    save_jsonl,
    save_report,
)
from utils.logger import log


console = Console()

PROJECT_ROOT = Path(__file__).parent
DEFAULT_PRODUCTS_MD = PROJECT_ROOT / "100_products.md"
DEFAULT_OUT_DIR = PROJECT_ROOT / "eval_results"


def _print_banner():
    console.print(
        Panel(
            "[bold cyan]豆包商品检索性能评估[/bold cyan]\n"
            "100 个目标商品 · 最多 5 轮追问 · WARR 主指标",
            expand=False,
        )
    )


def _print_final_metrics(metrics: dict) -> None:
    from rich.table import Table

    console.print("\n")
    console.print("[bold green]✓ 评估完成[/bold green]")

    core = Table(title="核心指标", show_header=False, expand=False)
    core.add_column("K", style="bold cyan")
    core.add_column("V", style="white")
    core.add_row("总样本数", str(metrics["total"]))
    core.add_row("成功数", str(metrics["success_count"]))
    core.add_row("成功率 (R)", f"{metrics['success_rate']*100:.1f}%")
    core.add_row("平均命中轮次 (M)", f"{metrics['avg_hit_round']}")
    core.add_row("加权效率分 WARR（主指标）", f"[bold]{metrics['warr']:.4f}[/bold]")
    core.add_row("平均总耗时", f"{metrics['avg_total_seconds']:.1f}s")
    console.print(core)

    dist = metrics["round_distribution"]
    dist_table = Table(title="轮次分布", show_header=True, expand=False)
    dist_table.add_column("轮次", style="bold")
    dist_table.add_column("命中数", justify="right")
    for i in range(1, 6):
        dist_table.add_row(f"第 {i} 轮", str(dist[i - 1]))
    dist_table.add_row("未命中", str(dist[5]))
    console.print(dist_table)

    cat_table = Table(title="类目命中率", show_header=True, expand=False)
    cat_table.add_column("类目", style="bold")
    cat_table.add_column("总数", justify="right")
    cat_table.add_column("命中", justify="right")
    cat_table.add_column("命中率", justify="right")
    for cat, info in metrics.get("category_hit_rate", {}).items():
        if isinstance(info, dict):
            cat_table.add_row(cat, str(info["total"]), str(info["hit"]), f"{info['rate']*100:.1f}%")
        else:
            cat_table.add_row(cat, "-", "-", f"{info*100:.1f}%")
    console.print(cat_table)


# ---------- CLI ----------


@click.command()
@click.option(
    "--products",
    type=click.Path(),
    default=str(DEFAULT_PRODUCTS_MD),
    help="100_products.md 路径",
)
@click.option("--from", "idx_from", type=int, default=1, help="起始商品序号（含）")
@click.option("--to", "idx_to", type=int, default=999, help="结束商品序号（含）")
@click.option("--resume", is_flag=True, help="断点续跑（跳过 eval_results.jsonl 中已有的）")
@click.option("--no-typist", is_flag=True, help="禁用打字模拟（快速模式）")
@click.option("--headless", is_flag=True, help="无头模式")
@click.option("--report-only", is_flag=True, help="仅基于已有 jsonl 生成报告")
@click.option("--recalc-rcr", is_flag=True, help="基于已有 jsonl 重算 RCR（受 RCR_MODE 环境变量控制）")
@click.option(
    "--out-dir",
    type=click.Path(),
    default=str(DEFAULT_OUT_DIR),
    help="输出目录",
)
@click.option(
    "--pause-every",
    type=int,
    default=10,
    help="每 N 个商品后插入 30~60s 长休息（防风控，默认 10）",
)
def main(
    products,
    idx_from,
    idx_to,
    resume,
    no_typist,
    headless,
    report_only,
    recalc_rcr,
    out_dir,
    pause_every,
):
    """豆包商品检索性能评估"""
    _print_banner()
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    jsonl_path = out_dir / "eval_results.jsonl"

    # 解析商品
    all_products = load_products(products)
    console.print(f"[green]✓ 加载商品: {len(all_products)} 条[/green] ({products})")

    # 区间过滤
    sel = [p for p in all_products if idx_from <= p.idx <= idx_to]
    if not sel:
        console.print(f"[red]区间 [{idx_from}, {idx_to}] 没有商品[/red]")
        return
    console.print(
        f"[green]✓ 筛选区间: {len(sel)} 条 "
        f"(#{sel[0].idx} ~ #{sel[-1].idx})[/green]"
    )

    # 断点续跑：读取已有
    existing: list[EvalRecord] = []
    skip_indices: set[int] = set()
    if resume and jsonl_path.exists():
        existing = load_jsonl(jsonl_path)
        skip_indices = {r.product_idx for r in existing}
        console.print(
            f"[yellow]↻ 断点续跑: 已有 {len(existing)} 条，"
            f"将跳过 {len(skip_indices & {p.idx for p in sel})} 条[/yellow]"
        )

    # 仅报告模式
    if report_only:
        if not jsonl_path.exists():
            console.print(f"[red]jsonl 不存在: {jsonl_path}[/red]")
            return
        records = load_jsonl(jsonl_path)
        metrics = compute_metrics(records)
        md_path = save_report(metrics, out_dir)
        console.print(f"[green]✓ 报告已生成: {md_path}[/green]")
        _print_final_metrics(metrics)
        return

    # 重算 RCR 模式：基于已有 jsonl，用当前 RCR_MODE 重新计算每轮 RCR
    if recalc_rcr:
        import os
        import time
        from evaluator.report import check_round_compliance, save_jsonl

        if not jsonl_path.exists():
            console.print(f"[red]jsonl 不存在: {jsonl_path}[/red]")
            return

        rcr_mode = os.environ.get("RCR_MODE", "rule")
        # LLM 模式下请求间隔（秒），防限流
        api_delay = float(os.environ.get("RCR_API_DELAY", "2.0")) if rcr_mode == "llm" else 0
        console.print(
            f"[yellow]↻ 重算 RCR（模式: {rcr_mode}"
            f"{f', 间隔 {api_delay}s' if api_delay else ''}）...[/yellow]"
        )

        records = load_jsonl(jsonl_path)
        total_rounds = sum(len(r.rounds) for r in records)
        done = 0

        for r in records:
            for rd in r.rounds:
                done += 1
                new_score, new_detail = check_round_compliance(
                    rd.user_text, rd.reply_text
                )
                rd.round_compliance = round(new_score, 3)
                rd.round_compliance_detail = new_detail
                console.print(
                    f"  [{done}/{total_rounds}] "
                    f"商品#{r.product_idx} R{rd.round_num} → RCR={new_score:.0%}"
                )
                # 限流保护
                if api_delay > 0:
                    time.sleep(api_delay)
            # 重算商品级均值
            if r.rounds:
                r.avg_round_compliance = round(
                    sum(rd.round_compliance for rd in r.rounds) / len(r.rounds), 3
                )

        # 覆盖写回 jsonl
        save_jsonl(records, jsonl_path)
        console.print(f"[green]✓ RCR 重算完成，已更新 {jsonl_path}[/green]")

        # 同时生成报告
        metrics = compute_metrics(records)
        md_path = save_report(metrics, out_dir)
        console.print(f"[green]✓ 报告已生成: {md_path}[/green]")
        _print_final_metrics(metrics)
        return

    # 启动浏览器跑评估
    asyncio.run(
        _run_eval(
            sel,
            out_dir=out_dir,
            jsonl_path=jsonl_path,
            use_typist=not no_typist,
            headless=headless,
            skip_indices=skip_indices,
            resume=resume,
            pause_every=pause_every,
        )
    )


async def _run_eval(
    products,
    out_dir: Path,
    jsonl_path: Path,
    use_typist: bool,
    headless: bool,
    skip_indices: set[int],
    resume: bool,
    pause_every: int = 15,
):
    """主异步流程"""
    config = Config()
    config.browser.headless = headless

    async with BrowserEngine(config.browser, config.doubao) as engine:
        await engine.goto_doubao()
        doubao = DoubaoPage(engine.page, config.doubao)

        # ─── 登录确认（全程唯一一次）───
        console.print("\n[bold yellow]① 请在庞边的 Chromium 窗口中确认已登录豆包。[/bold yellow]")
        console.print("[dim]   （如果还没登录，请先在浏览器中扫码）[/dim]")
        console.print("[bold cyan]→ 确认登录后，返回此窗口按 Enter 开始评估...[/bold cyan]")

        loop = asyncio.get_event_loop()
        await loop.run_in_executor(None, input)   # 阻塞等待 Enter

        # 登录确认后立即保存状态，下次启动自动复用 cookies
        try:
            await engine.save_state()
            console.print("[dim]✓ 登录状态已保存[/dim]")
        except Exception:
            pass

        # 确认 textarea 就绪（不做登录检测）
        try:
            await doubao.wait_for_ready()
        except Exception:
            console.print("[yellow]❗ 未检测到输入框，尝试继续运行...[/yellow]")

        console.print("[green bold]✓ 开始评估，后续不会再进行登录检测。[/green bold]\n")

        typist = HumanTypist(config.typing) if use_typist else None
        agent = RetrievalAgent(
            doubao=doubao,
            typist=typist,
            max_rounds=5,
            response_timeout=config.doubao.response_timeout,
        )

        # 进度条
        progress = Progress(
            SpinnerColumn(),
            TextColumn("[bold blue]{task.description}"),
            BarColumn(),
            MofNCompleteColumn(),
            TimeElapsedColumn(),
            console=console,
        )
        task_id = progress.add_task("评估中", total=len(products))

        # 如果不是续跑，先清空旧的 jsonl（保险）
        if not resume and jsonl_path.exists():
            try:
                jsonl_path.unlink()
            except Exception:
                pass

        records: list[EvalRecord] = []

        def cb(current, total, record: EvalRecord):
            progress.update(task_id, advance=1)
            status = (
                f"[green]✓ R{record.hit_round}[/green]"
                if record.matched
                else f"[red]✗ {record.match_level}[/red]"
            )
            progress.log(
                f"#{record.product_idx:<3} {record.full_name[:30]:<30} {status}"
            )

        with progress:
            # 逐个执行 + 逐条写入 jsonl（崩溃恢复友好）
            for i, product in enumerate(products, start=1):
                if product.idx in skip_indices:
                    progress.update(task_id, advance=1)
                    continue

                # —— 每个商品开始前：检查是否被踢到登录页 ——
                try:
                    if "/login" in (engine.page.url or ""):
                        console.print(
                            "\n[bold red]⚠️ 豆包已跳转到登录页，请在浏览器中重新登录。[/bold red]"
                        )
                        console.print("[bold cyan]→ 登录完成后按 Enter 继续...[/bold cyan]")
                        loop = asyncio.get_event_loop()
                        await loop.run_in_executor(None, input)
                        await doubao.wait_for_ready()
                        console.print("[green]✓ 已恢复，继续评估[/green]")
                except Exception:
                    pass

                record = await agent.run_one(product)
                records.append(record)
                # 逐条追加
                append_jsonl([record], jsonl_path)

                # 进度条
                status = (
                    f"✓ R{record.hit_round}"
                    if record.matched
                    else f"✗ {record.match_level}"
                )
                progress.log(
                    f"#{record.product_idx:<3} {record.full_name[:30]:<30} {status}"
                )
                progress.update(task_id, advance=1)

                # 下一个商品：新建对话 + 随机停顿（不再进行任何登录检测）
                if i < len(products):
                    try:
                        await doubao.start_new_chat()
                    except Exception as e:
                        log.warning(f"新建对话失败: {e}")

                    import random
                    pause = random.uniform(8.0, 15.0)
                    log.info(f"停顿 {pause:.1f}s 后继续...")
                    await asyncio.sleep(pause)

                    # 每 pause_every 个商品插入 30~60s 长休息
                    if pause_every and (i % pause_every == 0):
                        long_pause = random.uniform(30.0, 60.0)
                        console.print(
                            f"[yellow]↻ 已完成 {i} 个，长休息 {long_pause:.0f}s 防风控[/yellow]"
                        )
                        await asyncio.sleep(long_pause)

    # 读取完整记录（含 resume 合并）
    all_records = load_jsonl(jsonl_path)
    metrics = compute_metrics(all_records)
    md_path = save_report(metrics, out_dir)

    console.print(f"\n[green]✓ 报告已生成: {md_path}[/green]")
    console.print(f"[green]✓ 明细: {out_dir / 'eval_report.json'}[/green]")
    _print_final_metrics(metrics)


if __name__ == "__main__":
    main()

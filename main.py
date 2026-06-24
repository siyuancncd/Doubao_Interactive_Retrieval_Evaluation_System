"""智能按键精灵 - 自动化豆包网页对话 CLI 入口"""

import asyncio
import sys
from pathlib import Path

import click
from rich.console import Console
from rich.panel import Panel
from rich.table import Table
from rich.progress import Progress, SpinnerColumn, TextColumn

from config import Config, TASKS_INPUT_DIR, TASKS_OUTPUT_DIR
from browser.engine import BrowserEngine
from browser.doubao_page import DoubaoPage
from simulator.typing import HumanTypist
from intelligence.decision import DecisionMaker
from task_queue.io_handler import IOHandler
from task_queue.queue_manager import QueueManager
from utils.logger import log

console = Console()


def print_banner():
    """打印启动 Banner"""
    banner = """
[bold cyan]╔══════════════════════════════════════════╗
║      🤖 智能按键精灵 - 豆包对话助手      ║
║                                          ║
║  Playwright + Claude AI + 人类模拟       ║
╚══════════════════════════════════════════╝[/bold cyan]
"""
    console.print(banner)


def print_summary(results):
    """打印任务执行摘要"""
    table = Table(title="📊 任务执行摘要", show_header=True, header_style="bold cyan")
    table.add_column("任务 ID", style="white")
    table.add_column("状态", style="bold")
    table.add_column("轮次", justify="right")
    table.add_column("平均质量", justify="right")
    table.add_column("耗时(s)", justify="right")

    for r in results:
        status_color = {
            "completed": "green",
            "failed": "red",
            "paused": "yellow",
            "pending": "dim",
        }.get(r.status, "white")

        avg_quality = r.summary.get("avg_quality", "N/A")
        turns = r.summary.get("total_turns", 0)

        # 计算总耗时
        total_duration = sum(t.duration_seconds for t in r.turns)

        table.add_row(
            r.id,
            f"[{status_color}]{r.status}[/{status_color}]",
            str(turns),
            str(avg_quality),
            f"{total_duration:.1f}",
        )

    console.print(table)


@click.group()
@click.option("--headless", is_flag=True, help="无头模式运行（不显示浏览器窗口）")
@click.option("--slow-mo", type=int, default=0, help="Playwright 慢动作（毫秒），调试用")
@click.pass_context
def cli(ctx, headless, slow_mo):
    """🤖 智能按键精灵 - 自动化豆包网页对话"""
    ctx.ensure_object(dict)
    config = Config()
    config.browser.headless = headless
    config.browser.slow_mo = slow_mo
    ctx.obj["config"] = config


@cli.command()
@click.argument("task_files", nargs=-1, type=click.Path(exists=True))
@click.option("--dir", "task_dir", type=click.Path(), default=None,
              help="加载目录下所有任务文件")
@click.option("--no-typist", is_flag=True, help="禁用人类打字模拟（快速模式）")
@click.pass_context
def run(ctx, task_files, task_dir, no_typist):
    """运行任务

    可指定一个或多个任务文件，或使用 --dir 加载整个目录。
    不指定时默认加载 tasks/input/ 目录下所有任务。

    示例:
        python main.py run tasks/input/sample_task.json
        python main.py run --dir tasks/input/
        python main.py run  # 默认加载 tasks/input/
    """
    config = ctx.obj["config"]
    print_banner()

    # 加载任务
    tasks = []
    if task_files:
        for f in task_files:
            try:
                tasks.append(IOHandler.load_task(f))
            except Exception as e:
                console.print(f"[red]加载任务失败 {f}: {e}[/red]")
    elif task_dir:
        tasks = IOHandler.load_task_directory(task_dir)
    else:
        tasks = IOHandler.load_task_directory(str(TASKS_INPUT_DIR))

    if not tasks:
        console.print("[yellow]未找到任务文件。使用 'python main.py sample' 创建示例任务。[/yellow]")
        return

    console.print(f"[green]已加载 {len(tasks)} 个任务[/green]\n")

    # 运行主循环
    asyncio.run(_run_tasks(config, tasks, use_typist=not no_typist))


async def _run_tasks(config, tasks, use_typist=True):
    """异步执行任务"""
    async with BrowserEngine(config.browser, config.doubao) as engine:
        # 打开豆包页面
        await engine.goto_doubao()

        doubao_page = DoubaoPage(engine.page, config.doubao)

        # 检测登录
        if await doubao_page.is_login_required():
            console.print("\n[bold yellow]⚠️ 需要登录！请在浏览器窗口中完成登录。[/bold yellow]")
            console.print("[dim]登录完成后将自动继续...[/dim]")
            await doubao_page.wait_for_login()

        await doubao_page.wait_for_ready()
        console.print("[green]✓ 豆包页面就绪[/green]\n")

        # 初始化组件
        typist = HumanTypist(config.typing) if use_typist else None
        decision_maker = DecisionMaker(config.llm, config.task)
        queue_manager = QueueManager(engine, doubao_page, decision_maker, typist)

        # 执行任务
        results = await queue_manager.run_tasks(tasks)

        # 保存结果
        for result in results:
            IOHandler.save_result(result, str(TASKS_OUTPUT_DIR))

        # 打印摘要
        print_summary(results)

        console.print(f"\n[green]✓ 所有结果已保存到 {TASKS_OUTPUT_DIR}[/green]")


@cli.command()
@click.option("--output", "-o", type=click.Path(), default=None, help="输出路径")
def sample(output):
    """创建示例任务文件"""
    if output is None:
        output = str(TASKS_INPUT_DIR / "sample_task.json")
    path = IOHandler.create_sample_task(output)
    console.print(f"[green]✓ 示例任务已创建: {path}[/green]")
    console.print("\n[dim]编辑该文件自定义你的问题，然后运行:[/dim]")
    console.print(f"  python main.py run {path}")


@cli.command()
@click.argument("task_file", type=click.Path(exists=True))
def show(task_file):
    """查看任务文件内容"""
    from rich.syntax import Syntax
    import json

    with open(task_file, "r", encoding="utf-8") as f:
        data = json.load(f)

    formatted = json.dumps(data, ensure_ascii=False, indent=2)
    syntax = Syntax(formatted, "json", theme="monokai", line_numbers=True)
    console.print(Panel(syntax, title=f"📋 {task_file}"))


@cli.command()
@click.argument("result_file", type=click.Path(exists=True))
def report(result_file):
    """查看任务结果报告"""
    import json

    with open(result_file, "r", encoding="utf-8") as f:
        data = json.load(f)

    console.print(f"\n[bold]📊 任务报告: {data['id']}[/bold]")
    console.print(f"状态: {data['status']}")
    console.print(f"开始: {data.get('started_at', 'N/A')}")
    console.print(f"结束: {data.get('completed_at', 'N/A')}")

    if data.get("error"):
        console.print(f"[red]错误: {data['error']}[/red]")

    table = Table(show_header=True, header_style="bold")
    table.add_column("#", style="dim", width=3)
    table.add_column("问题", max_width=40)
    table.add_column("回复", max_width=50)
    table.add_column("质量", justify="right", width=5)
    table.add_column("追问", justify="right", width=5)

    for i, turn in enumerate(data.get("turns", []), 1):
        quality_color = "green" if turn.get("quality", 0) >= 7 else "yellow"
        table.add_row(
            str(i),
            turn["question"][:40],
            turn["response"][:50] + ("..." if len(turn["response"]) > 50 else ""),
            f"[{quality_color}]{turn.get('quality', 'N/A')}[/{quality_color}]",
            str(len(turn.get("followups", []))),
        )

    console.print(table)


@cli.command()
def status():
    """查看系统状态"""
    config = Config()

    table = Table(title="⚙️ 系统状态", show_header=False)
    table.add_column("项目", style="bold cyan")
    table.add_column("值")

    table.add_row("豆包 URL", config.doubao.url)
    table.add_row("浏览器模式", "headless" if config.browser.headless else "headed")
    table.add_row("状态文件", config.browser.state_file)
    table.add_row("任务输入目录", str(TASKS_INPUT_DIR))
    table.add_row("任务输出目录", str(TASKS_OUTPUT_DIR))

    api_key_status = "[green]已配置[/green]" if config.llm.api_key else "[red]未配置[/red]"
    table.add_row("Claude API Key", api_key_status)
    table.add_row("LLM 模型", config.llm.model)

    table.add_row("打字模拟", f"基础延迟 {config.typing.base_delay_ms}ms")
    table.add_row("追问上限", str(config.task.max_follow_ups))
    table.add_row("质量阈值", str(config.task.quality_threshold))

    console.print(table)


if __name__ == "__main__":
    cli()

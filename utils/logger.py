"""日志工具"""

import logging
from pathlib import Path
from rich.logging import RichHandler

# 确保 logs 目录存在
LOGS_DIR = Path(__file__).parent.parent / "logs"
LOGS_DIR.mkdir(exist_ok=True)


def setup_logger(name: str = "doubao_bot", level: int = logging.INFO) -> logging.Logger:
    """配置并返回 logger"""
    logger = logging.getLogger(name)
    if logger.handlers:
        return logger

    logger.setLevel(level)

    # Rich handler - 漂亮的终端输出
    rich_handler = RichHandler(
        rich_tracebacks=True,
        show_time=True,
        show_path=False,
        markup=True,
    )
    rich_handler.setLevel(level)

    # 文件 handler - 记录详细日志（不截断）
    file_handler = logging.FileHandler(
        LOGS_DIR / "doubao_bot.log", encoding="utf-8", mode="a"
    )
    file_handler.setLevel(logging.DEBUG)
    file_handler.setFormatter(logging.Formatter(
        "%(asctime)s | %(levelname)-8s | %(name)s | %(message)s"
    ))

    logger.addHandler(rich_handler)
    logger.addHandler(file_handler)

    return logger


def setup_conv_logger() -> logging.Logger:
    """对话专用 logger：完整记录每轮 USER 输入和豆包回复"""
    name = "doubao_conv"
    logger = logging.getLogger(name)
    if logger.handlers:
        return logger

    logger.setLevel(logging.INFO)
    logger.propagate = False  # 不向上传播，只写到对话日志文件

    fh = logging.FileHandler(
        LOGS_DIR / "conversation.log", encoding="utf-8", mode="a"
    )
    fh.setLevel(logging.INFO)
    fh.setFormatter(logging.Formatter("%(message)s"))  # 纯消息，不加时间前缀
    logger.addHandler(fh)

    return logger


# 全局实例
log = setup_logger()
conv_log = setup_conv_logger()

"""重试与错误恢复工具"""

import asyncio
import functools
import random
from typing import TypeVar, Callable, Any

from utils.logger import log

T = TypeVar("T")


async def async_retry(
    func: Callable,
    *args,
    max_retries: int = 3,
    base_delay: float = 1.0,
    max_delay: float = 30.0,
    exponential: bool = True,
    retry_on: tuple = (Exception,),
    **kwargs,
) -> Any:
    """异步重试包装器

    Args:
        func: 要执行的异步函数
        max_retries: 最大重试次数
        base_delay: 基础延迟秒数
        max_delay: 最大延迟秒数
        exponential: 是否指数退避
        retry_on: 需要重试的异常类型
    """
    last_error = None

    for attempt in range(max_retries + 1):
        try:
            return await func(*args, **kwargs)
        except retry_on as e:
            last_error = e
            if attempt == max_retries:
                log.error(f"[重试] 达到最大重试次数 ({max_retries})，操作失败: {e}")
                raise

            if exponential:
                delay = min(base_delay * (2 ** attempt), max_delay)
            else:
                delay = base_delay

            # 添加随机抖动
            jitter = random.uniform(0, delay * 0.3)
            total_delay = delay + jitter

            log.warning(
                f"[重试] 第 {attempt + 1}/{max_retries} 次失败: {e}，"
                f"{total_delay:.1f}s 后重试..."
            )
            await asyncio.sleep(total_delay)

    raise last_error


def with_retry(max_retries: int = 3, base_delay: float = 1.0):
    """装饰器形式的重试包装"""
    def decorator(func: Callable) -> Callable:
        @functools.wraps(func)
        async def wrapper(*args, **kwargs):
            return await async_retry(
                func, *args, max_retries=max_retries,
                base_delay=base_delay, **kwargs
            )
        return wrapper
    return decorator

"""鼠标移动模拟 - 贝塞尔曲线轨迹、微抖动、悬停"""

import asyncio
import math
import random

from config import MouseConfig
from utils.logger import log


class HumanMouse:
    """模拟人类鼠标移动"""

    def __init__(self, config: MouseConfig = None):
        self.config = config or MouseConfig()

    def _bezier_point(self, t: float, p0: tuple, p1: tuple, p2: tuple, p3: tuple) -> tuple:
        """计算三次贝塞尔曲线上的点

        B(t) = (1-t)³P₀ + 3(1-t)²tP₁ + 3(1-t)t²P₂ + t³P₃
        """
        u = 1 - t
        return (
            u**3 * p0[0] + 3 * u**2 * t * p1[0] + 3 * u * t**2 * p2[0] + t**3 * p3[0],
            u**3 * p0[1] + 3 * u**2 * t * p1[1] + 3 * u * t**2 * p2[1] + t**3 * p3[1],
        )

    def _generate_path(self, start: tuple, end: tuple) -> list[tuple]:
        """生成贝塞尔曲线路径点"""
        dx = end[0] - start[0]
        dy = end[1] - start[1]

        # 生成两个随机控制点，使路径更自然
        cp1 = (
            start[0] + dx * random.uniform(0.2, 0.5) + random.uniform(-30, 30),
            start[1] + dy * random.uniform(0.1, 0.4) + random.uniform(-30, 30),
        )
        cp2 = (
            start[0] + dx * random.uniform(0.5, 0.8) + random.uniform(-20, 20),
            start[1] + dy * random.uniform(0.6, 0.9) + random.uniform(-20, 20),
        )

        path = []
        steps = self.config.steps

        for i in range(steps + 1):
            t = i / steps
            x, y = self._bezier_point(t, start, cp1, cp2, end)

            # 添加微小抖动
            jitter = self.config.jitter_range
            x += random.uniform(-jitter, jitter)
            y += random.uniform(-jitter, jitter)

            path.append((int(x), int(y)))

        # 确保最后一个点精确到达目标
        path[-1] = end

        return path

    async def move_to(self, page, x: int, y: int) -> None:
        """将鼠标移动到指定坐标

        Args:
            page: Playwright Page 对象
            x: 目标 X 坐标
            y: 目标 Y 坐标
        """
        # 获取当前鼠标位置（使用页面中心作为近似起点）
        viewport = page.viewport_size
        start_x = viewport["width"] // 2 + random.randint(-100, 100)
        start_y = viewport["height"] // 2 + random.randint(-50, 50)

        path = self._generate_path((start_x, start_y), (x, y))

        for px, py in path:
            await page.mouse.move(px, py)
            # 步间延迟：模拟人类移动速度（开始慢→中间快→结束慢）
            await asyncio.sleep(random.uniform(0.005, 0.02))

    async def move_to_element(self, page, selector: str) -> None:
        """将鼠标移动到元素中心

        Args:
            page: Playwright Page 对象
            selector: 元素选择器
        """
        element = page.locator(selector).first
        box = await element.bounding_box()
        if box is None:
            log.warning(f"无法获取元素位置: {selector}，直接点击")
            await element.hover()
            return

        # 移动到元素范围内的随机位置（而非精确中心）
        target_x = int(box["x"] + box["width"] * random.uniform(0.3, 0.7))
        target_y = int(box["y"] + box["height"] * random.uniform(0.3, 0.7))

        await self.move_to(page, target_x, target_y)

    async def click_element(self, page, selector: str) -> None:
        """模拟人类点击元素

        Args:
            page: Playwright Page 对象
            selector: 元素选择器
        """
        await self.move_to_element(page, selector)

        # 点击前短暂悬停
        await asyncio.sleep(self.config.hover_delay_ms / 1000.0)

        element = page.locator(selector).first
        await element.click()

    async def click_at(self, page, x: int, y: int) -> None:
        """模拟人类点击指定坐标"""
        await self.move_to(page, x, y)
        await asyncio.sleep(self.config.hover_delay_ms / 1000.0)
        await page.mouse.click(x, y)

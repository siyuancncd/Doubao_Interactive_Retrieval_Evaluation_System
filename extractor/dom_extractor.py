"""DOM 选择器提取回复内容"""

from playwright.async_api import Page
from utils.logger import log


class DOMExtractor:
    """从 DOM 中提取 AI 回复内容"""

    # 按优先级排列的选择器列表
    RESPONSE_SELECTORS = [
        '[data-testid="message-assistant"]',
        '[class*="message"][class*="assistant"]',
        '[class*="response-message"]',
        '[data-role="assistant"]',
        '.chat-message.assistant .message-content',
        '[class*="bot-message"]',
        '[class*="ai-message"]',
        '[class*="answer"]',
    ]

    # 代码块选择器
    CODE_BLOCK_SELECTORS = [
        "pre code",
        "pre",
        '[class*="code-block"]',
    ]

    def __init__(self, page: Page):
        self.page = page

    async def extract_last_response(self) -> str | None:
        """提取最后一条 AI 回复

        Returns:
            回复文本，失败返回 None
        """
        for selector in self.RESPONSE_SELECTORS:
            try:
                elements = self.page.locator(selector)
                count = await elements.count()
                if count > 0:
                    last = elements.nth(count - 1)
                    text = await last.inner_text()
                    text = text.strip()
                    if text:
                        log.debug(f"DOM 提取成功 (selector={selector})")
                        return text
            except Exception:
                continue

        log.warning("DOM 提取失败：所有选择器均未匹配")
        return None

    async def extract_all_responses(self) -> list[str]:
        """提取所有 AI 回复"""
        for selector in self.RESPONSE_SELECTORS:
            try:
                elements = self.page.locator(selector)
                count = await elements.count()
                if count > 0:
                    responses = []
                    for i in range(count):
                        text = await elements.nth(i).inner_text()
                        text = text.strip()
                        if text:
                            responses.append(text)
                    if responses:
                        return responses
            except Exception:
                continue
        return []

    async def extract_code_blocks(self, response_selector: str = None) -> list[str]:
        """从最后一条回复中提取代码块"""
        if response_selector:
            parent = self.page.locator(response_selector).last
        else:
            for sel in self.RESPONSE_SELECTORS:
                try:
                    el = self.page.locator(sel).last
                    if await el.count() > 0:
                        parent = el
                        break
                except Exception:
                    continue
            else:
                return []

        code_blocks = []
        for code_sel in self.CODE_BLOCK_SELECTORS:
            try:
                blocks = parent.locator(code_sel)
                count = await blocks.count()
                for i in range(count):
                    code = await blocks.nth(i).inner_text()
                    code = code.strip()
                    if code:
                        code_blocks.append(code)
                if code_blocks:
                    break
            except Exception:
                continue

        return code_blocks

    async def is_generating(self) -> bool:
        """检查是否正在生成回复"""
        generating_indicators = [
            'button:has-text("停止")',
            'button:has-text("Stop")',
            '[class*="stop"]',
            '[class*="generating"]',
            '[class*="typing"]',
            '[class*="loading"]',
        ]
        for selector in generating_indicators:
            try:
                el = self.page.locator(selector).first
                if await el.is_visible():
                    return True
            except Exception:
                continue
        return False

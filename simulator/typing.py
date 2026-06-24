"""人类打字模拟 - 随机延迟、偶尔纠错、分段输入"""

import asyncio
import random
import string

from config import TypingConfig
from utils.logger import log


class HumanTypist:
    """模拟人类打字行为"""

    # 键盘上相邻按键，用于模拟打错字
    NEARBY_KEYS = {
        'a': 'sqwz', 'b': 'vghn', 'c': 'xdfv', 'd': 'serfcx',
        'e': 'wsdfr', 'f': 'drtgvc', 'g': 'ftyhbv', 'h': 'gyujnb',
        'i': 'ujklo', 'j': 'huiknm', 'k': 'jiolm', 'l': 'kop',
        'm': 'njk', 'n': 'bhjm', 'o': 'iklp', 'p': 'ol',
        'q': 'wa', 'r': 'edft', 's': 'awedxz', 't': 'rfgy',
        'u': 'yhjki', 'v': 'cfgb', 'w': 'qase', 'x': 'zsdc',
        'y': 'tghu', 'z': 'asx',
    }

    def __init__(self, config: TypingConfig = None):
        self.config = config or TypingConfig()

    def _get_key_delay(self) -> float:
        """生成单次击键延迟（秒）"""
        delay = random.gauss(self.config.base_delay_ms, self.config.std_dev_ms)
        delay = max(self.config.min_delay_ms, min(self.config.max_delay_ms, delay))
        return delay / 1000.0

    def _get_nearby_char(self, char: str) -> str:
        """获取键盘上相邻的字符（模拟打错字）"""
        lower = char.lower()
        if lower in self.NEARBY_KEYS:
            nearby = random.choice(self.NEARBY_KEYS[lower])
            return nearby.upper() if char.isupper() else nearby
        return char

    def _split_into_segments(self, text: str) -> list[str]:
        """将文本分成多个输入段"""
        segments = []
        pos = 0
        while pos < len(text):
            seg_len = random.randint(
                self.config.segment_min_length,
                self.config.segment_max_length,
            )
            # 尝试在标点处断句
            end = min(pos + seg_len, len(text))
            if end < len(text):
                # 在段落内找最后一个标点或空格
                for punct in '，。！？、；：,.!?; ':
                    last_punct = text[pos:end].rfind(punct)
                    if last_punct > seg_len // 2:
                        end = pos + last_punct + 1
                        break

            segments.append(text[pos:end])
            pos = end

        return segments if segments else [text]

    async def type_text(self, page, selector: str, text: str) -> None:
        """模拟人类输入文本

        Args:
            page: Playwright Page 对象
            selector: 输入框选择器
            text: 要输入的文本
        """
        log.debug(f"模拟输入 ({len(text)} 字符)...")

        input_el = page.locator(selector).first
        await input_el.click()
        await asyncio.sleep(random.uniform(0.1, 0.3))

        # 分段输入
        segments = self._split_into_segments(text)

        for seg_idx, segment in enumerate(segments):
            if seg_idx > 0:
                # 段间停顿
                pause = random.uniform(*self.config.segment_pause_range)
                log.debug(f"  段间停顿 {pause:.1f}s")
                await asyncio.sleep(pause)

            # 逐字符输入
            for i, char in enumerate(segment):
                # 偶尔思考停顿
                if random.random() < self.config.thinking_pause_rate:
                    think_time = random.uniform(*self.config.thinking_pause_range)
                    log.debug(f"  思考停顿 {think_time:.1f}s")
                    await asyncio.sleep(think_time)

                # 偶尔打错字（仅对字母）
                if (
                    char.isalpha()
                    and random.random() < self.config.typo_rate
                ):
                    wrong_char = self._get_nearby_char(char)
                    await input_el.type(wrong_char, delay=0)
                    await asyncio.sleep(self._get_key_delay())
                    # 发现打错了，backspace 纠正
                    await input_el.press("Backspace")
                    await asyncio.sleep(random.uniform(0.1, 0.3))

                # 正常输入字符
                await input_el.type(char, delay=0)
                await asyncio.sleep(self._get_key_delay())

        log.debug("模拟输入完成")

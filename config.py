"""配置管理模块"""

import os
from pathlib import Path
from pydantic import BaseModel, Field


PROJECT_ROOT = Path(__file__).parent
STATE_DIR = PROJECT_ROOT / "state"
TASKS_INPUT_DIR = PROJECT_ROOT / "tasks" / "input"
TASKS_OUTPUT_DIR = PROJECT_ROOT / "tasks" / "output"

# 确保目录存在
STATE_DIR.mkdir(exist_ok=True)
TASKS_INPUT_DIR.mkdir(parents=True, exist_ok=True)
TASKS_OUTPUT_DIR.mkdir(parents=True, exist_ok=True)


class TypingConfig(BaseModel):
    """打字模拟参数"""
    base_delay_ms: float = 80          # 基础击键延迟（毫秒）
    std_dev_ms: float = 40             # 延迟标准差
    min_delay_ms: float = 30           # 最小延迟
    max_delay_ms: float = 250          # 最大延迟
    typo_rate: float = 0.02            # 打错字概率
    thinking_pause_rate: float = 0.05  # 思考停顿概率
    thinking_pause_range: tuple[float, float] = (1.0, 3.0)  # 思考停顿秒数
    segment_min_length: int = 10       # 分段输入最小字符数
    segment_max_length: int = 30       # 分段输入最大字符数
    segment_pause_range: tuple[float, float] = (0.5, 2.0)   # 段间停顿秒数


class MouseConfig(BaseModel):
    """鼠标模拟参数"""
    steps: int = 20                    # 贝塞尔曲线步数
    jitter_range: float = 3.0          # 抖动范围（像素）
    hover_delay_ms: int = 100          # 点击前悬停延迟


class BrowserConfig(BaseModel):
    """浏览器配置"""
    headless: bool = False
    slow_mo: int = 0                   # Playwright 慢动作（调试用）
    viewport_width: int = 1280
    viewport_height: int = 800
    state_file: str = str(STATE_DIR / "browser_state.json")
    user_agent: str = (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    )


class DoubaoConfig(BaseModel):
    """豆包页面配置"""
    url: str = "https://www.doubao.com/chat/"
    input_selector: str = "textarea"
    send_button_selector: str = 'button[data-testid="send-button"], button.send-button'
    response_selector: str = '[data-testid="message-assistant"], .message-assistant'
    stop_button_selector: str = (
        'button[data-testid="stop-button"], '
        '.stop-button, '
        '[class*="stop-btn"], '
        '[class*="StopBtn"], '
        '[class*="stop_btn"], '
        'button:has-text("停止"), '
        'button:has-text("停止生成")'
    )
    new_chat_selector: str = '[data-testid="new-chat"], .new-chat-button'
    response_timeout: float = 60.0     # 等待回复超时（秒）
    page_load_timeout: float = 30.0    # 页面加载超时（秒）


class LLMConfig(BaseModel):
    """LLM 裁判配置"""
    api_key: str = Field(default_factory=lambda: os.environ.get("ANTHROPIC_API_KEY", ""))
    model: str = "claude-sonnet-4-6"
    max_tokens: int = 1024
    temperature: float = 0.3


class TaskConfig(BaseModel):
    """任务默认配置"""
    max_follow_ups: int = 3
    quality_threshold: int = 7         # 回复质量阈值（0-10）
    pause_between_questions: tuple[float, float] = (5.0, 15.0)
    pause_between_tasks: tuple[float, float] = (10.0, 30.0)


class Config(BaseModel):
    """全局配置"""
    typing: TypingConfig = TypingConfig()
    mouse: MouseConfig = MouseConfig()
    browser: BrowserConfig = BrowserConfig()
    doubao: DoubaoConfig = DoubaoConfig()
    llm: LLMConfig = LLMConfig()
    task: TaskConfig = TaskConfig()

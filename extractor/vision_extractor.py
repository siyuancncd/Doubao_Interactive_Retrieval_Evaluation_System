"""视觉提取 - 截图 + 视觉模型识别回复文本（DOM 提取的备用方案）"""

import base64
import io
from PIL import Image

from config import LLMConfig
from utils.logger import log


class VisionExtractor:
    """使用视觉模型从截图中提取回复文本"""

    def __init__(self, llm_config: LLMConfig = None):
        self.config = llm_config or LLMConfig()
        self._client = None

    def _get_client(self):
        """延迟初始化 Anthropic 客户端"""
        if self._client is None:
            import anthropic
            self._client = anthropic.Anthropic(api_key=self.config.api_key)
        return self._client

    def _image_to_base64(self, image_bytes: bytes) -> str:
        """将图片字节数据转为 base64"""
        return base64.standard_b64encode(image_bytes).decode("utf-8")

    def _crop_chat_area(self, image_bytes: bytes) -> bytes:
        """裁剪截图中的聊天区域，减少干扰"""
        img = Image.open(io.BytesIO(image_bytes))
        width, height = img.size

        # 裁剪中间聊天区域（跳过顶部导航和底部输入框）
        top = int(height * 0.1)
        bottom = int(height * 0.85)
        left = int(width * 0.1)
        right = int(width * 0.9)

        cropped = img.crop((left, top, right, bottom))

        buffer = io.BytesIO()
        cropped.save(buffer, format="PNG")
        return buffer.getvalue()

    async def extract_response(self, screenshot_bytes: bytes) -> str | None:
        """从截图中提取 AI 回复文本

        Args:
            screenshot_bytes: 页面截图的字节数据

        Returns:
            提取到的回复文本，失败返回 None
        """
        if not self.config.api_key:
            log.warning("未配置 ANTHROPIC_API_KEY，视觉提取不可用")
            return None

        log.info("使用视觉模型提取回复...")

        try:
            # 裁剪聊天区域
            cropped = self._crop_chat_area(screenshot_bytes)
            img_base64 = self._image_to_base64(cropped)

            client = self._get_client()
            response = client.messages.create(
                model=self.config.model,
                max_tokens=self.config.max_tokens,
                messages=[
                    {
                        "role": "user",
                        "content": [
                            {
                                "type": "image",
                                "source": {
                                    "type": "base64",
                                    "media_type": "image/png",
                                    "data": img_base64,
                                },
                            },
                            {
                                "type": "text",
                                "text": (
                                    "这是一个 AI 聊天页面的截图。请提取截图中最后一条 AI 助手的回复内容。"
                                    "只返回回复的纯文本内容，不要包含任何额外说明、标记或格式化。"
                                    "如果看不到 AI 回复，请返回 'NO_RESPONSE_FOUND'。"
                                ),
                            },
                        ],
                    }
                ],
            )

            result = response.content[0].text.strip()

            if result == "NO_RESPONSE_FOUND":
                log.warning("视觉模型未找到回复内容")
                return None

            log.info(f"视觉提取成功: {result[:80]}{'...' if len(result) > 80 else ''}")
            return result

        except Exception as e:
            log.error(f"视觉提取失败: {e}")
            return None

    async def locate_element(self, screenshot_bytes: bytes, description: str) -> tuple[int, int] | None:
        """从截图中定位页面元素的坐标

        Args:
            screenshot_bytes: 页面截图
            description: 要定位的元素描述（如"发送按钮"）

        Returns:
            (x, y) 坐标元组，失败返回 None
        """
        if not self.config.api_key:
            return None

        try:
            img_base64 = self._image_to_base64(screenshot_bytes)

            client = self._get_client()
            response = client.messages.create(
                model=self.config.model,
                max_tokens=256,
                messages=[
                    {
                        "role": "user",
                        "content": [
                            {
                                "type": "image",
                                "source": {
                                    "type": "base64",
                                    "media_type": "image/png",
                                    "data": img_base64,
                                },
                            },
                            {
                                "type": "text",
                                "text": (
                                    f"这是一个网页截图。请找到「{description}」的位置，"
                                    "返回它的中心坐标。格式为 JSON：{{\"x\": 数字, \"y\": 数字}}。"
                                    "只返回 JSON，不要其他内容。"
                                ),
                            },
                        ],
                    }
                ],
            )

            import json
            result = json.loads(response.content[0].text.strip())
            x, y = int(result["x"]), int(result["y"])
            log.info(f"视觉定位「{description}」→ ({x}, {y})")
            return (x, y)

        except Exception as e:
            log.error(f"视觉定位失败: {e}")
            return None

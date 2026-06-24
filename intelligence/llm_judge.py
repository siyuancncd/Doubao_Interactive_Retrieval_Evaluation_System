"""LLM 裁判 - 使用 Claude 评估回复质量和决策"""

import json
from dataclasses import dataclass
from typing import Optional

from config import LLMConfig
from utils.logger import log


@dataclass
class Evaluation:
    """LLM 评估结果"""
    quality_score: int           # 0-10
    is_complete: bool
    suggested_followup: Optional[str]
    reasoning: str


class LLMJudge:
    """使用 Claude 评估豆包回复质量"""

    SYSTEM_PROMPT = """你是一个专业的 AI 回复质量评估员。你的任务是评估一个 AI 助手对用户问题的回复质量。

请从以下维度评估：
1. 准确性：回复是否正确回答了问题
2. 完整性：回复是否充分、全面
3. 有用性：回复对用户是否有帮助
4. 清晰度：回复是否结构清晰、易于理解

请严格按照 JSON 格式返回评估结果，不要包含其他内容。"""

    EVAL_PROMPT_TEMPLATE = """请评估以下 AI 回复的质量：

## 用户的问题
{question}

## 对话上下文
{context}

## AI 的回复
{response}

请返回 JSON 格式的评估结果：
{{
  "quality_score": <0-10 的整数>,
  "is_complete": <true 或 false，回复是否完整>,
  "suggested_followup": "<建议的追问文本，如果不需要追问则为 null>",
  "reasoning": "<简短的评估理由>"
}}"""

    def __init__(self, config: LLMConfig = None):
        self.config = config or LLMConfig()
        self._client = None

    def _get_client(self):
        """延迟初始化 Anthropic 客户端"""
        if self._client is None:
            import anthropic
            self._client = anthropic.Anthropic(api_key=self.config.api_key)
        return self._client

    async def evaluate(
        self,
        question: str,
        response: str,
        context: list[dict] = None,
    ) -> Evaluation:
        """评估 AI 回复质量

        Args:
            question: 用户的原始问题
            response: AI 的回复文本
            context: 对话历史上下文

        Returns:
            Evaluation 评估结果
        """
        if not self.config.api_key:
            log.warning("未配置 ANTHROPIC_API_KEY，LLM 裁判不可用")
            return Evaluation(
                quality_score=5,
                is_complete=True,
                suggested_followup=None,
                reasoning="LLM 裁判未配置，使用默认评分",
            )

        # 构建上下文文本
        context_text = "（无上下文）"
        if context:
            lines = []
            for turn in context[-5:]:  # 最近 5 轮
                lines.append(f"用户: {turn.get('question', '')}")
                lines.append(f"AI: {turn.get('response', '')[:200]}")
            context_text = "\n".join(lines)

        prompt = self.EVAL_PROMPT_TEMPLATE.format(
            question=question,
            context=context_text,
            response=response,
        )

        try:
            client = self._get_client()
            api_response = client.messages.create(
                model=self.config.model,
                max_tokens=self.config.max_tokens,
                system=self.SYSTEM_PROMPT,
                messages=[{"role": "user", "content": prompt}],
            )

            result_text = api_response.content[0].text.strip()

            # 尝试解析 JSON（处理可能的 markdown 包裹）
            if result_text.startswith("```"):
                result_text = result_text.split("```")[1]
                if result_text.startswith("json"):
                    result_text = result_text[4:]
                result_text = result_text.strip()

            data = json.loads(result_text)

            evaluation = Evaluation(
                quality_score=int(data.get("quality_score", 5)),
                is_complete=bool(data.get("is_complete", True)),
                suggested_followup=data.get("suggested_followup"),
                reasoning=data.get("reasoning", "无评估理由"),
            )

            log.info(
                f"LLM 评估: score={evaluation.quality_score}, "
                f"complete={evaluation.is_complete} | {evaluation.reasoning[:60]}"
            )
            return evaluation

        except json.JSONDecodeError as e:
            log.error(f"LLM 返回格式错误: {e}")
            return Evaluation(
                quality_score=5,
                is_complete=True,
                suggested_followup=None,
                reasoning=f"LLM 返回解析失败: {e}",
            )
        except Exception as e:
            log.error(f"LLM 评估失败: {e}")
            return Evaluation(
                quality_score=5,
                is_complete=True,
                suggested_followup=None,
                reasoning=f"LLM 评估异常: {e}",
            )

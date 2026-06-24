"""规则引擎 - 基于关键词和模式的快速决策"""

from dataclasses import dataclass, field
from enum import Enum
from utils.logger import log


class ActionType(Enum):
    """决策动作"""
    ACCEPT = "accept"            # 接受回复
    FOLLOW_UP = "follow_up"     # 追问
    RETRY = "retry"              # 重试（回复可能未完成）
    REPHRASE = "rephrase"       # 换个角度重问
    PAUSE = "pause"              # 暂停（检测到异常）
    SKIP = "skip"                # 跳过当前问题


@dataclass
class Decision:
    """规则引擎的决策结果"""
    action: ActionType
    confidence: float            # 0.0 ~ 1.0
    reason: str
    suggested_text: str = ""     # 建议的追问/重问文本
    metadata: dict = field(default_factory=dict)


class RuleEngine:
    """基于规则的决策引擎"""

    # 拒绝/无法回答的模式
    REFUSAL_PATTERNS = [
        "无法回答", "抱歉", "我不能", "作为AI", "作为人工智能",
        "我无法", "不好意思", "很遗憾", "抱歉，我", "对不起",
        "我没办法", "无法提供", "超出我的能力",
    ]

    # 未完成回复的信号
    INCOMPLETE_SIGNALS = [
        "...", "…", "未完待续", "接下来", "下面继续",
        "还有更多", "稍后补充",
    ]

    # 异常/验证码信号
    ANOMALY_SIGNALS = [
        "验证码", "人机验证", "请验证", "安全验证",
        "操作过于频繁", "请稍后再试", "访问受限",
        "请完成验证", "异常操作",
    ]

    # 高质量回复的正向信号
    QUALITY_SIGNALS = [
        "首先", "其次", "总结", "例如", "具体来说",
        "步骤", "方法", "建议", "原因", "因此",
    ]

    def should_continue(
        self,
        response: str,
        history: list[dict] = None,
        question: str = "",
    ) -> Decision:
        """判断是否应继续对话

        Args:
            response: AI 的回复文本
            history: 对话历史 [{"question": ..., "response": ...}, ...]
            question: 原始提问

        Returns:
            Decision 决策对象
        """
        history = history or []

        # 1. 检测异常（最高优先级）
        anomaly_decision = self._check_anomaly(response)
        if anomaly_decision:
            return anomaly_decision

        # 2. 检测未完成回复
        incomplete_decision = self._check_incomplete(response)
        if incomplete_decision:
            return incomplete_decision

        # 3. 检测拒绝/无法回答
        refusal_decision = self._check_refusal(response, question)
        if refusal_decision:
            return refusal_decision

        # 4. 检测回复过短
        short_decision = self._check_too_short(response, question)
        if short_decision:
            return short_decision

        # 5. 检测重复回复
        repeat_decision = self._check_repetition(response, history)
        if repeat_decision:
            return repeat_decision

        # 6. 评估质量
        quality_score = self._estimate_quality(response, question)

        if quality_score >= 7:
            return Decision(
                action=ActionType.ACCEPT,
                confidence=0.8,
                reason=f"回复质量良好 (score={quality_score})",
                metadata={"quality_score": quality_score},
            )
        elif quality_score >= 5:
            return Decision(
                action=ActionType.ACCEPT,
                confidence=0.5,
                reason=f"回复质量一般 (score={quality_score})，规则引擎不确定",
                metadata={"quality_score": quality_score, "uncertain": True},
            )
        else:
            return Decision(
                action=ActionType.FOLLOW_UP,
                confidence=0.6,
                reason=f"回复质量较低 (score={quality_score})，建议追问",
                suggested_text="能否再详细解释一下？",
                metadata={"quality_score": quality_score},
            )

    def _check_anomaly(self, response: str) -> Decision | None:
        """检测异常信号"""
        for signal in self.ANOMALY_SIGNALS:
            if signal in response:
                return Decision(
                    action=ActionType.PAUSE,
                    confidence=0.95,
                    reason=f"检测到异常信号: '{signal}'",
                )
        return None

    def _check_incomplete(self, response: str) -> Decision | None:
        """检测回复是否未完成"""
        # 回复很短且以未完成信号结尾
        if len(response) < 20:
            for signal in self.INCOMPLETE_SIGNALS:
                if response.endswith(signal) or signal in response[-10:]:
                    return Decision(
                        action=ActionType.RETRY,
                        confidence=0.7,
                        reason=f"回复可能未完成（包含 '{signal}'）",
                    )
        return None

    def _check_refusal(self, response: str, question: str) -> Decision | None:
        """检测拒绝/无法回答"""
        refusal_count = sum(1 for p in self.REFUSAL_PATTERNS if p in response)
        if refusal_count >= 2:
            return Decision(
                action=ActionType.REPHRASE,
                confidence=0.85,
                reason="检测到多个拒绝信号，建议换角度提问",
                suggested_text=f"换一种方式问：关于{question[:20]}，能提供一些相关信息吗？",
            )
        return None

    def _check_too_short(self, response: str, question: str) -> Decision | None:
        """检测回复过短"""
        if len(response) < 10 and question:
            return Decision(
                action=ActionType.FOLLOW_UP,
                confidence=0.6,
                reason="回复过短（< 10 字），可能不完整",
                suggested_text="能再详细说说吗？",
            )
        return None

    def _check_repetition(self, response: str, history: list[dict]) -> Decision | None:
        """检测重复回复"""
        if not history:
            return None

        recent_responses = [h.get("response", "") for h in history[-3:]]
        for prev in recent_responses:
            # 如果和之前的回复高度相似（简单使用长度和关键词重叠判断）
            if prev and self._similarity(response, prev) > 0.8:
                return Decision(
                    action=ActionType.REPHRASE,
                    confidence=0.7,
                    reason="检测到与历史回复高度相似，建议换角度",
                    suggested_text="请从另一个角度来回答这个问题。",
                )
        return None

    def _estimate_quality(self, response: str, question: str) -> int:
        """估算回复质量分数 (0-10)"""
        score = 5  # 基准分

        # 长度评估
        length = len(response)
        if length > 200:
            score += 2
        elif length > 100:
            score += 1
        elif length < 20:
            score -= 2

        # 结构化程度（有列表、段落等）
        quality_count = sum(1 for s in self.QUALITY_SIGNALS if s in response)
        score += min(quality_count, 3)

        # 包含代码块
        if "```" in response or "`" in response:
            score += 1

        return max(0, min(10, score))

    def _similarity(self, text_a: str, text_b: str) -> float:
        """简单的文本相似度（基于字符集合 Jaccard）"""
        if not text_a or not text_b:
            return 0.0
        set_a = set(text_a)
        set_b = set(text_b)
        intersection = set_a & set_b
        union = set_a | set_b
        return len(intersection) / len(union) if union else 0.0

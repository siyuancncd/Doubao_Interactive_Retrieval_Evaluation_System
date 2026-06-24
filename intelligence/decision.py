"""统一决策层 - 融合规则引擎 + LLM 裁判 + 视觉识别"""

from dataclasses import dataclass, field
from typing import Optional

from intelligence.rule_engine import RuleEngine, Decision, ActionType
from intelligence.llm_judge import LLMJudge, Evaluation
from extractor.vision_extractor import VisionExtractor
from config import LLMConfig, TaskConfig
from utils.logger import log


@dataclass
class FinalDecision:
    """最终决策结果"""
    action: ActionType
    confidence: float
    reason: str
    quality_score: int = 5
    suggested_text: str = ""
    rule_decision: Optional[Decision] = None
    llm_evaluation: Optional[Evaluation] = None
    metadata: dict = field(default_factory=dict)


class DecisionMaker:
    """统一决策器 - 融合多信号源"""

    def __init__(
        self,
        llm_config: LLMConfig = None,
        task_config: TaskConfig = None,
    ):
        self.rule_engine = RuleEngine()
        self.llm_judge = LLMJudge(llm_config)
        self.vision_extractor = VisionExtractor(llm_config)
        self.task_config = task_config or TaskConfig()

    async def decide(
        self,
        question: str,
        response: str,
        history: list[dict] = None,
        screenshot_bytes: bytes = None,
        follow_up_count: int = 0,
    ) -> FinalDecision:
        """综合决策

        决策流程：
        1. 规则引擎快速判断（高置信度 → 直接返回）
        2. 规则不确定 → 调用 LLM 裁判
        3. 视觉提取作为补充（DOM 提取失败时）

        Args:
            question: 原始问题
            response: AI 回复
            history: 对话历史
            screenshot_bytes: 页面截图（可选）
            follow_up_count: 已追问次数

        Returns:
            FinalDecision
        """
        history = history or []

        # === Step 1: 规则引擎 ===
        rule_decision = self.rule_engine.should_continue(response, history, question)
        log.debug(f"规则引擎: {rule_decision.action.value} (conf={rule_decision.confidence:.2f})")

        # 高置信度的规则决策直接返回
        if rule_decision.confidence >= 0.85:
            # 但如果是 PAUSE（异常），始终立即返回
            return FinalDecision(
                action=rule_decision.action,
                confidence=rule_decision.confidence,
                reason=f"[规则] {rule_decision.reason}",
                quality_score=rule_decision.metadata.get("quality_score", 5),
                suggested_text=rule_decision.suggested_text,
                rule_decision=rule_decision,
            )

        # 追问次数已达上限
        if follow_up_count >= self.task_config.max_follow_ups:
            log.info(f"追问次数已达上限 ({self.task_config.max_follow_ups})，接受当前回复")
            return FinalDecision(
                action=ActionType.ACCEPT,
                confidence=0.9,
                reason=f"追问次数已达上限，强制接受",
                quality_score=rule_decision.metadata.get("quality_score", 5),
                rule_decision=rule_decision,
            )

        # === Step 2: LLM 裁判（规则不确定时） ===
        llm_eval = await self.llm_judge.evaluate(question, response, history)

        # 综合规则引擎和 LLM 裁判的结果
        final_action = self._merge_decisions(rule_decision, llm_eval, follow_up_count)

        return FinalDecision(
            action=final_action.action,
            confidence=final_action.confidence,
            reason=final_action.reason,
            quality_score=llm_eval.quality_score,
            suggested_text=llm_eval.suggested_followup or rule_decision.suggested_text,
            rule_decision=rule_decision,
            llm_evaluation=llm_eval,
        )

    def _merge_decisions(
        self,
        rule: Decision,
        llm: Evaluation,
        follow_up_count: int,
    ) -> FinalDecision:
        """融合规则引擎和 LLM 裁判的结果"""

        # PAUSE 类决策（异常检测）不受 LLM 影响
        if rule.action == ActionType.PAUSE:
            return FinalDecision(
                action=ActionType.PAUSE,
                confidence=0.95,
                reason=f"[规则-异常] {rule.reason}",
            )

        # 质量分数取两者的加权平均（LLM 权重更高）
        rule_score = rule.metadata.get("quality_score", 5)
        llm_score = llm.quality_score
        combined_score = int(rule_score * 0.3 + llm_score * 0.7)

        # LLM 认为不完整 → 追问
        if not llm.is_complete:
            return FinalDecision(
                action=ActionType.FOLLOW_UP,
                confidence=0.75,
                reason=f"[LLM] 回复不完整: {llm.reasoning[:80]}",
                quality_score=combined_score,
                suggested_text=llm.suggested_followup or "能再详细说说吗？",
            )

        # 高质量回复 → 接受
        if combined_score >= self.task_config.quality_threshold:
            return FinalDecision(
                action=ActionType.ACCEPT,
                confidence=0.85,
                reason=f"回复质量达标 (score={combined_score})",
                quality_score=combined_score,
            )

        # 规则建议换角度 + LLM 评分低 → 换角度重问
        if rule.action == ActionType.REPHRASE and llm_score < 5:
            return FinalDecision(
                action=ActionType.REPHRASE,
                confidence=0.7,
                reason=f"规则和 LLM 均认为需要换角度 (rule={rule_score}, llm={llm_score})",
                quality_score=combined_score,
                suggested_text=rule.suggested_text,
            )

        # 默认：接受但标记质量
        return FinalDecision(
            action=ActionType.ACCEPT,
            confidence=0.6,
            reason=f"综合评分 {combined_score}，接受当前回复",
            quality_score=combined_score,
        )

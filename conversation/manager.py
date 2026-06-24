"""多轮对话上下文管理、历史记录"""

import json
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from utils.logger import log


@dataclass
class Turn:
    """单轮对话"""
    question: str
    response: str
    quality_score: int = 0
    followups: list = field(default_factory=list)
    timestamp: str = field(default_factory=lambda: datetime.now().isoformat())
    metadata: dict = field(default_factory=dict)


class ConversationManager:
    """多轮对话管理器"""

    def __init__(self):
        self.turns: list[Turn] = []
        self.started_at: str = datetime.now().isoformat()
        self.metadata: dict = {}

    def add_turn(
        self,
        question: str,
        response: str,
        quality_score: int = 0,
        followups: list = None,
        metadata: dict = None,
    ) -> Turn:
        """添加一轮对话

        Args:
            question: 提问文本
            response: AI 回复文本
            quality_score: 质量评分
            followups: 追问列表
            metadata: 额外元数据

        Returns:
            创建的 Turn 对象
        """
        turn = Turn(
            question=question,
            response=response,
            quality_score=quality_score,
            followups=followups or [],
            metadata=metadata or {},
        )
        self.turns.append(turn)
        log.debug(f"对话记录 +1 (共 {len(self.turns)} 轮)")
        return turn

    def get_context(self, max_turns: int = 5) -> list[dict]:
        """获取最近 N 轮对话上下文

        Args:
            max_turns: 最大返回轮数

        Returns:
            [{"question": ..., "response": ...}, ...]
        """
        recent = self.turns[-max_turns:]
        return [
            {"question": t.question, "response": t.response}
            for t in recent
        ]

    def get_full_context(self) -> str:
        """获取完整对话的文本摘要"""
        lines = []
        for i, turn in enumerate(self.turns, 1):
            lines.append(f"[第 {i} 轮]")
            lines.append(f"  问: {turn.question[:100]}")
            lines.append(f"  答: {turn.response[:200]}{'...' if len(turn.response) > 200 else ''}")
            if turn.quality_score:
                lines.append(f"  质量: {turn.quality_score}/10")
            lines.append("")
        return "\n".join(lines)

    def get_summary(self) -> dict:
        """获取对话统计摘要"""
        if not self.turns:
            return {"total_turns": 0}

        scores = [t.quality_score for t in self.turns if t.quality_score > 0]
        return {
            "total_turns": len(self.turns),
            "avg_quality": round(sum(scores) / len(scores), 1) if scores else 0,
            "total_questions": len(self.turns),
            "total_followups": sum(len(t.followups) for t in self.turns),
            "started_at": self.started_at,
        }

    def save_history(self, path: str) -> None:
        """保存对话历史到文件"""
        data = {
            "started_at": self.started_at,
            "metadata": self.metadata,
            "turns": [
                {
                    "question": t.question,
                    "response": t.response,
                    "quality_score": t.quality_score,
                    "followups": t.followups,
                    "timestamp": t.timestamp,
                    "metadata": t.metadata,
                }
                for t in self.turns
            ],
        }

        path_obj = Path(path)
        path_obj.parent.mkdir(parents=True, exist_ok=True)
        with open(path_obj, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)

        log.info(f"对话历史已保存: {path} ({len(self.turns)} 轮)")

    def load_history(self, path: str) -> None:
        """从文件加载对话历史"""
        path_obj = Path(path)
        if not path_obj.exists():
            log.warning(f"历史文件不存在: {path}")
            return

        with open(path_obj, "r", encoding="utf-8") as f:
            data = json.load(f)

        self.started_at = data.get("started_at", datetime.now().isoformat())
        self.metadata = data.get("metadata", {})
        self.turns = [
            Turn(
                question=t["question"],
                response=t["response"],
                quality_score=t.get("quality_score", 0),
                followups=t.get("followups", []),
                timestamp=t.get("timestamp", ""),
                metadata=t.get("metadata", {}),
            )
            for t in data.get("turns", [])
        ]

        log.info(f"对话历史已加载: {path} ({len(self.turns)} 轮)")

    def clear(self) -> None:
        """清空对话历史"""
        self.turns.clear()
        self.started_at = datetime.now().isoformat()
        log.info("对话历史已清空")

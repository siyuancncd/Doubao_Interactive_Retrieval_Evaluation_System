"""任务队列调度器"""

import asyncio
import random
from datetime import datetime

from browser.doubao_page import DoubaoPage
from browser.engine import BrowserEngine
from simulator.typing import HumanTypist
from intelligence.decision import DecisionMaker
from intelligence.rule_engine import ActionType
from conversation.manager import ConversationManager
from task_queue.io_handler import TaskDefinition, TaskResult, TurnResult
from utils.logger import log


class QueueManager:
    """任务队列调度器 - 串联所有模块执行任务"""

    def __init__(
        self,
        browser_engine: BrowserEngine,
        doubao_page: DoubaoPage,
        decision_maker: DecisionMaker,
        typist: HumanTypist = None,
    ):
        self.engine = browser_engine
        self.doubao = doubao_page
        self.decision_maker = decision_maker
        self.typist = typist
        self.conversation = ConversationManager()
        self._running = False
        self._results: list[TaskResult] = []

    async def run_task(self, task: TaskDefinition) -> TaskResult:
        """执行单个任务

        Args:
            task: 任务定义

        Returns:
            TaskResult 执行结果
        """
        result = TaskResult(
            id=task.id,
            status="running",
            started_at=datetime.now().isoformat(),
        )

        log.info(f"{'='*50}")
        log.info(f"开始任务: {task.id} ({len(task.questions)} 个问题)")
        log.info(f"{'='*50}")

        try:
            self._running = True
            self.conversation.clear()

            for q_idx, question in enumerate(task.questions, 1):
                if not self._running:
                    log.warning("任务被中断")
                    result.status = "paused"
                    break

                log.info(f"\n--- 问题 {q_idx}/{len(task.questions)} ---")
                log.info(f"Q: {question.text}")

                turn_result = await self._process_question(
                    question.text,
                    question.follow_up,
                    task.settings.max_follow_ups,
                )
                result.turns.append(turn_result)

                # 问题间随机休息
                if q_idx < len(task.questions):
                    pause = random.uniform(*task.settings.pause_between_questions)
                    log.info(f"休息 {pause:.1f}s 后继续...")
                    await asyncio.sleep(pause)

                # 是否需要新建对话
                if task.settings.new_chat_per_question and q_idx < len(task.questions):
                    await self.doubao.start_new_chat()

            if result.status == "running":
                result.status = "completed"

        except Exception as e:
            log.error(f"任务执行异常: {e}")
            result.status = "failed"
            result.error = str(e)

        result.completed_at = datetime.now().isoformat()
        result.summary = self.conversation.get_summary()
        self._results.append(result)

        log.info(f"\n任务 {task.id} 完成: {result.status}")
        summary = result.summary
        if summary.get("total_turns"):
            log.info(f"  总轮次: {summary['total_turns']}")
            log.info(f"  平均质量: {summary.get('avg_quality', 'N/A')}")

        return result

    async def _process_question(
        self,
        question: str,
        follow_up_mode: str,
        max_follow_ups: int,
    ) -> TurnResult:
        """处理单个问题（含追问循环）"""
        turn_start = datetime.now()
        followups = []
        follow_up_count = 0
        current_question = question
        final_response = ""
        final_quality = 0
        final_action = ""

        while True:
            # 发送消息
            await self.doubao.send_message(current_question, typist=self.typist)

            # 等待回复
            response = await self.doubao.wait_for_response()

            if not response:
                log.warning("未获取到回复，重试...")
                await asyncio.sleep(2)
                response = await self.doubao.wait_for_response()

            # 获取截图（供视觉分析）
            screenshot = None
            try:
                screenshot = await self.engine.screenshot()
            except Exception:
                pass

            # 智能决策
            decision = await self.decision_maker.decide(
                question=current_question,
                response=response,
                history=self.conversation.get_context(),
                screenshot_bytes=screenshot,
                follow_up_count=follow_up_count,
            )

            log.info(f"决策: {decision.action.value} | 置信度={decision.confidence:.2f} | {decision.reason}")

            # 记录追问
            if follow_up_count > 0:
                followups.append({
                    "question": current_question,
                    "response": response,
                    "action": decision.action.value,
                    "quality": decision.quality_score,
                })

            final_response = response
            final_quality = decision.quality_score
            final_action = decision.action.value

            # 根据决策执行
            if decision.action == ActionType.ACCEPT:
                break

            elif decision.action == ActionType.PAUSE:
                log.warning(f"⚠️ 异常检测: {decision.reason}")
                log.info("暂停 30 秒后继续...")
                await asyncio.sleep(30)
                break

            elif decision.action in (ActionType.FOLLOW_UP, ActionType.RETRY):
                if follow_up_mode == "none" or follow_up_count >= max_follow_ups:
                    log.info("不再追问，接受当前回复")
                    break

                follow_up_count += 1
                if decision.suggested_text and follow_up_mode == "auto":
                    current_question = decision.suggested_text
                else:
                    current_question = "能再详细解释一下吗？"

                log.info(f"追问 ({follow_up_count}/{max_follow_ups}): {current_question}")
                await asyncio.sleep(random.uniform(1.0, 3.0))

            elif decision.action == ActionType.REPHRASE:
                if follow_up_count >= max_follow_ups:
                    log.info("不再追问，接受当前回复")
                    break

                follow_up_count += 1
                current_question = decision.suggested_text or "请换个角度解释一下"
                log.info(f"换角度 ({follow_up_count}/{max_follow_ups}): {current_question}")
                await asyncio.sleep(random.uniform(1.0, 3.0))

            else:
                break

        # 记录对话
        self.conversation.add_turn(
            question=question,
            response=final_response,
            quality_score=final_quality,
            followups=followups,
        )

        duration = (datetime.now() - turn_start).total_seconds()

        return TurnResult(
            question=question,
            response=final_response,
            quality=final_quality,
            followups=followups,
            action_taken=final_action,
            duration_seconds=duration,
        )

    async def run_tasks(self, tasks: list[TaskDefinition]) -> list[TaskResult]:
        """批量执行任务

        Args:
            tasks: 任务列表

        Returns:
            结果列表
        """
        results = []
        for i, task in enumerate(tasks, 1):
            log.info(f"\n{'#'*60}")
            log.info(f"任务 {i}/{len(tasks)}: {task.id}")
            log.info(f"{'#'*60}")

            result = await self.run_task(task)
            results.append(result)

            # 任务间随机休息
            if i < len(tasks):
                pause = random.uniform(10.0, 30.0)
                log.info(f"任务间休息 {pause:.1f}s...")
                await asyncio.sleep(pause)

        return results

    def stop(self) -> None:
        """停止当前任务"""
        self._running = False
        log.info("收到停止信号，将在当前轮次结束后停止")

    @property
    def results(self) -> list[TaskResult]:
        return self._results

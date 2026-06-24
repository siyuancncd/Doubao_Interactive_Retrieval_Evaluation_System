"""任务文件 I/O - 读取任务、保存结果"""

import json
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Optional

from utils.logger import log


@dataclass
class Question:
    """单个问题"""
    text: str
    follow_up: str = "auto"      # auto / manual / none
    context: str = ""            # 可选的前置上下文说明


@dataclass
class TaskSettings:
    """任务级配置（可覆盖全局默认值）"""
    max_follow_ups: int = 3
    quality_threshold: int = 7
    pause_between_questions: tuple[float, float] = (5.0, 15.0)
    new_chat_per_question: bool = False


@dataclass
class TaskDefinition:
    """任务定义"""
    id: str
    questions: list[Question]
    settings: TaskSettings = field(default_factory=TaskSettings)
    description: str = ""
    metadata: dict = field(default_factory=dict)


@dataclass
class TurnResult:
    """单轮结果"""
    question: str
    response: str
    quality: int = 0
    followups: list[dict] = field(default_factory=list)
    action_taken: str = ""
    duration_seconds: float = 0.0


@dataclass
class TaskResult:
    """任务执行结果"""
    id: str
    status: str = "pending"      # pending / running / completed / failed / paused
    turns: list[TurnResult] = field(default_factory=list)
    started_at: str = ""
    completed_at: str = ""
    error: str = ""
    summary: dict = field(default_factory=dict)


class IOHandler:
    """任务文件 I/O 处理器"""

    @staticmethod
    def load_task(path: str) -> TaskDefinition:
        """从 JSON 文件加载任务定义

        Args:
            path: 任务文件路径

        Returns:
            TaskDefinition 对象
        """
        path_obj = Path(path)
        if not path_obj.exists():
            raise FileNotFoundError(f"任务文件不存在: {path}")

        with open(path_obj, "r", encoding="utf-8") as f:
            data = json.load(f)

        questions = [
            Question(
                text=q["text"],
                follow_up=q.get("follow_up", "auto"),
                context=q.get("context", ""),
            )
            for q in data.get("questions", [])
        ]

        settings_data = data.get("settings", {})
        settings = TaskSettings(
            max_follow_ups=settings_data.get("max_follow_ups", 3),
            quality_threshold=settings_data.get("quality_threshold", 7),
            pause_between_questions=tuple(settings_data.get("pause_between_questions", [5, 15])),
            new_chat_per_question=settings_data.get("new_chat_per_question", False),
        )

        task = TaskDefinition(
            id=data.get("id", path_obj.stem),
            questions=questions,
            settings=settings,
            description=data.get("description", ""),
            metadata=data.get("metadata", {}),
        )

        log.info(f"加载任务: {task.id} ({len(questions)} 个问题)")
        return task

    @staticmethod
    def load_task_directory(dir_path: str) -> list[TaskDefinition]:
        """加载目录下所有任务文件"""
        dir_obj = Path(dir_path)
        if not dir_obj.exists():
            log.warning(f"任务目录不存在: {dir_path}")
            return []

        tasks = []
        for file_path in sorted(dir_obj.glob("*.json")):
            try:
                task = IOHandler.load_task(str(file_path))
                tasks.append(task)
            except Exception as e:
                log.error(f"加载任务失败 {file_path}: {e}")

        log.info(f"共加载 {len(tasks)} 个任务")
        return tasks

    @staticmethod
    def save_result(result: TaskResult, output_dir: str) -> str:
        """保存任务结果到 JSON 文件

        Args:
            result: 任务执行结果
            output_dir: 输出目录

        Returns:
            保存的文件路径
        """
        output_path = Path(output_dir)
        output_path.mkdir(parents=True, exist_ok=True)

        filename = f"{result.id}_result.json"
        filepath = output_path / filename

        data = {
            "id": result.id,
            "status": result.status,
            "started_at": result.started_at,
            "completed_at": result.completed_at,
            "error": result.error,
            "summary": result.summary,
            "turns": [
                {
                    "question": t.question,
                    "response": t.response,
                    "quality": t.quality,
                    "followups": t.followups,
                    "action_taken": t.action_taken,
                    "duration_seconds": t.duration_seconds,
                }
                for t in result.turns
            ],
        }

        with open(filepath, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)

        log.info(f"结果已保存: {filepath}")
        return str(filepath)

    @staticmethod
    def create_sample_task(output_path: str = None) -> str:
        """创建示例任务文件"""
        sample = {
            "id": "sample_task",
            "description": "示例任务 - Python 基础知识问答",
            "questions": [
                {
                    "text": "什么是 Python？它有什么特点？",
                    "follow_up": "auto",
                },
                {
                    "text": "Python 的列表和元组有什么区别？",
                    "follow_up": "auto",
                },
                {
                    "text": "请写一个 Python 装饰器的示例代码",
                    "follow_up": "none",
                },
            ],
            "settings": {
                "max_follow_ups": 2,
                "quality_threshold": 7,
                "pause_between_questions": [5, 10],
            },
        }

        if output_path is None:
            output_path = "tasks/input/sample_task.json"

        path_obj = Path(output_path)
        path_obj.parent.mkdir(parents=True, exist_ok=True)

        with open(path_obj, "w", encoding="utf-8") as f:
            json.dump(sample, f, ensure_ascii=False, indent=2)

        log.info(f"示例任务已创建: {output_path}")
        return output_path

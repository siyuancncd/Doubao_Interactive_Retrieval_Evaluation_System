# 🤖 智能按键精灵 - 豆包对话助手

自动化工具，模拟真人与网页版[豆包](https://www.doubao.com)进行对话。

## 功能特性

- **自动发送消息** — 自动输入问题、等待回复、提取回答内容
- **人类输入模拟** — 随机击键延迟、偶尔打错字纠正、分段输入、贝塞尔曲线鼠标移动
- **智能决策** — 规则引擎 + Claude AI 裁判 + 视觉识别三层融合
- **多轮对话** — 自动追问、上下文管理、对话历史保存
- **批量任务** — JSON 定义任务队列，自动批量执行并保存结果
- **防检测** — 人类节奏模拟，降低被反爬检测的风险

## 快速开始

```bash
# 1. 安装依赖
cd ~/doubao-bot
pip install -r requirements.txt
python -m playwright install chromium


# 2. 创建示例任务
python main.py sample

# 3. 查看系统状态
python main.py status

# 4. 激活环境，运行任务（会自动打开浏览器）

source .venv/bin/activate          # 激活虚拟环境

python main.py run

# 5. 查看结果
python main.py report tasks/output/sample_task_result.json
```

## 命令说明

| 命令 | 说明 |
|------|------|
| `python main.py run` | 运行 tasks/input/ 下所有任务 |
| `python main.py run task.json` | 运行指定任务文件 |
| `python main.py run --dir path/` | 运行指定目录下所有任务 |
| `python main.py run --no-typist` | 快速模式（禁用打字模拟） |
| `python main.py --headless run` | 无头模式（不显示浏览器） |
| `python main.py sample` | 创建示例任务文件 |
| `python main.py show task.json` | 查看任务文件内容 |
| `python main.py report result.json` | 查看任务结果报告 |
| `python main.py status` | 查看系统配置状态 |

## 任务文件格式

```json
{
  "id": "my_task",
  "description": "任务描述",
  "questions": [
    {"text": "什么是机器学习？", "follow_up": "auto"},
    {"text": "能给个代码示例吗？", "follow_up": "auto"},
    {"text": "和深度学习有什么区别？", "follow_up": "none"}
  ],
  "settings": {
    "max_follow_ups": 3,
    "quality_threshold": 7,
    "pause_between_questions": [5, 15]
  }
}
```

**follow_up 模式：**
- `auto` — AI 自动判断是否追问，自动生成追问内容
- `manual` — 检测到需要追问时使用固定文本
- `none` — 不追问，只问一次

## LLM 裁判

设置环境变量启用 Claude AI 评估回复质量：

```bash
export ANTHROPIC_API_KEY="your-api-key"
```

未设置时将使用规则引擎进行基础评估。

## 项目结构

```
doubao-bot/
├── main.py               # CLI 入口
├── config.py             # 配置管理
├── browser/              # 浏览器控制
│   ├── engine.py         #   Playwright 生命周期
│   └── doubao_page.py    #   豆包页面交互
├── simulator/            # 人类模拟
│   ├── typing.py         #   打字模拟
│   └── mouse.py          #   鼠标模拟
├── extractor/            # 内容提取
│   ├── dom_extractor.py  #   DOM 选择器提取
│   └── vision_extractor.py # 视觉模型提取
├── intelligence/         # 智能决策
│   ├── rule_engine.py    #   规则引擎
│   ├── llm_judge.py      #   LLM 裁判
│   └── decision.py       #   统一决策层
├── conversation/         # 对话管理
│   └── manager.py
├── task_queue/           # 任务队列
│   ├── io_handler.py     #   文件 I/O
│   └── queue_manager.py  #   调度器
├── utils/                # 工具
│   ├── logger.py         #   日志
│   └── retry.py          #   重试
└── tasks/                # 任务文件
    ├── input/            #   输入任务
    └── output/           #   输出结果
```

## 注意事项

- 首次运行需要在浏览器中手动登录豆包（登录状态会自动保存）
- 建议使用 headed 模式（默认），以便在需要时手动干预
- LLM 裁判功能需要配置 `ANTHROPIC_API_KEY`，未配置时使用规则引擎
- 页面元素选择器可能需要根据豆包的实际页面更新

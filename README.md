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

## 商品检索评估

使用 `run_eval.py` 对豆包的商品检索能力进行自动化评估：

```bash
source .venv/bin/activate

# 评估商品 1~10
python3 run_eval.py --from 1 --to 10

# 评估全部 100 条商品
python3 run_eval.py --from 1 --to 100
```

评估结果输出到 `eval_results/` 目录：
- `eval_results.jsonl` — 逐条商品的详细评估数据
- `eval_report.md` — 汇总报告（命中率、WARR、SCR、RCR 等指标）

## LLM 裁判

设置环境变量启用 Claude AI 评估回复质量：

```bash
export ANTHROPIC_API_KEY="your-api-key"
```

未设置时将使用规则引擎进行基础评估。

### 需求合规率 RCR 模式

RCR（Round Compliance Rate）用于检查豆包每轮回复是否回应了用户提出的约束（价格、品牌、需求词等）。支持两种模式：

| 模式 | 环境变量 | 说明 |
|------|----------|------|
| **规则版**（默认） | `RCR_MODE=rule` 或不设置 | 关键词匹配，零成本、毫秒级，但覆盖品类有限 |
| **LLM 版** | `RCR_MODE=llm` | Claude 语义评估，全品类覆盖，每轮约 $0.003 |

```bash
# 规则版（默认）
python3 run_eval.py --from 1 --to 10

# LLM 版
RCR_MODE=llm ANTHROPIC_API_KEY=sk-xxx python3 run_eval.py --from 1 --to 10

# LLM 版 + 指定模型
RCR_MODE=llm RCR_LLM_MODEL=claude-sonnet-4-6 ANTHROPIC_API_KEY=sk-xxx python3 run_eval.py --from 1 --to 10
```

> LLM 版在 API key 未配置或调用失败时会自动回退到规则版。

### 使用 idealab 平台

若使用 idealab 平台（OpenAI 兼容接口）：

```bash
RCR_MODE=llm \
RCR_API_TYPE=idealab \
RCR_API_KEY=your-idealab-key \
python3 run_eval.py --from 1 --to 10
```

### 离线重算 RCR

已有 `eval_results.jsonl` 后，可不开浏览器重新计算 RCR：

```bash
# 仅汇总报告（不重算 RCR）
python3 run_eval.py --report-only

# 用 LLM 重算每轮 RCR 并生成报告
RCR_MODE=llm \
RCR_API_TYPE=idealab \
RCR_API_KEY=your-idealab-key \
python3 run_eval.py --recalc-rcr

# 调整 API 调用间隔（默认 2s，防限流）
RCR_API_DELAY=5 RCR_MODE=llm \
RCR_API_TYPE=idealab \
RCR_API_KEY=your-idealab-key \
python3 run_eval.py --recalc-rcr
```

### 生成 HTML 可视化报告

```bash
python3 eval_results/generate_html.py
open eval_results/eval_report.html
```

<p align="center">
<img src="[[https://github.com/siyuancncd/FUML/blob/main/FUML_results2.png](https://github.com/siyuancncd/Doubao_Interactive_Retrieval_Evaluation_System/blob/main/%E8%AF%84%E4%BC%B0%E6%8A%A5%E5%91%8A%E9%A1%B5%E9%9D%A2%E5%B1%95%E7%A4%BA.png)](https://github.com/siyuancncd/Doubao_Interactive_Retrieval_Evaluation_System/blob/main/%E8%AF%84%E4%BC%B0%E6%8A%A5%E5%91%8A%E9%A1%B5%E9%9D%A2%E5%B1%95%E7%A4%BA.png)">
</p>


支持类目筛选、命中状态过滤、商品名搜索、按列排序，点击行展开查看每轮对话详情。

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

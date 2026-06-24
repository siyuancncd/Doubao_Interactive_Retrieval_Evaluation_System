========================================
  豆包商品检索性能评估系统 - 使用说明
========================================

一、项目简介
============
本项目是一个自动化评估系统，通过 Playwright 驱动浏览器与豆包（doubao.com）进行多轮对话，
测试豆包在商品检索场景下的推荐准确性。系统会模拟真人打字节奏向豆包提问，
自动判断豆包是否成功推荐了目标商品，并生成评估报告。


二、核心文件说明
================

1. 100_products.md
   - 作用：评估用的商品数据集，包含 100 款淘宝电子商品的结构化信息
   - 内容：每个商品含 品牌、型号、类目、价格区间、核心卖点、hints（提问线索）等字段
   - 使用：run_eval.py 会读取此文件作为评估目标

2. config.py
   - 作用：全局配置管理，定义所有可调参数
   - 包含：
     · BrowserConfig  — 浏览器配置（是否无头、视窗大小、UA）
     · DoubaoConfig   — 豆包页面选择器、超时时间
     · TypingConfig   — 人类打字模拟参数（延迟、错字率）
     · LLMConfig      — Claude API 配置（用于智能判定，需设环境变量 ANTHROPIC_API_KEY）
     · TaskConfig     — 任务默认参数（最大追问轮次等）
   - 通常无需修改，使用默认值即可

3. main.py
   - 作用：通用豆包对话自动化工具（非评估场景）
   - 功能：加载 tasks/input/ 中的任务文件，逐个向豆包提问并保存对话结果
   - 使用：
     python main.py run                          # 执行默认任务
     python main.py run tasks/input/xxx.json     # 执行指定任务
     python main.py sample                       # 创建示例任务文件
     python main.py status                       # 查看系统状态

4. run_eval.py
   - 作用：商品检索性能评估的主入口（核心脚本）
   - 功能：逐个商品向豆包提问（最多 5 轮追问），判定是否命中目标商品，生成评估报告
   - 使用：
     python run_eval.py                          # 跑全部 100 个商品
     python run_eval.py --from 1 --to 10         # 只跑第 1~10 个商品
     python run_eval.py --resume                 # 断点续跑（跳过已完成的）
     python run_eval.py --no-typist              # 快速模式（不模拟打字）
     python run_eval.py --headless               # 无头浏览器模式
     python run_eval.py --report-only            # 不跑评估，只基于已有数据生成报告
     python run_eval.py --pause-every 15         # 每 15 个商品长休息防风控


三、新电脑部署步骤
==================

前置要求：
  - Python 3.10+（推荐 3.12+）
  - macOS / Linux / Windows 均可

步骤 1：安装 Python 依赖
------------------------
  cd doubao-bot
  python3 -m venv .venv
  source .venv/bin/activate          # Windows: .venv\Scripts\activate
  pip install -r requirements.txt

步骤 2：安装 Playwright 浏览器
------------------------------
  playwright install chromium

  注意：这一步会下载 Chromium 浏览器（约 150MB），首次运行必须执行。

步骤 3：（可选）配置 Claude API Key
------------------------------------
  如果需要 LLM 智能判定功能（main.py 的对话质量评估），需设置环境变量：
  export ANTHROPIC_API_KEY="sk-ant-xxxxx"

  注意：run_eval.py 的商品匹配评估不依赖此 API，可以不配。

步骤 4：运行评估
-----------------
  # 激活虚拟环境
  source .venv/bin/activate

  # 跑评估（会打开浏览器窗口）
  python run_eval.py --from 1 --to 5

  首次运行时：
  1. 程序会打开 Chromium 浏览器并导航到 doubao.com
  2. 终端提示"请确认已登录豆包"
  3. 你需要在浏览器中手动登录豆包（扫码或账号密码）
  4. 登录成功后回到终端按 Enter
  5. 登录状态会保存到 state/browser_state.json，下次无需重新登录

步骤 5：查看结果
-----------------
  # 生成/刷新报告
  python run_eval.py --report-only

  结果文件：
  - eval_results/eval_results.jsonl   — 逐条评估明细（JSON Lines 格式）
  - eval_results/eval_report.md       — Markdown 格式评估报告
  - eval_results/eval_report.json     — JSON 格式完整指标

  eval_results.jsonl 每一行是一个商品的完整评估记录，字段说明：
    · product_idx         — 商品序号（1~100）
    · full_name           — 商品全称（如 "MacBook Pro 14 英寸 M4 Pro"）
    · category            — 类目（如 "笔记本电脑"）
    · brand               — 品牌（如 "Apple"）
    · initial_query       — 第一轮发给豆包的提问
    · matched             — 是否命中目标商品（true/false）
    · hit_round           — 命中所在轮次（1~5），未命中为 null
    · match_level         — 匹配级别（"strict" / "brand_model" / "fuzzy" / "none"）
    · rounds              — 每轮对话详情列表，每轮包含：
        - round_num       — 轮次编号
        - user_text       — 用户发送的消息
        - reply_text      — 豆包的完整回复文本
        - spec_compliance — 该轮的 Spec 合规率得分
    · total_seconds       — 该商品评估总耗时（秒）
    · avg_spec_compliance — 各轮 SCR 得分的平均值
    · error               — 若出错则记录错误信息，正常为 null


四、项目目录结构
================
  doubao-bot/
  ├── 100_products.md         # 商品数据集
  ├── config.py               # 全局配置
  ├── main.py                 # 通用对话自动化入口
  ├── run_eval.py             # 评估主入口
  ├── requirements.txt        # Python 依赖
  ├── browser/                # 浏览器控制层（Playwright 封装）
  ├── evaluator/              # 评估逻辑（商品匹配、报告生成）
  ├── simulator/              # 人类行为模拟（打字、鼠标）
  ├── intelligence/           # AI 决策层（LLM 裁判）
  ├── conversation/           # 对话管理
  ├── task_queue/             # 任务队列
  ├── utils/                  # 工具（日志、重试）
  ├── state/                  # 浏览器登录态持久化
  ├── tasks/                  # 通用任务输入/输出
  └── eval_results/           # 评估结果输出


五、常见问题
============

Q: 运行后浏览器一闪而过？
A: 确保没有加 --headless 参数，且不要在 SSH 无图形界面的环境运行。

Q: 提示"未检测到输入框"？
A: 豆包页面可能改版，检查 config.py 中的 input_selector 是否仍然有效。

Q: 跑到一半中断了怎么办？
A: 使用 python run_eval.py --resume 断点续跑，已完成的商品会自动跳过。

Q: eval_results.jsonl 已有结果，想重新跑？
A: 删除 eval_results/eval_results.jsonl 后重新运行，或指定新的输出目录：
   python run_eval.py --out-dir eval_results_new

Q: 被豆包风控了？
A: 加大商品间停顿：python run_eval.py --pause-every 5（每 5 个商品休息 30~60 秒）

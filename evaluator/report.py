"""评估记录数据结构 + 指标计算 + 报告生成"""

from __future__ import annotations

import json
import os
from collections import defaultdict
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

from utils.logger import log


@dataclass
class RoundSnapshot:
    """单轮对话快照"""

    round_num: int
    user_text: str
    reply_text: str
    matched: bool
    duration_seconds: float = 0.0
    spec_score: float = 0.0          # 该轮 spec 合规率 (0~1)
    spec_detail: dict = field(default_factory=dict)  # {matched:[], missed:[]}
    round_compliance: float = 0.0    # 当轮需求回应合规率 (0~1)
    round_compliance_detail: str = ""  # 合规详情


@dataclass
class EvalRecord:
    """单条商品的评估记录"""

    product_idx: int
    full_name: str
    category: str
    brand: str
    initial_query: str
    matched: bool
    hit_round: Optional[int] = None          # 命中轮次（1~5），未命中为 None
    match_level: str = "miss"                # strict / loose / miss
    rounds: List[RoundSnapshot] = field(default_factory=list)
    total_seconds: float = 0.0
    error: str = ""                          # 非空表示执行异常
    avg_spec_compliance: float = 0.0         # SCR：平均 spec 合规率 (0~1)
    avg_round_compliance: float = 0.0        # RCR：平均轮次需求合规率 (0~1)

    def to_json(self) -> str:
        return json.dumps(asdict(self), ensure_ascii=False)

    @classmethod
    def from_json(cls, raw: str) -> "EvalRecord":
        d = json.loads(raw)
        d["rounds"] = [RoundSnapshot(**r) for r in d.get("rounds", [])]
        return cls(**d)


# ---------- 匹配判定 ----------

import re as _re


def _normalize(text: str) -> str:
    """轻度归一化（只去空白 + 小写），供 spec 合规率使用"""
    return _re.sub(r"\s+", "", text).lower()


def _normalize_deep(text: str) -> str:
    """深度归一化：去掉所有非字母数字字符（保留中英文 + 数字），供商品名匹配"""
    return _re.sub(r"[^\w\u4e00-\u9fff]", "", text).lower()


def _normalize_reply(text: str) -> str:
    """回复归一化：标点替换为空格（保留词边界），供 token 匹配使用"""
    return _re.sub(r"[^\w\u4e00-\u9fff]", " ", text).lower()


def _tokenize_name(name: str) -> list[str]:
    """
    将商品名拆成有意义的 token，供宽松匹配使用。

    关键点：用空格替换标点（而不是删除），这样 'ThinkPad X1' 不会被合并成 'thinkpadx1'。

    例:
      'MacBook Pro 14 英寸 M4 Pro' → ['macbook','pro','14','英寸','m4']
      'iPhone 16 Pro Max'           → ['iphone','16','pro','max']
      'NVIDIA RTX 5090'             → ['nvidia','rtx','5090']
    """
    # 1) 小写
    text = name.lower()
    # 2) 把标点/符号替换为空格（保留边界，不删除）
    text = _re.sub(r"[^\w\u4e00-\u9fff]", " ", text)
    # 3) 按英文/中文/数字边界拆分（加字母+数字组合模式捕获 x1/g7/v3 等型号名）
    tokens = _re.findall(r"[a-z]+[0-9]+|[a-z]+|[0-9]+|[\u4e00-\u9fff]+", text)
    # 4) 去重、过滤极短 token
    stop = {"the", "a", "an", "and", "of", "for", "with", "new"}
    seen: set[str] = set()
    result: list[str] = []
    for t in tokens:
        if len(t) < 2 or t in stop or t in seen:
            continue
        seen.add(t)
        result.append(t)
    return result


def _token_in_text(token: str, norm_reply: str) -> bool:
    """检查 token 是否出现在 norm_reply 中（英文用边界，中文直接 in）"""
    if _re.search(r"[a-z]", token):
        # 英文/数字 token：检查前后是否为非字母数字（边界）
        pattern = _re.escape(token)
        return bool(_re.search(r"(?<![a-z0-9])" + pattern + r"(?![a-z0-9])", norm_reply))
    else:
        # 中文 token：直接子串
        return token in norm_reply


def check_match(reply_text: str, full_name: str, brand: str = "") -> tuple[bool, str]:
    """
    判定回复文本中是否出现目标商品（宽松化匹配）

    三级判定（优先级由高到低）：
    - (True,  "strict") : 深度归一化后，商品全称连续出现在回复中
    - (True,  "loose")  : 品牌名 + 型号所有主要 token 都出现在回复中
    - (True,  "token")  : 无品牌时，商品名 ≥75% 的主要 token 出现在回复中
    - (False, "miss")   : 完全未命中
    """
    if not reply_text:
        return False, "miss"

    # ── Level 1: 严格命中（深度归一化 + 连续子串）──
    norm_reply_deep = _normalize_deep(reply_text)
    norm_name_deep  = _normalize_deep(full_name)
    if norm_name_deep and norm_name_deep in norm_reply_deep:
        return True, "strict"

    # ─ Level 2 & 3: token 匹配（用保留空格的归一化，确保词边界正确）──
    norm_reply = _normalize_reply(reply_text)

    # 提取商品名的主要 token（包含品牌，品牌名也是重要关键词）
    all_tokens = _tokenize_name(full_name)

    # ── Level 2: 宽松命中（品牌 + 型号所有 token 同时出现）──
    if brand and len(brand) >= 2:
        norm_brand = _normalize_deep(brand)
        brand_ok   = norm_brand in norm_reply_deep
        brand_tokens = set(_tokenize_name(brand))
        model_tokens = [t for t in all_tokens if t not in brand_tokens] or all_tokens
        model_ok   = all(_token_in_text(t, norm_reply) for t in model_tokens)
        if brand_ok and model_ok:
            return True, "loose"

    # ── Level 3: 全部 token 命中（≥75% 的 token 出现，含品牌名）──
    #    解决 品牌中英名不一致（Lenovo↔联想）或 回复略写（毒蝰→毒）的情况
    if all_tokens:
        hit_count = sum(1 for t in all_tokens if _token_in_text(t, norm_reply))
        hit_rate  = hit_count / len(all_tokens)
        if hit_rate >= 0.75:
            return True, "token"

    return False, "miss"


# ---------- Spec 合规率判定 ----------


def check_spec_compliance(
    reply_text: str, product: Any, round_num: int
) -> tuple[float, dict]:
    """判定豆包回复中是否包含第 1~round_num 轮所有已透露的特征

    匹配策略：深度归一化后子串匹配（去所有标点符号）
    """
    from evaluator.product_loader import get_checkable_requirements

    reqs = get_checkable_requirements(product, round_num)
    if not reqs:
        return 1.0, {"matched": [], "missed": []}

    norm_reply = _normalize_deep(reply_text) if reply_text else ""

    matched_names: list[str] = []
    missed_names: list[str] = []

    for req_name, keyword in reqs:
        kw_norm = _normalize_deep(keyword)
        if kw_norm and kw_norm in norm_reply:
            matched_names.append(f"{req_name}:{keyword}")
        else:
            missed_names.append(f"{req_name}:{keyword}")

    score = len(matched_names) / len(reqs)
    return score, {"matched": matched_names, "missed": missed_names}


def check_round_compliance_rule(user_text: str, reply_text: str) -> tuple[float, str]:
    """【规则版】检查豆包回复是否回应了用户当轮提出的需求/约束

    对用户消息中的关键约束（价格、品牌、需求词等）逐项检查
    是否在豆包回复中得到回应。

    Returns: (score 0~1, detail_string)
    """
    if not reply_text:
        return 0.0, "无回复"
    if not user_text:
        return 1.0, "无输入"

    checks: list[tuple[str, bool]] = []
    reply_lower = reply_text.lower()

    # --- 价格要求 ---
    price_m = _re.search(r"(\d{3,5})\s*(?:左右|以内|以上|之间|到)", user_text)
    if price_m:
        target = int(price_m.group(1))
        reply_nums = [
            int(n) for n in _re.findall(r"(\d{3,6})", reply_text)
            if 100 <= int(n) <= 999999
        ]
        if reply_nums:
            in_range = any(target * 0.3 <= n <= target * 2.5 for n in reply_nums)
            checks.append(("提及相关价位", in_range))
        else:
            mentions = any(k in reply_text for k in ["预算", "价格", "价位", "元", "块钱"])
            checks.append(("回应价格", mentions))

    # --- 品牌要求 ---
    brand_m = _re.search(
        r"(?:偏好|想看看|想要|喜欢|看看)\s*(.+?)(?:家的|这个牌子|的产品|的|牌|$)",
        user_text,
    )
    if brand_m:
        brand_name = brand_m.group(1).strip()
        if brand_name and len(brand_name) >= 2:
            checks.append((f"提及{brand_name}", brand_name in reply_text))

    # --- 需求关键词 ---
    _need_map = {
        "高性能": ["性能", "处理器", "芯片", "高性能", "旗舰", "强劲"],
        "轻薄便携": ["轻", "薄", "便携", "重量", "机身"],
        "轻便": ["轻", "便携", "薄"],
        "拍照好": ["拍照", "相机", "摄像", "镜头", "像素", "影像"],
        "降噪好": ["降噪", "主动降噪", "ANC", "噪音"],
        "降噪": ["降噪", "主动降噪", "ANC"],
        "续航强": ["续航", "电池", "充电", "持久"],
        "续航好": ["续航", "电池", "充电"],
        "大屏": ["大屏", "英寸", "屏幕"],
        "高刷": ["高刷", "刷新率", "Hz", "144", "165"],
        "旗舰": ["旗舰", "高端", "顶级", "Pro", "Max"],
        "高端": ["旗舰", "高端", "顶级"],
        "游戏": ["游戏", "电竞", "帧率"],
        "打游戏用": ["游戏", "电竞", "手感"],
        "音质好": ["音质", "声音", "低音", "高音", "解析"],
        "大容量": ["容量", "mAh", "毫安"],
        "入门级": ["入门", "新手", "初学"],
        "性能不错": ["性能", "处理器", "流畅"],
        "性能强": ["性能", "处理器", "芯片", "强劲"],
        "视频剪辑": ["剪辑", "视频", "创作", "渲染"],
        "办公": ["办公", "商务", "工作"],
    }
    for need, reply_kws in _need_map.items():
        if need in user_text:
            has_any = any(kw.lower() in reply_lower for kw in reply_kws)
            checks.append((f"回应「{need}」", has_any))

    # --- 推荐请求 ---
    if any(k in user_text for k in ["推荐", "推荐几款", "具体型号", "哪几款", "哪一款"]):
        has_rec = bool(_re.search(
            r"[\u4e00-\u9fff]{2,}.*?[A-Za-z0-9]|[A-Za-z]+\s*\d|[A-Za-z]+\s*[A-Za-z]",
            reply_text,
        ))
        checks.append(("给出推荐", has_rec))

    if not checks:
        return 1.0, "通用交流"

    passed = sum(1 for _, ok in checks if ok)
    score = passed / len(checks)
    details = "; ".join(f"{n}:{'\u2713' if ok else '\u2717'}" for n, ok in checks)
    return round(score, 3), details


# --------------- LLM 版 RCR ---------------

_RCR_SYSTEM_PROMPT = """你是一个专业的 AI 回复质量评估员。
你的任务是：给定一段用户发送的消息和 AI 助手的回复，判断 AI 回复是否**回应了用户消息中提出的每项需求或约束**。

评估规则：
1. 从用户消息中提取所有可辨识的需求/约束（如价格范围、品牌偏好、使用场景、功能要求、推荐请求等）。
2. 对每项需求，判断 AI 回复是否做出了回应（正面推荐、解释说明、给出替代方案均算回应）。
3. 若用户消息不含任何明确需求（如"好的""谢谢"），score 直接给 1.0。

请严格按 JSON 格式返回，不要包含其他内容：
{"score": <0.0~1.0 的浮点数>, "detail": "<简短说明，列出每项需求及是否被回应>"}"""

_RCR_USER_TEMPLATE = """## 用户消息
{user_text}

## AI 回复
{reply_text}"""


def check_round_compliance_llm(user_text: str, reply_text: str) -> tuple[float, str]:
    """【LLM 版】使用外部大模型评估豆包回复是否回应了用户约束

    支持两种 API 类型（通过环境变量 RCR_API_TYPE 控制）：
    - anthropic（默认）：使用 Anthropic Claude API
    - idealab：使用公司 idealab 平台（OpenAI 兼容接口）

    Returns: (score 0~1, detail_string)
    """
    if not reply_text:
        return 0.0, "无回复"
    if not user_text:
        return 1.0, "无输入"

    api_type = os.environ.get("RCR_API_TYPE", "anthropic").lower()

    # 截断过长文本以节省 token
    truncated_reply = reply_text[:3000] if len(reply_text) > 3000 else reply_text
    user_content = _RCR_USER_TEMPLATE.format(
        user_text=user_text,
        reply_text=truncated_reply,
    )

    try:
        if api_type == "idealab":
            result_text = _call_idealab(user_content)
        else:
            result_text = _call_anthropic(user_content)

        # 处理 markdown 包裹
        if result_text.startswith("```"):
            result_text = result_text.split("```")[1]
            if result_text.startswith("json"):
                result_text = result_text[4:]
            result_text = result_text.strip()

        data = json.loads(result_text)
        score = float(data.get("score", 0.5))
        detail = data.get("detail", "")
        return round(max(0.0, min(1.0, score)), 3), detail

    except Exception as e:
        log.warning(f"LLM RCR 调用失败({e})，回退到规则版")
        return check_round_compliance_rule(user_text, reply_text)


def _call_anthropic(user_content: str) -> str:
    """调用 Anthropic Claude API"""
    api_key = os.environ.get("ANTHROPIC_API_KEY", "")
    if not api_key:
        raise ValueError("ANTHROPIC_API_KEY 未配置")
    import anthropic
    client = anthropic.Anthropic(api_key=api_key)
    resp = client.messages.create(
        model=os.environ.get("RCR_LLM_MODEL", "claude-sonnet-4-6"),
        max_tokens=256,
        temperature=0.0,
        system=_RCR_SYSTEM_PROMPT,
        messages=[{"role": "user", "content": user_content}],
    )
    return resp.content[0].text.strip()


def _call_idealab(user_content: str) -> str:
    """调用 idealab 平台（OpenAI 兼容接口）"""
    api_key = os.environ.get("RCR_API_KEY", "")
    if not api_key:
        raise ValueError("RCR_API_KEY 未配置")
    base_url = os.environ.get(
        "RCR_API_BASE_URL",
        "https://idealab.alibaba-inc.com/api/openai/v1",
    )
    model = os.environ.get("RCR_LLM_MODEL", "qwen3-coder-plus")

    from openai import OpenAI
    client = OpenAI(api_key=api_key, base_url=base_url)
    resp = client.chat.completions.create(
        model=model,
        max_tokens=256,
        temperature=0.0,
        messages=[
            {"role": "system", "content": _RCR_SYSTEM_PROMPT},
            {"role": "user", "content": user_content},
        ],
    )
    return resp.choices[0].message.content.strip()


def check_round_compliance(user_text: str, reply_text: str) -> tuple[float, str]:
    """统一入口：根据环境变量 RCR_MODE 选择规则版或 LLM 版

    - RCR_MODE=llm  → 使用 LLM 语义评估
    - RCR_MODE=rule （默认）→ 使用规则关键词匹配

    Returns: (score 0~1, detail_string)
    """
    mode = os.environ.get("RCR_MODE", "rule").lower()
    if mode == "llm":
        return check_round_compliance_llm(user_text, reply_text)
    return check_round_compliance_rule(user_text, reply_text)


def compute_metrics(records: List[EvalRecord]) -> Dict[str, Any]:
    """
    计算汇总指标

    返回：
    {
        "total": 100,
        "success_count": N,
        "success_rate": 0.xx,
        "avg_hit_round": x.x,           # 仅命中样本
        "warr": 0.xx,                   # 加权效率分（主指标）
        "round_distribution": [n1..n5, n_miss],
        "category_hit_rate": {...},
        "brand_hit_rate": {...},
        "avg_total_seconds": x.x,
        "per_record_summary": [...],
    }
    """
    if not records:
        return {"total": 0}

    total = len(records)
    success = [r for r in records if r.matched and r.hit_round is not None]
    success_count = len(success)

    # 轮次分布（1~5 + miss）
    dist = [0, 0, 0, 0, 0, 0]  # [R1, R2, R3, R4, R5, miss]
    for r in records:
        if r.matched and r.hit_round in (1, 2, 3, 4, 5):
            dist[r.hit_round - 1] += 1
        else:
            dist[5] += 1

    # 平均命中轮次
    avg_hit_round = (
        sum(r.hit_round for r in success) / success_count if success_count else 0.0
    )

    # 加权效率分 WARR（主指标）：1 轮得 1 分、5 轮得 0.2、miss 得 0
    warr = sum(
        (6 - r.hit_round) / 5 if r.matched and r.hit_round else 0.0 for r in records
    ) / total

    # 类目命中率
    cat_hit: Dict[str, list[int]] = defaultdict(lambda: [0, 0])  # [hit, total]
    for r in records:
        cat_hit[r.category][1] += 1
        if r.matched:
            cat_hit[r.category][0] += 1
    cat_rate = {
        cat: {"total": b, "hit": a, "rate": round(a / b, 3) if b else 0.0}
        for cat, (a, b) in cat_hit.items()
    }

    # 品牌命中率
    brand_hit: Dict[str, list[int]] = defaultdict(lambda: [0, 0])
    for r in records:
        brand_hit[r.brand][1] += 1
        if r.matched:
            brand_hit[r.brand][0] += 1
    brand_rate = {
        br: (round(a / b, 3) if b else 0.0) for br, (a, b) in brand_hit.items()
    }

    # 平均耗时
    avg_total_seconds = sum(r.total_seconds for r in records) / total

    return {
        "total": total,
        "success_count": success_count,
        "success_rate": round(success_count / total, 3) if total else 0.0,
        "avg_hit_round": round(avg_hit_round, 2),
        "warr": round(warr, 4),
        "round_distribution": dist,
        "avg_spec_compliance": round(
            sum(r.avg_spec_compliance for r in records) / total, 3
        ) if total else 0.0,
        "avg_round_compliance": round(
            sum(r.avg_round_compliance for r in records) / total, 3
        ) if total else 0.0,
        "hit_spec_compliance": round(
            sum(r.avg_spec_compliance for r in success) / len(success), 3
        ) if success else 0.0,
        "category_hit_rate": cat_rate,
        "brand_hit_rate": brand_rate,
        "avg_total_seconds": round(avg_total_seconds, 2),
        "per_record_summary": [
            {
                "idx": r.product_idx,
                "name": r.full_name,
                "category": r.category,
                "hit_round": r.hit_round if r.matched else None,
                "match_level": r.match_level,
                "scr": r.avg_spec_compliance,
                "round_compliance": r.avg_round_compliance,
                "seconds": round(r.total_seconds, 2),
                "error": r.error,
            }
            for r in records
        ],
    }


# ---------- 报告持久化 ----------


def save_jsonl(records: List[EvalRecord], path: str | Path) -> None:
    """逐行写 JSONL（追加友好）"""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("w", encoding="utf-8") as f:
        for r in records:
            f.write(r.to_json() + "\n")


def load_jsonl(path: str | Path) -> List[EvalRecord]:
    """从 JSONL 读回 EvalRecord 列表"""
    p = Path(path)
    if not p.exists():
        return []
    out: List[EvalRecord] = []
    with p.open("r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                out.append(EvalRecord.from_json(line))
    return out


def append_jsonl(records: List[EvalRecord], path: str | Path) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("a", encoding="utf-8") as f:
        for r in records:
            f.write(r.to_json() + "\n")


def render_markdown_report(metrics: Dict[str, Any]) -> str:
    """渲染 Markdown 汇总报告"""
    lines: List[str] = []
    lines.append("# 豆包商品检索性能评估报告")
    lines.append("")
    lines.append("## 核心指标")
    lines.append("")
    lines.append(f"- **总样本数**: {metrics['total']}")
    lines.append(f"- **成功数**: {metrics['success_count']}")
    lines.append(f"- **成功率 (R)**: {metrics['success_rate']*100:.1f}%")
    lines.append(f"- **平均命中轮次 (M)**: {metrics['avg_hit_round']}")
    lines.append(f"- **加权效率分 WARR（主指标）**: **{metrics['warr']:.4f}**")
    lines.append(f"- **Spec 合规率 SCR（全商品均値）**: **{metrics['avg_spec_compliance']:.1%}**")
    lines.append(f"- **Spec 合规率 SCR（命中商品均値）**: **{metrics['hit_spec_compliance']:.1%}**")
    lines.append(f"- **需求合规率 RCR（全商品均値）**: **{metrics.get('avg_round_compliance', 0):.1%}**")
    lines.append(f"- **平均总耗时**: {metrics['avg_total_seconds']:.1f}s")
    lines.append("")
    lines.append("## 指标计算说明")
    lines.append("")
    lines.append("| 指标 | 计算方式 |")
    lines.append("|------|---------|")
    lines.append("| 成功率 (R) | `success_count / total`，即命中商品数 ÷ 总样本数 |")
    lines.append("| 平均命中轮次 (M) | `sum(hit_round) / success_count`，仅对命中商品求均值 |")
    lines.append("| 加权效率分 WARR（主指标） | `sum((6 - hit_round) / 5) / total`；第1轮命中得1分，第5轮得0.2分，未命中得0分，最终除以总样本数 |")
    lines.append("| Spec 合规率 SCR（全商品均値） | `sum(avg_spec_compliance) / total`，所有商品的 SCR 均值 |")
    lines.append("| Spec 合规率 SCR（命中商品均値） | `sum(avg_spec_compliance of hit) / success_count`，仅命中商品的 SCR 均值 |")
    lines.append("| 需求合规率 RCR | `sum(avg_round_compliance) / total`，每轮检查豆包回复是否回应用户约束（价格、品牌、需求词等） |")
    lines.append("")
    lines.append("## 轮次分布")
    lines.append("")
    dist = metrics["round_distribution"]
    for i, n in enumerate(dist[:5], start=1):
        lines.append(f"- 第 {i} 轮命中: {n}")
    lines.append(f"- 未命中: {dist[5]}")
    lines.append("")
    lines.append("## 类目命中率")
    lines.append("")
    lines.append("| 类目 | 总数 | 命中 | 命中率 |")
    lines.append("|------|------|------|--------|")
    total_all = 0
    hit_all = 0
    for cat, info in sorted(metrics.get("category_hit_rate", {}).items(), key=lambda x: x[1]["total"] if isinstance(x[1], dict) else 0, reverse=True):
        if isinstance(info, dict):
            t, h, r = info["total"], info["hit"], info["rate"]
        else:
            # 兼容旧格式
            t, h, r = 0, 0, info
        total_all += t
        hit_all += h
        lines.append(f"| {cat} | {t} | {h} | {r*100:.1f}% |")
    overall_rate = hit_all / total_all * 100 if total_all else 0
    lines.append(f"| **合计** | **{total_all}** | **{hit_all}** | **{overall_rate:.1f}%** |")
    lines.append("")
    lines.append("## 品牌命中率")
    lines.append("")
    lines.append("| 品牌 | 命中率 |")
    lines.append("|------|--------|")
    for br, rate in metrics.get("brand_hit_rate", {}).items():
        lines.append(f"| {br} | {rate*100:.1f}% |")
    lines.append("")
    lines.append("## 逐条商品结果")
    lines.append("")
    lines.append("| # | 商品 | 类目 | 命中轮次 | SCR | RCR | 耗时 |")
    lines.append("|---|------|------|---------|-----|-----|------|")
    for item in metrics.get("per_record_summary", []):
        hit = item["hit_round"] if item["hit_round"] is not None else "未命中"
        rcr = item.get("round_compliance", 0)
        lines.append(f"| {item['idx']} | {item['name']} | {item['category']} | {hit} | {item['scr']:.0%} | {rcr:.0%} | {item['seconds']}s |")
    return "\n".join(lines)


def save_report(metrics: Dict[str, Any], out_dir: str | Path) -> Path:
    """写 eval_report.md 与 eval_report.json"""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    md_path = out_dir / "eval_report.md"
    md_path.write_text(render_markdown_report(metrics), encoding="utf-8")
    json_path = out_dir / "eval_report.json"
    json_path.write_text(
        json.dumps(metrics, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return md_path

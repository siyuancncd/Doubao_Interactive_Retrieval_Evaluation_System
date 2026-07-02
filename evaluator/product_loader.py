"""从 100_products.md 解析目标商品，并生成初始 query / 多轮追问提示"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import List


@dataclass
class TargetProduct:
    """单条目标商品"""

    idx: int
    full_name: str
    category: str
    price: int
    brand: str
    core_params: str
    color_info: str = ""
    detail: str = ""
    initial_query: str = ""
    follow_up_hints: List[str] = field(default_factory=list)


# ---------- MD 解析 ----------

_FIELD_RE = re.compile(r"^- \*\*(.+?)\*\*[：:](.+)$")
_TITLE_RE = re.compile(r"^### (\d+)\.\s+(.+?)\s*$")
_PRICE_RE = re.compile(r"[¥￥]?\s*([\d,]+)")


def _parse_price(raw: str) -> int:
    m = _PRICE_RE.search(raw.replace(",", ""))
    return int(m.group(1)) if m else 0


def _parse_blocks(text: str) -> List[dict]:
    """按 '### N. xxx' 切分块"""
    blocks: List[dict] = []
    current: dict | None = None
    for raw_line in text.splitlines():
        line = raw_line.strip()
        tm = _TITLE_RE.match(line)
        if tm:
            if current:
                blocks.append(current)
            current = {"idx": int(tm.group(1)), "full_name": tm.group(2), "fields": {}}
            continue
        if current is None:
            continue
        fm = _FIELD_RE.match(line)
        if fm:
            current["fields"][fm.group(1).strip()] = fm.group(2).strip()
    if current:
        blocks.append(current)
    return blocks


# ---------- Query / 追问生成 ----------

# 类目 -> 特征词（用于首轮 query 的口语化包装）
_CATEGORY_KEYWORD = {
    "笔记本电脑": ("笔记本", "轻薄本"),
    "手机": ("手机", "智能手机"),
    "耳机": ("耳机", "无线耳机"),
    "显示器": ("显示器", "显示屏"),
    "鼠标": ("鼠标", "游戏鼠标"),
    "相机": ("相机", "微单相机"),
    "平板电脑": ("平板", "平板电脑"),
    "台式电脑": ("台式机", "游戏台式机"),
    "显卡": ("显卡", "游戏显卡"),
    "电子手表": ("智能手表", "运动手表"),
    "音响设备": ("音响", "蓝牙音箱"),
    "充电宝": ("充电宝", "移动电源"),
}


# ---------- 模糊化工具函数 ----------


def _fuzzy_price(price: int) -> str:
    """精确价格 -> 口语化价格区间

    14999 -> "一万五左右"
    7999  -> "八千左右"
    5999  -> "六千左右"
    199   -> "两百以内"
    """
    if price <= 0:
        return "看情况"
    if price < 500:
        return f"{int((price + 99) // 100) * 100} 以内"
    if price < 1000:
        return f"{price // 100 * 100} 左右"
    if price < 5000:
        low = (price // 500) * 500
        high = low + 500
        return f"{low} 到 {high} 之间"
    if price < 10000:
        # 如 7999 -> "八千左右"
        qian = round(price / 1000) * 1000
        return f"{qian} 左右"
    # 10000+
    wan = price / 10000
    rounded = round(wan * 2) / 2  # 0.5 万粒度
    if abs(rounded - wan) < 0.1:
        if rounded == int(rounded):
            return f"{int(rounded)} 万左右"
        return f"{rounded} 万左右"
    return f"{(wan + 0.5):.1f} 万以内"


def _fuzzy_size(raw: str) -> str | None:
    """"14.2 英寸 Liquid Retina XDR" -> "14 寸"，取整英寸"""
    m = re.search(r"(\d+)\.?\d*\s*英寸", raw)
    if not m:
        return None
    return f"{m.group(1)} 寸"


def _fuzzy_chip(raw: str) -> str | None:
    """"Intel Core Ultra 7 155H" -> "酷睿 Ultra 7"；
    "M4 Pro 芯片" -> "M4 Pro"；
    "骁龙 8 至尊版" -> "骁龙8 至尊版"；
    "麒麟 9020" -> "麒麟9000系列"；
    "天玑 9300" -> "天玑9000系列"；
    太具体的规格返回 None（丢弃）"""
    s = raw.strip()
    # Apple M 系列
    m = re.search(r"(M\d(?:\s*(?:Pro|Max|Ultra))?)\s*(?:芯片)?", s)
    if m:
        return m.group(1)
    # Apple A 系列（保留完整如 A18 Pro）
    m = re.search(r"(A\d{1,2}(?:\s*Pro)?)", s)
    if m:
        return m.group(1)
    # Apple H 系列（AirPods 芯片）
    m = re.search(r"(H\d)\s*(?:芯片)?", s)
    if m:
        return m.group(1)
    # 高通骁龙（Snapdragon）
    m = re.search(r"(骁龙|Snapdragon)\s*(\d)\s*(Gen\s*\d|至尊版|Elite)?", s, re.IGNORECASE)
    if m:
        suffix = m.group(3) or ""
        return f"骁龙{m.group(2)} {suffix}".strip()
    # 华为麒麟
    m = re.search(r"(麒麟|Kirin)\s*(\d{3,4})", s, re.IGNORECASE)
    if m:
        num = int(m.group(2))
        series = (num // 1000) * 1000  # 9020 -> 9000
        return f"麒麟{series}系列"
    # 联发科天玑
    m = re.search(r"(天玑|Dimensity)\s*(\d{3,4})", s, re.IGNORECASE)
    if m:
        num = int(m.group(2))
        series = (num // 1000) * 1000  # 9300 -> 9000
        return f"天玑{series}系列"
    # 三星 Exynos
    m = re.search(r"(Exynos)\s*(\d{3,4})", s, re.IGNORECASE)
    if m:
        return f"Exynos {m.group(2)}"
    # Intel Core 系列
    m = re.search(r"(Core|酷睿)\s*((?:Ultra\s*)?[iI]?\d(?:\s*(?:Pro|Max))?)", s, re.IGNORECASE)
    if m:
        series = m.group(2).strip()
        # 只保留系列名（去掉具体型号数字如 155H、185H）
        series = re.sub(r"\s*\d{2,4}[A-Z]?$", "", series).strip()
        return f"酷睿 {series}" if series else "酷睿"
    # Intel i 系列
    m = re.search(r"(i\d)-?\d*", s)
    if m:
        return f"酷睿 {m.group(1)}"
    # AMD Ryzen
    m = re.search(r"(Ryzen|锐龙)\s*(\d)", s, re.IGNORECASE)
    if m:
        return f"锐龙 {m.group(2)}"
    # NVIDIA GPU（GB202、RTX 5090 等）
    m = re.search(r"(RTX\s*\d{3,4}(?:\s*(?:Super|Ti))?)", s, re.IGNORECASE)
    if m:
        return m.group(1)
    # 太具体的芯片代号（如 GB202）-> 丢弃，避免暴露型号
    return None


def _extract_model(full_name: str, brand: str) -> str:
    """从全名中剥离品牌词，得到型号部分"""
    name = full_name
    if brand and name.startswith(brand):
        name = name[len(brand):].strip()
    return name


def _pick_two_features(params: list[str]) -> list[str]:
    """从核心参数列表中挑 1~2 个适合首轮 query 的**模糊化**特征"""
    picked: list[str] = []

    # 1) 尺寸（口语化）
    for p in params:
        fz = _fuzzy_size(p)
        if fz:
            picked.append(fz)
            break

    # 2) 芯片/处理器（口语化）
    for p in params:
        fc = _fuzzy_chip(p)
        if fc:
            picked.append(fc)
            break

    # 3) 兜底：取第一个非尺寸非芯片、长度适中的参数（做轻度模糊）
    if len(picked) < 1:
        for p in params:
            if _fuzzy_size(p) or _fuzzy_chip(p) or _is_chip_like(p):
                continue
            if len(p) <= 15:
                picked.append(p)
                break

    return picked[:2]


def _infer_vague_need(p: TargetProduct) -> str:
    """根据商品特征推断一个模糊、口语化的需求描述词"""
    cat = p.category
    params = p.core_params.lower()
    detail = (p.detail or "").lower()
    price = p.price

    if "笔记本" in cat:
        if any(k in detail for k in ["轻", "薄", "便携", "超轻"]):
            return "轻薄便携"
        if any(k in params for k in ["pro", "rtx", "i9", "i7"]):
            return "高性能"
        if price and price >= 15000:
            return "高端"
        return "性能不错"
    if "手机" in cat:
        if any(k in detail for k in ["影像", "相机", "拍照", "摄影"]):
            return "拍照好"
        if price and price >= 8000:
            return "旗舰"
        if any(k in detail for k in ["续航", "大电池"]):
            return "续航强"
        return "好用"
    if "耳机" in cat:
        if "降噪" in p.core_params:
            return "降噪好"
        return "音质好"
    if "显示器" in cat:
        if any(k in params for k in ["144", "165", "240", "电竞"]):
            return "高刷"
        return "好用"
    if "鼠标" in cat:
        if any(k in params for k in ["游戏", "电竞", "dpi"]):
            return "打游戏用"
        return "好用"
    if "相机" in cat:
        return "入门级"
    if "平板" in cat:
        if price and price >= 7000:
            return "性能强"
        return "好用"
    if "台式" in cat or "电脑" in cat:
        if any(k in params for k in ["rtx", "i9", "r9"]):
            return "高性能"
        return "好用"
    if "显卡" in cat:
        return "高性能"
    if "手表" in cat:
        return "好用"
    if "音响" in cat:
        return "音质好"
    if "充电宝" in cat:
        return "大容量"
    return "好用"


def _build_initial_query(p: TargetProduct) -> str:
    """首轮：仅用类目 + 模糊需求描述词，不涉及具体参数或型号

    例：'想买一个高性能笔记本，有什么推荐吗'
    """
    cat_word = _CATEGORY_KEYWORD.get(p.category, (p.category, ""))[0]
    adj = _infer_vague_need(p)
    return f"想买一个{adj}的{cat_word}，有什么推荐吗"


def _build_follow_up_hints(p: TargetProduct) -> list[str]:
    """第 2~5 轮追问提示（逐步透露，但**绝不直接给出完整型号**）"""
    hints: list[str] = []

    # --- 第 2 轮：价格区间 + 追问具体型号 ---
    if p.price:
        hints.append(f"预算大概 { _fuzzy_price(p.price) }，你具体推荐哪几款？请说品牌+型号")
    else:
        hints.append("预算灵活，性价比优先吧。请具体推荐哪几款，带上品牌和型号")

    # --- 第 3 轮：品牌偏好（口语化） ---
    if p.brand:
        # 中文品牌直说，英文品牌加"这个牌子"更口语
        if re.search(r"[\u4e00-\u9fff]", p.brand):
            hints.append(f"想看看 {p.brand} 家的，具体是什么型号？")
        else:
            hints.append(f"偏好 {p.brand} 这个牌子，具体是哪款型号？")
    else:
        hints.append("想要大牌子的，具体是哪款？")

    # --- 第 4 轮：使用场景 / 核心诉求 ---
    scene = _infer_scene(p)
    if scene:
        hints.append(f"{scene}，推荐具体型号吗")
    else:
        hints.append("想要主流配置的，具体是哪一款？")

    # --- 第 5 轮：再补充一个具体特征（但仍不给完整型号） ---
    extra = _pick_extra_hint(p)
    hints.append(extra)

    return hints


def _infer_scene(p: TargetProduct) -> str | None:
    """根据类目和参数推断一句使用场景诉求"""
    cat = p.category
    params = p.core_params.lower()
    if "笔记本" in cat:
        if "pro" in params or "rtx" in params or "max" in params:
            return "主要做视频剪辑、写代码这种重度使用"
        return "主要日常办公、出差带着用"
    if "手机" in cat:
        if p.price and p.price >= 8000:
            return "拍照和性能都要旗舰水平"
        return "日常用，拍照刷视频为主"
    if "耳机" in cat:
        if "降噪" in p.core_params:
            return "通勤坐地铁用，要降噪效果好"
        return "日常听歌运动用"
    if "显示器" in cat:
        if "27" in p.core_params or "32" in p.core_params:
            return "办公看代码用，屏幕要大"
        return "打游戏用，要高刷"
    if "鼠标" in cat:
        if "游戏" in p.core_params or "dpi" in p.core_params.lower():
            return "打游戏用，要手感好"
        return "办公用，要轻便静音"
    if "相机" in cat:
        return "入门摄影爱好者，拍照拍视频都想用"
    if "平板" in cat:
        if p.price and p.price >= 7000:
            return "要画画和剪视频，生产力工具"
        return "看网课看视频为主"
    if "台式" in cat:
        if "rtx" in params or "i9" in params or "r9" in params:
            return "玩 3A 大作，要能跑满"
        return "办公家用，要稳定"
    if "显卡" in cat:
        return "玩大型游戏，4K 画质"
    if "手表" in cat:
        return "跑步健身用，续航要久"
    if "音响" in cat:
        return "放客厅听歌用，音质要好"
    if "充电宝" in cat:
        return "出差旅行用，能上飞机"
    return None


def _is_chip_like(raw: str) -> bool:
    """判断参数是否像芯片/技术代号（即便 _fuzzy_chip 识别不出，也要跳过避免暴露）"""
    s = raw.strip()
    # 芯片代号：2~5 位字母 + 数字组合，如 GB202、AD102、Navi31
    if re.fullmatch(r"[A-Za-z]{1,4}\d{2,4}", s):
        return True
    # 含 RTX/GTX/Navi/GB/AD 等 GPU 代号
    if re.search(r"\b(RTX|GTX|Navi|GB|AD)\d{2,4}\b", s, re.IGNORECASE):
        return True
    return False


def _pick_extra_hint(p: TargetProduct) -> str:
    """第 5 轮：给一个更具体的特征，但仍**避免说出完整型号**"""
    params = [s.strip() for s in p.core_params.split("/") if s.strip()]

    # 跳过尺寸 / 芯片 / 类芯片代号
    skip_types = []
    for pr in params:
        if _fuzzy_size(pr) or _fuzzy_chip(pr) or _is_chip_like(pr):
            skip_types.append(pr)

    for pr in params:
        if pr in skip_types:
            continue
        if len(pr) <= 20:
            return f"想要有 {pr} 这种规格的"

    # 兜底：用芯片系列（模糊化）
    for pr in params:
        fc = _fuzzy_chip(pr)
        if fc:
            return f"芯片想要 {fc} 这类的"

    # 最后兜底
    return "想要主流配置的，不要太老的款"


# ---------- 主入口 ----------


def get_checkable_requirements(p: TargetProduct, up_to_round: int) -> list[tuple[str, str]]:
    """返回第 1~up_to_round 轮内已向用户透露的可检验特征列表

    每个元素为 (req_name, keyword_to_find):
      - req_name : 特征名（中文，付5报告用）
      - keyword  : 应出现在豆包回复中的子串

    轮次对应关系：
      轮 1 : 类目词 + 尺寸（如 '14'） + 芯片（如 'M4 Pro'）
      轮 2 : +品牌（预算针对游戏玩家它不可检验，改报品牌）
      轮 3 : +品牌（提前露出，但此轮才确认）
      轮 4 : 无新增（场景描述难以简单检验）
      轮 5 : +具体规格关键词
    """
    params = [s.strip() for s in p.core_params.split("/") if s.strip()]
    cat_word = _CATEGORY_KEYWORD.get(p.category, (p.category, ""))[0]
    reqs: list[tuple[str, str]] = []

    # 轮 1 起：类目词
    if cat_word:
        reqs.append(("类目", cat_word))

    # 注意：首轮 query 已改为模糊需求（不含具体尺寸/芯片），
    # 所以尺寸和芯片不再作为 R1 即可检验的特征。

    # 轮 3 起：品牌
    if up_to_round >= 3 and p.brand:
        reqs.append(("品牌", p.brand))

    # 轮 5 ：具体规格（从 Q5 hint 提取）
    if up_to_round >= 5 and len(p.follow_up_hints) >= 4:
        hint5 = p.follow_up_hints[3]
        m = re.search(r"想要有\s+(.+?)\s+这种规格", hint5)
        if m:
            spec_kw = m.group(1).strip()
            if spec_kw:
                reqs.append(("规格", spec_kw))

    return reqs


def load_products(md_path: str | Path) -> List[TargetProduct]:
    """解析 MD 文件，返回 TargetProduct 列表（含 initial_query / follow_up_hints）"""
    md_path = Path(md_path)
    if not md_path.exists():
        raise FileNotFoundError(f"商品 MD 不存在: {md_path}")

    text = md_path.read_text(encoding="utf-8")
    blocks = _parse_blocks(text)

    products: List[TargetProduct] = []
    for blk in blocks:
        fields = blk["fields"]
        p = TargetProduct(
            idx=blk["idx"],
            full_name=blk["full_name"],
            category=fields.get("类目", ""),
            price=_parse_price(fields.get("价格", "")),
            brand=fields.get("品牌", ""),
            core_params=fields.get("核心参数", ""),
            color_info=fields.get("颜色信息", ""),
            detail=fields.get("商品详情", ""),
        )
        p.initial_query = _build_initial_query(p)
        p.follow_up_hints = _build_follow_up_hints(p)
        products.append(p)

    return products

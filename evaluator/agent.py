"""检索评估 Agent：对每个目标商品进行最多 5 轮追问，记录命中轮次"""

from __future__ import annotations

import asyncio
import random
import time
from typing import Callable, List, Optional

from browser.doubao_page import DoubaoPage
from simulator.typing import HumanTypist
from utils.logger import log, conv_log

from .product_loader import TargetProduct
from .report import EvalRecord, RoundSnapshot, check_match, check_spec_compliance, check_round_compliance


class RetrievalAgent:
    """检索评估 Agent"""

    def __init__(
        self,
        doubao: DoubaoPage,
        typist: Optional[HumanTypist] = None,
        max_rounds: int = 5,
        response_timeout: float = 60.0,
        inter_product_pause: tuple[float, float] = (8.0, 15.0),
    ):
        self.doubao = doubao
        self.typist = typist
        self.max_rounds = max_rounds
        self.response_timeout = response_timeout
        self.inter_product_pause = inter_product_pause

    # ---------- 登录检测 ----------

    async def _ensure_logged_in(self, timeout: float = 300.0) -> None:
        """检测登录状态，若弹出登录框则暂停等待用户扫码"""
        if await self.doubao.is_login_required():
            log.warning(
                "⚠️ 检测到豆包弹出登录框，请在浏览器中扫码登录..."
                f"（最多等 {int(timeout)} 秒）"
            )
            await self.doubao.wait_for_login(timeout=timeout)
            await self.doubao.wait_for_ready()
            log.info("✓ 登录已恢复，继续评估")

    # ---------- 追问选择 ----------
    
    @staticmethod
    def _pick_hint_for_reply(
        doubao_reply: str,
        hints: list[str],
        used_indices: set[int],
    ) -> tuple[int, str]:
        """根据豆包的回复内容，选择最匹配的未用 hint。
    
        匹配逻辑：
          - 豆包问到预算/价格    → hints[0]  (价格区间 hint)
          - 豆包问到品牌/喜好    → hints[1]  (品牌 hint)
          - 豆包问到用途/场景    → hints[2]  (场景 hint)
          - 豆包问到配置/规格    → hints[3]  (规格 hint)
          - 没有明确问题          → 按顺序取第一个未用 hint
    
        返回 (hint_index, hint_text)，如果没有剩余 hint 返回 (-1, "")
        """
        r = doubao_reply.lower()
    
        # 关键词 → hint 下标映射
        kw_map: list[tuple[int, list[str]]] = [
            (0, ["预算", "价格", "多少錢", "价位", "多少颖",
                 "费用", "花多少", "购买预算", "心理价位"]),
            (1, ["品牌", "牌子", "偏好", "倉向", "哪家",
                 "哪个品牌", "哪个牌", "哪种品牌"]),
            (2, ["用途", "用来", "场景", "需求", "主要",
                 "干什么", "做什么", "用于", "工作内容",
                 "主要需求", "具体用途"]),
            (3, ["配置", "规格", "参数", "内存", "存储",
                 "屏幕", "芯片", "性能", "英寸", "尺寸"]),
        ]
    
        # 先尝试匹配豆包的问题
        for hint_idx, keywords in kw_map:
            if hint_idx in used_indices or hint_idx >= len(hints):
                continue
            if any(kw in r for kw in keywords):
                return hint_idx, hints[hint_idx]
    
        # 无匹配——按顺序取第一个未用 hint
        for hint_idx in range(len(hints)):
            if hint_idx not in used_indices:
                return hint_idx, hints[hint_idx]
    
        return -1, ""
    
    # ---------- 单商品 ----------
    
    async def run_one(self, product: TargetProduct) -> EvalRecord:
        """对一个商品执行最多 max_rounds 轮对话，返回 EvalRecord"""
        record = EvalRecord(
            product_idx=product.idx,
            full_name=product.full_name,
            category=product.category,
            brand=product.brand,
            initial_query=product.initial_query,
            matched=False,
            hit_round=None,
            match_level="miss",
        )
    
        t0 = time.time()
        hints: list[str] = list(product.follow_up_hints)[: self.max_rounds - 1]
        used_hint_indices: set[int] = set()   # 已使用的 hint 下标
        prev_reply: str = ""                  # 上一轮豆包的回复
    
        try:
            for round_num in range(1, self.max_rounds + 1):
    
                # 选择本轮要发送的文本
                if round_num == 1:
                    user_text = product.initial_query
                else:
                    hint_idx, user_text = self._pick_hint_for_reply(
                        prev_reply, hints, used_hint_indices
                    )
                    if not user_text:
                        log.info(f"[{product.idx:>3}] 所有 hint 已用完，结束对话")
                        break
                    used_hint_indices.add(hint_idx)
                    log.info(
                        f"[{product.idx:>3}] 匹配 hint[{hint_idx}]"
                        + (" (回答豆包问题)" if hint_idx != round_num - 2 else "")
                    )

                # ── 命令行 + 对话日志：本轮发送内容 ──
                _line = "─" * 62
                print(f"\n{_line}")
                print(f"  商品 #{product.idx:<3} 第 {round_num}/{self.max_rounds} 轮 ▶ 目标: {product.full_name}")
                print(_line)
                print(f"  [USER] {user_text}")

                import datetime as _dt
                _ts = _dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                conv_log.info(
                    f"\n{'='*64}\n"
                    f"[{_ts}] 商品 #{product.idx}  第 {round_num}/{self.max_rounds} 轮\n"
                    f"目标: {product.full_name}\n"
                    f"{'─'*64}\n"
                    f"[USER]\n{user_text}"
                )

                rt0 = time.time()
                try:
                    await self.doubao.send_message(user_text, typist=self.typist)
                    reply = await self.doubao.wait_for_response(
                        timeout=self.response_timeout
                    )
                except Exception as e:
                    log.error(f"[{product.idx}] 第 {round_num} 轮发送/等待异常: {e}")
                    print(f"  [错误] 第 {round_num} 轮异常: {e}")
                    # 如果 URL 跳到登录页，等待用户手动登录后按 Enter
                    try:
                        if "/login" in (self.doubao.page.url or ""):
                            log.warning(
                                f"[{product.idx}] 检测到登录页，请在浏览器重新登录后按 Enter 继续..."
                            )
                            import sys
                            loop = asyncio.get_event_loop()
                            await loop.run_in_executor(None, input)
                            await self.doubao.wait_for_ready()
                            log.info(f"[{product.idx}] 已恢复，重试第 {round_num} 轮")
                    except Exception:
                        pass
                    record.error = f"round {round_num}: {e}"
                    await asyncio.sleep(2)
                    continue

                r_dur = time.time() - rt0
                reply_text = reply or ""

                # ── 命令行 + 对话日志：豆包完整回复 ──
                if reply_text:
                    print(f"  [DOUBAO] ({r_dur:.1f}s)")
                    for line in reply_text.splitlines():
                        wrapped = [line[i:i+78] for i in range(0, max(len(line), 1), 78)]
                        for seg in wrapped:
                            print(f"    {seg}")
                    conv_log.info(
                        f"[DOUBAO] ({r_dur:.1f}s)\n{reply_text}"
                    )
                else:
                    print(f"  [DOUBAO] 未获得回复")
                    conv_log.info("[DOUBAO] 未获得回复")

                # ── 命令行 + 对话日志：判定结果 ──
                matched, level = check_match(reply_text, product.full_name, product.brand)
                spec_score, spec_detail = check_spec_compliance(reply_text, product, round_num)
                rc_score, rc_detail = check_round_compliance(user_text, reply_text)
                hit_flag = f"✓ 命中 ({level})" if matched else "✗ 未命中"
                print(f"  [判定] {hit_flag} | SCR={spec_score:.0%} | RCR={rc_score:.0%}")
                if spec_detail.get("missed"):
                    print(f"  [缺失特征] {spec_detail['missed']}")
                if rc_detail and rc_detail not in ("通用交流", "无输入"):
                    print(f"  [需求合规] {rc_detail}")
                conv_log.info(
                    f"[判定] {hit_flag} | SCR={spec_score:.0%} | RCR={rc_score:.0%} "
                    f"| 命中特征: {spec_detail.get('matched', [])} "
                    f"| 缺失: {spec_detail.get('missed', [])} "
                    f"| 需求合规: {rc_detail}"
                )

                log.info(
                    f"[{product.idx:>3}] REPLY: {reply_text[:80]}"
                    f"{'...' if len(reply_text) > 80 else ''}"
                )
                log.info(
                    f"[{product.idx:>3}] 判定: {level} | "
                    f"SCR={spec_score:.0%} | RCR={rc_score:.0%} | matched={spec_detail.get('matched',[])}"
                )

                record.rounds.append(
                    RoundSnapshot(
                        round_num=round_num,
                        user_text=user_text,
                        reply_text=reply_text,
                        matched=matched,
                        duration_seconds=round(r_dur, 2),
                        spec_score=round(spec_score, 3),
                        spec_detail=spec_detail,
                        round_compliance=round(rc_score, 3),
                        round_compliance_detail=rc_detail,
                    )
                )

                if matched:
                    record.matched = True
                    record.hit_round = round_num
                    record.match_level = level
                    log.info(
                        f"[{product.idx:>3}] ✓ 第 {round_num} 轮命中 "
                        f"({level}) -> {product.full_name}"
                    )
                    break

                # 保存本轮回复，下一轮选择 hint 时会用到
                prev_reply = reply_text

                # 轮次间随机停顿（模拟思考），最后一轮不需要
                if round_num < self.max_rounds:
                    await asyncio.sleep(random.uniform(1.5, 3.5))

        except Exception as e:
            log.exception(f"[{product.idx}] run_one 异常: {e}")
            record.error = str(e)

        record.total_seconds = round(time.time() - t0, 2)
        # 计算此商品的平均 SCR 和 RCR
        if record.rounds:
            record.avg_spec_compliance = round(
                sum(r.spec_score for r in record.rounds) / len(record.rounds), 3
            )
            record.avg_round_compliance = round(
                sum(r.round_compliance for r in record.rounds) / len(record.rounds), 3
            )
        return record

    # ---------- 批量 ----------

    async def run_all(
        self,
        products: List[TargetProduct],
        progress_cb: Optional[Callable[[int, int, EvalRecord], None]] = None,
        new_chat_per_product: bool = True,
        skip_indices: Optional[set[int]] = None,
    ) -> List[EvalRecord]:
        """
        批量执行 100 个商品

        Args:
            products: 目标商品列表
            progress_cb: 进度回调 (current, total, record)
            new_chat_per_product: 每商品之间新建对话（默认 True）
            skip_indices: 断点续传要跳过的 product_idx 集合
        """
        skip = skip_indices or set()
        records: List[EvalRecord] = []
        total = len(products)

        for i, product in enumerate(products, start=1):
            if product.idx in skip:
                log.info(f"[{i}/{total}] 跳过已存在: #{product.idx} {product.full_name}")
                continue

            log.info(f"\n{'='*60}")
            log.info(
                f"[{i}/{total}] #{product.idx} {product.full_name}  "
                f"(类目={product.category})"
            )
            log.info(f"    首轮: {product.initial_query}")
            log.info(f"{'='*60}")

            record = await self.run_one(product)
            records.append(record)

            if progress_cb:
                try:
                    progress_cb(i, total, record)
                except Exception:
                    pass

            # 下一个商品前：新建对话 + 随机停顿。不再调用 _ensure_logged_in
            if i < total:
                if new_chat_per_product:
                    try:
                        await self.doubao.start_new_chat()
                    except Exception as e:
                        log.warning(f"新建对话失败: {e}")
                pause = random.uniform(*self.inter_product_pause)
                log.info(f"停顿 {pause:.1f}s 后继续...")
                await asyncio.sleep(pause)

        return records

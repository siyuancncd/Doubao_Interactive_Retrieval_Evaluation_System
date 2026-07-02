"""豆包页面交互 - 封装元素定位、发送消息、提取回复"""

import asyncio
from playwright.async_api import Page, TimeoutError as PlaywrightTimeout

from config import DoubaoConfig
from utils.logger import log
from utils.retry import async_retry


class DoubaoPage:
    """豆包页面交互封装"""

    def __init__(self, page: Page, config: DoubaoConfig = None):
        self.page = page
        self.config = config or DoubaoConfig()

    async def wait_for_ready(self) -> None:
        """等待页面就绪（聊天输入框出现）"""
        log.info("等待豆包页面就绪...")
        try:
            await self.page.wait_for_selector(
                self.config.input_selector,
                timeout=self.config.page_load_timeout * 1000,
            )
            log.info("豆包页面就绪 ✓")
        except PlaywrightTimeout:
            log.warning("输入框未检测到，可能需要登录")
            raise

    async def is_login_required(self) -> bool:
        """检测是否需要登录

        只有存在明确未登录信号时才返回 True，其余情况一律返回 False。
        避免最少误判，不做保守判断。

        明确未登录信号：
          1) URL 含 /login
          2) 登录弹窗/扫码登录元素可见
        其余均视为已登录。
        """
        # 1) URL 中包含 /login —— 最可靠的未登录信号
        try:
            if "/login" in (self.page.url or ""):
                log.info(f"URL 含 /login -> 未登录: {self.page.url}")
                return True
        except Exception:
            pass

        # 2) 登录弹窗可见
        login_indicators = [
            'text="扫码登录"',
            'text="请登录"',
            '.login-modal',
            '[class*="LoginModal"]',
            '[class*="login-modal"]',
            '[class*="login-dialog"]',
        ]
        for selector in login_indicators:
            try:
                el = await self.page.query_selector(selector)
                if el and await el.is_visible():
                    log.warning(f"登录弹窗可见: {selector}")
                    return True
            except Exception:
                continue

        # 不带 textarea 判断，不做保守判断——没有明确未登录信号就视为已登录
        return False

    async def wait_for_login(self, timeout: float = 300.0) -> None:
        """等待用户手动登录

        Args:
            timeout: 最大等待时间（秒），默认 5 分钟
        """
        log.info("请在浏览器中完成登录...")
        start_time = asyncio.get_event_loop().time()
        last_log_time = start_time
        initial_url = self.page.url or ""

        while True:
            elapsed = asyncio.get_event_loop().time() - start_time
            if elapsed > timeout:
                raise TimeoutError("登录等待超时")

            # 信号 1：URL 从 /login 跳走（登录成功的最可靠信号）
            current_url = self.page.url or ""
            if "/login" in initial_url and "/login" not in current_url:
                log.info(f"URL 已跳转 -> 登录成功 ✓ ({current_url})")
                return

            # 信号 2：综合判定不再需要登录
            try:
                if not await self.is_login_required():
                    log.info("登录成功 ✓")
                    return
            except Exception as e:
                log.debug(f"is_login_required 异常: {e}")

            await asyncio.sleep(2)

            # 每 15 秒打一次心跳日志，避免用户感觉卡死
            now = asyncio.get_event_loop().time()
            if now - last_log_time > 15:
                log.info(f"仍在等待登录... 已耗时 {int(elapsed)}s")
                last_log_time = now

    async def send_message(self, text: str, typist=None) -> None:
        """发送消息

        打字开始前先拍好页面文字快照，wait_for_response() 用这个基线
        计算豆包新增的回复内容（避免打字期间豆包已开始回复导致基线失效）。
        """
        log.info(f"发送消息: {text[:50]}{'...' if len(text) > 50 else ''}")

        # ★ 打字前拍快照（此时豆包尚未收到消息，回复一定不在页面里）
        self._pre_send_baseline = await self._get_page_text()
        log.debug(f"发送前基线文字长度: {len(self._pre_send_baseline)}")

        # ★ 记录发送前的 bot 消息数量，wait_for_response 用来判断是否有新回复
        self._pre_send_bot_count = await self._get_bot_message_count()
        log.debug(f"发送前 bot 消息数: {self._pre_send_bot_count}")

        # 清空上一次网络拦截结果
        try:
            await self.page.evaluate("() => { window.__doubao_captured_reply = null; }")
        except Exception:
            pass

        input_el = self.page.locator(self.config.input_selector).first
        await input_el.click()

        if typist:
            await typist.type_text(self.page, self.config.input_selector, text)
        else:
            await input_el.fill(text)
            await asyncio.sleep(0.3)

        # 点击发送按钮或按 Enter
        try:
            send_btn = self.page.locator(self.config.send_button_selector).first
            if await send_btn.is_visible():
                await send_btn.click()
            else:
                await input_el.press("Enter")
        except Exception:
            await input_el.press("Enter")

        log.info("消息已发送")

    async def _get_page_text(self) -> str:
        """用 TreeWalker 获取页面所有真实文字节点（跳过 script/style）。
        比 innerText 更全面，不受 CSS 显隐影响。
        """
        try:
            return await self.page.evaluate("""
            () => {
                const parts = [];
                const seen = new Set();
                const walker = document.createTreeWalker(
                    document.body,
                    NodeFilter.SHOW_TEXT,
                    {
                        acceptNode(node) {
                            const tag = node.parentElement && node.parentElement.tagName;
                            if (tag === 'SCRIPT' || tag === 'STYLE' || tag === 'NOSCRIPT') {
                                return NodeFilter.FILTER_REJECT;
                            }
                            return NodeFilter.FILTER_ACCEPT;
                        }
                    }
                );
                let node;
                while ((node = walker.nextNode())) {
                    const t = node.textContent.trim();
                    if (t.length > 1 && !seen.has(t)) {
                        seen.add(t);
                        parts.push(t);
                    }
                }
                return parts.join(' ');
            }
            """)
        except Exception:
            return ""

    async def wait_for_response(self, timeout: float = None) -> str:
        """等待并提取 AI 回复。
        
        策略（按优先级）：
        1. 等待豆包渲染完成（停止按钮消失 + 页面稳定）
        2. Live DOM：从消息列表直接取最后一条 bot 回复（精确、无截断）
        3. DOM 差异法兜底（可能截断，但比没有强）
        4. 刷新页面读 _ROUTER_DATA（最后手段）
        """
        timeout = timeout or self.config.response_timeout
        log.info("等待 AI 回复...")

        # 1. 等待渲染完成
        await self._wait_render_complete(timeout)
        
        # 额外等待确保内容完全渲染
        await asyncio.sleep(2.0)
        
        # 2. Live DOM：直接从消息列表取最后一条长文本消息（bot 回复）
        try:
            live_text = await self.page.evaluate("""
            () => {
                // 豆包消息列表结构：.list_items > div(v_list_row)
                const listItems = document.querySelector('.list_items');
                if (!listItems) return {error: 'no .list_items'};
                
                const rows = listItems.children;
                // 从后向前找最后一条有大量文字的消息（即 bot 回复）
                for (let i = rows.length - 1; i >= 0; i--) {
                    const text = (rows[i].innerText || '').trim();
                    if (text.length > 50) {
                        return {text: text, idx: i, total: rows.length};
                    }
                }
                return {error: 'no long message found', total: rows.length};
            }
            """)
            if isinstance(live_text, dict) and live_text.get('text'):
                reply = live_text['text']
                log.info(f"[Live DOM] 成功，idx={live_text.get('idx')}/{live_text.get('total')}，长度={len(reply)}")
                log.info(f"[Live DOM] {reply[:80]}...")
                return reply
            else:
                log.warning(f"[Live DOM] 未命中: {live_text}")
        except Exception as e:
            log.warning(f"[Live DOM] 异常: {e}")
        
        # 3. DOM 差异法兜底（可能截断）
        baseline = getattr(self, "_pre_send_baseline", None) or ""
        if baseline:
            try:
                current = await self._get_page_text()
                new_text = current[len(baseline):].strip() if len(current) > len(baseline) else ""
                if new_text and len(new_text) > 30:
                    log.info(f"[DOM差异-兜底] 长度={len(new_text)}")
                    log.info(f"[DOM差异-兜底] {new_text[:80]}...")
                    return new_text
            except Exception as e:
                log.debug(f"DOM差异异常: {e}")
        
        # 4. 最后手段：刷新页面尝试 _ROUTER_DATA
        try:
            current_url = self.page.url
            log.info(f"[ROUTER_DATA兜底] 当前 URL: {current_url}")
            if current_url and "doubao.com/chat" in current_url:
                await self.page.reload(wait_until="domcontentloaded", timeout=30000)
                await asyncio.sleep(5.0)
                router_text = await self._extract_from_router_data()
                if router_text and len(router_text.strip()) > 10:
                    log.info(f"[ROUTER_DATA] {router_text[:80]}...")
                    return router_text.strip()
                else:
                    log.warning(f"ROUTER_DATA 提取也失败: {repr(router_text)[:60]}")
        except Exception as e:
            log.warning(f"刷新页面失败: {e}")

        log.warning("未获取到回复")
        try:
            from pathlib import Path
            import time as _t
            dbg = Path("eval_results/debug")
            dbg.mkdir(parents=True, exist_ok=True)
            p = dbg / f"no_reply_{int(_t.time())}.png"
            await self.page.screenshot(path=str(p))
            log.warning(f"截图已保存: {p}")
        except Exception:
            pass
        return ""

    async def _wait_render_complete(self, timeout: float) -> None:
        """等待豆包回复渲染完成。
        
        判定标准：
        1. 停止按钮消失（不再生成）
        2. 页面文字稳定（连续 3 次无变化）
        """
        deadline = asyncio.get_event_loop().time() + timeout
        prev_text_len = 0
        stable_count = 0
        STABLE_THRESHOLD = 3
        
        while asyncio.get_event_loop().time() < deadline:
            # 检查停止按钮是否可见（可见说明还在生成）
            generating = False
            try:
                btn = self.page.locator(self.config.stop_button_selector).first
                if await btn.is_visible(timeout=300):
                    generating = True
                    stable_count = 0
            except Exception:
                pass
            
            # 检查流式动画
            if not generating:
                try:
                    for sel in ['[class*="cursor"]', '[class*="typing"]',
                                '[class*="streaming"]', '[class*="Streaming"]']:
                        el = self.page.locator(sel).first
                        if await el.is_visible(timeout=200):
                            generating = True
                            stable_count = 0
                            break
                except Exception:
                    pass
            
            if generating:
                await asyncio.sleep(0.5)
                continue
            
            # 检查页面文字是否稳定
            try:
                current_text = await self._get_page_text()
                current_len = len(current_text)
                
                if current_len == prev_text_len and current_len > 0:
                    stable_count += 1
                    if stable_count >= STABLE_THRESHOLD:
                        log.debug(f"页面稳定，文字长度={current_len}")
                        return
                else:
                    stable_count = 0
                    prev_text_len = current_len
            except Exception:
                pass
            
            await asyncio.sleep(0.5)
        
        log.debug("等待渲染完成超时，继续执行")

    async def _get_bot_message_count(self) -> int:
        """获取当前 _ROUTER_DATA 中 bot 消息的数量（不刷新页面）"""
        try:
            result = await self.page.evaluate("""
            () => {
                const rd = window._ROUTER_DATA;
                if (!rd) return 0;
                const ld = rd.loaderData || {};
                const chatLayout = ld.chat_layout;
                if (!chatLayout) return 0;
                let chatPage = null;
                for (const key of Object.keys(chatLayout)) {
                    if (key.includes('chat_') && key.includes('page')) {
                        chatPage = chatLayout[key];
                        break;
                    }
                }
                if (!chatPage || !chatPage.messageList) return 0;
                const messages = chatPage.messageList.message_list || [];
                return messages.filter(m => m.user_type === 2).length;
            }
            """)
            return result if isinstance(result, int) else 0
        except Exception:
            return 0

    async def _extract_from_router_data(self) -> str:
        """从 window._ROUTER_DATA 提取最后一条 bot 回复。
        
        通过对比发送前记录的 bot 消息数量来判断是否有新回复，
        避免读到旧对话的历史消息。
        
        实际结构：
        routerData.loaderData.chat_layout["chat_(id)/page"].messageList.message_list[]
        - user_type: 2 表示 bot
        - content_block[].content.text_block.text
        """
        pre_count = getattr(self, "_pre_send_bot_count", 0)
        try:
            result = await self.page.evaluate("""
            (preSendBotCount) => {
                const rd = window._ROUTER_DATA;
                if (!rd) return { error: 'no _ROUTER_DATA' };
                
                const ld = rd.loaderData || {};
                const chatLayout = ld.chat_layout;
                if (!chatLayout) return { error: 'no chat_layout', ldKeys: Object.keys(ld) };
                
                // 在 chat_layout 中找 chat_(id)/page 键
                let chatPage = null;
                let foundKey = null;
                for (const key of Object.keys(chatLayout)) {
                    if (key.includes('chat_') && key.includes('page')) {
                        chatPage = chatLayout[key];
                        foundKey = key;
                        break;
                    }
                }
                
                if (!chatPage) return { error: 'no chat page', chatLayoutKeys: Object.keys(chatLayout) };
                if (!chatPage.messageList) return { error: 'no messageList', chatPageKeys: Object.keys(chatPage), foundKey };
                
                const ml = chatPage.messageList;
                const messages = ml.message_list || [];
                if (messages.length === 0) return { error: 'empty message_list', foundKey };
                
                // 过滤出所有 bot 消息
                const botMessages = messages.filter(m => m.user_type === 2);
                const currentBotCount = botMessages.length;
                
                // 如果 bot 消息数没有增加，说明读到的是旧数据
                if (currentBotCount <= preSendBotCount) {
                    return { error: 'no new bot message', currentBotCount, preSendBotCount, foundKey };
                }
                
                // 取最后一条 bot 消息（新产生的）
                const msg = botMessages[botMessages.length - 1];
                const blocks = msg.content_block || [];
                const texts = [];
                
                for (const block of blocks) {
                    const content = block.content || {};
                    const textBlock = content.text_block;
                    if (textBlock && textBlock.text) {
                        texts.push(textBlock.text);
                    }
                }
                
                // 备用：使用 brief
                if (texts.length === 0 && msg.brief) {
                    texts.push(msg.brief);
                }
                
                if (texts.length > 0) {
                    return { text: texts.join('\\n'), botCount: currentBotCount };
                }
                
                return { error: 'no bot message content found', totalMessages: messages.length };
            }
            """, pre_count)
            
            if result is None:
                log.warning("ROUTER_DATA evaluate 返回 null")
                return ""
            
            if isinstance(result, dict):
                if 'error' in result:
                    log.warning(f"ROUTER_DATA 解析: {result}")
                    return ""
                if 'text' in result:
                    return result['text']
            
            # 如果直接返回了字符串
            if isinstance(result, str):
                return result
            
            return ""
        except Exception as e:
            log.warning(f"提取 ROUTER_DATA 异常: {e}")
            return ""


    async def _count_response_elements(self) -> int:
        """废弃：保留接口兼容，始终返回 0"""
        return 0

    async def _wait_response_complete(self, timeout: float, baseline: str = "") -> str:
        """等待回复完成并返回新增文本。
        使用 TreeWalker 文字节点差异，不依赖任何 CSS 选择器。
        """
        deadline = asyncio.get_event_loop().time() + timeout
        baseline_len = len(baseline)
        prev_new = ""
        stable_count = 0
        stop_btn_seen = False
        STABLE_THRESHOLD = 5
        POLL = 1.0
        poll_count = 0

        while asyncio.get_event_loop().time() < deadline:
            poll_count += 1

            # --- 检测停止按钮 ---
            generating = False
            try:
                btn = self.page.locator(self.config.stop_button_selector).first
                if await btn.is_visible(timeout=300):
                    generating = True
                    stop_btn_seen = True
                    stable_count = 0
            except Exception:
                pass

            # --- 检测流式动画 ---
            if not generating:
                try:
                    for sel in [
                        '[class*="cursor"]', '[class*="typing"]',
                        '[class*="streaming"]', '[class*="Streaming"]',
                    ]:
                        el = self.page.locator(sel).first
                        if await el.is_visible(timeout=200):
                            generating = True
                            stable_count = 0
                            break
                except Exception:
                    pass

            if generating:
                await asyncio.sleep(POLL)
                continue

            # --- 获取全页文字节点并求差 ---
            current = await self._get_page_text()
            new_text = current[baseline_len:].strip() if len(current) > baseline_len else ""

            # 每 10 次轮询打一次诸断日志
            if poll_count % 10 == 0:
                log.debug(
                    f"等待回复轮询 #{poll_count}: "
                    f"基线长={baseline_len} 当前长={len(current)} 新增={len(new_text)}"
                )

            if new_text and new_text == prev_new:
                stable_count += 1
                if stable_count >= STABLE_THRESHOLD:
                    if stop_btn_seen:
                        await asyncio.sleep(1.5)
                        final = await self._get_page_text()
                        return final[baseline_len:].strip() or new_text
                    return new_text
            else:
                stable_count = 0
                prev_new = new_text

            await asyncio.sleep(POLL)

        log.warning("等待回复超时，返回已提取的内容")
        return prev_new

    async def _extract_last_response(self) -> str:
        """提取最后一条 AI 回复。

        策略：
        1) JS 扫描所有 class 含 ai/bot/assistant 的元素，取最后一个非空的
        2) 退而求其次：多个 CSS 选择器轮试
        3) 拉取商品卡片 DOM + 图片 alt
        """
        # ------- 1) JS 支持的宽板匹配 -------
        try:
            text = await self.page.evaluate("""
            () => {
                const keywords = ['bot', 'Bot', 'ai', 'Ai', 'AI',
                                  'assistant', 'Assistant',
                                  'response', 'Response',
                                  'reply', 'Reply',
                                  'answer', 'Answer',
                                  'message', 'Message'];
                let candidates = [];
                for (const kw of keywords) {
                    const els = document.querySelectorAll(
                        `[class*="${kw}"],[data-role*="${kw}"],[data-type*="${kw}"]`
                    );
                    candidates.push(...Array.from(els));
                }
                // 去重 + 过滤子元素
                candidates = [...new Set(candidates)];

                // 排除包含其他候选的元素
                candidates = candidates.filter(el => {
                    const parent = el.parentElement;
                    return parent && !candidates.includes(parent);
                });

                // 取最后一个有实质文本的元素
                for (let i = candidates.length - 1; i >= 0; i--) {
                    const t = candidates[i].innerText.trim();
                    if (t.length > 10) return t;
                }
                return '';
            }
            """)
            if text and len(text.strip()) > 10:
                return text.strip()
        except Exception:
            pass

        # ------- 2) CSS 选择器轮试 -------
        reply_selectors = [
            self.config.response_selector,
            '[class*="message"][class*="assistant"]',
            '[class*="message-assistant"]',
            '[class*="bot-message"]',
            '[class*="BotMessage"]',
            '[class*="ai-message"]',
            '[class*="AiMessage"]',
            '[data-role="assistant"]',
            '[class*="chat-item"]:last-child',
        ]
        last_container = None
        for selector in reply_selectors:
            try:
                elements = self.page.locator(selector)
                count = await elements.count()
                if count > 0:
                    last_container = elements.nth(count - 1)
                    break
            except Exception:
                continue

        if not last_container:
            return ""

        # ------- 3) 提取容器文本 + 商品卡片 + 图片 alt -------
        main_text = ""
        try:
            main_text = (await last_container.inner_text()).strip()
        except Exception:
            pass

        card_texts: list[str] = []
        for card_sel in [
            '[class*="product-card"]', '[class*="productCard"]',
            '[class*="recommend"]',   '[class*="goods"]',
        ]:
            try:
                cards = last_container.locator(card_sel)
                n = await cards.count()
                for i in range(n):
                    t = (await cards.nth(i).inner_text()).strip()
                    if t and len(t) < 200:
                        card_texts.append(t)
            except Exception:
                continue

        img_texts: list[str] = []
        try:
            imgs = last_container.locator("img")
            n = await imgs.count()
            for i in range(n):
                img = imgs.nth(i)
                for attr in ("alt", "title"):
                    v = await img.get_attribute(attr)
                    if v and len(v) >= 3 and v.strip() not in img_texts:
                        img_texts.append(v.strip())
        except Exception:
            pass

        parts = [main_text] if main_text else []
        if card_texts:
            parts.append("|" + "|".join(card_texts))
        if img_texts:
            parts.append("[IMG:" + ",".join(img_texts) + "]")
        return "\n".join(parts)

    async def start_new_chat(self) -> None:
        """新建对话：优先点击按钮，失败时导航到豆包首页强制新建"""
        log.info("新建对话...")

        # 候选按钮选择器（由具体到模糊）
        btn_selectors = [
            self.config.new_chat_selector,
            '[data-testid="new-chat"]',
            '.new-chat-button',
            'button:has-text("新对话")',
            'a:has-text("新对话")',
            '[aria-label="新对话"]',
            'button:has-text("开始对话")',
        ]

        for attempt in range(2):  # 最多重试两次
            for selector in btn_selectors:
                try:
                    btn = self.page.locator(selector).first
                    if await btn.is_visible(timeout=1500):
                        await btn.click()
                        await asyncio.sleep(1.5)
                        await self.wait_for_ready()
                        log.info("新对话已创建 ✓")
                        # 重置 bot 计数基线
                        self._pre_send_bot_count = 0
                        return
                except Exception:
                    continue

            if attempt == 0:
                log.warning("未找到新对话按钮，等待 3s 后重试...")
                await asyncio.sleep(3)

        # 所有按钮均失败：导航到豆包首页强制新建对话
        log.warning("新建对话按钮未找到，强制导航到豆包首页新建对话")
        try:
            await self.page.goto(self.config.url, wait_until="domcontentloaded")
            await asyncio.sleep(2)
            await self.wait_for_ready()
            self._pre_send_bot_count = 0
            log.info("已导航到豆包首页，新对话就绪 ✓")
        except Exception as e:
            log.error(f"强制导航失败: {e}，将在当前对话中继续")

    async def send_and_get_response(self, text: str, typist=None, timeout: float = None) -> str:
        """发送消息并等待回复（便捷方法）"""
        await self.send_message(text, typist=typist)
        return await self.wait_for_response(timeout=timeout)

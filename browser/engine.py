"""Playwright 浏览器生命周期管理"""

import json
from pathlib import Path
from playwright.async_api import async_playwright, Browser, BrowserContext, Page

from config import BrowserConfig, DoubaoConfig
from utils.logger import log


class BrowserEngine:
    """浏览器引擎 - 管理 Playwright 浏览器生命周期"""

    def __init__(self, browser_config: BrowserConfig = None, doubao_config: DoubaoConfig = None):
        self.config = browser_config or BrowserConfig()
        self.doubao_config = doubao_config or DoubaoConfig()
        self._playwright = None
        self._browser: Browser | None = None
        self._context: BrowserContext | None = None
        self._page: Page | None = None

    @property
    def page(self) -> Page:
        if self._page is None:
            raise RuntimeError("浏览器未启动，请先调用 start()")
        return self._page

    @property
    def context(self) -> BrowserContext:
        if self._context is None:
            raise RuntimeError("浏览器未启动，请先调用 start()")
        return self._context

    async def start(self, headless: bool = None) -> None:
        """启动浏览器"""
        headless = headless if headless is not None else self.config.headless

        log.info(f"启动浏览器 (headless={headless})...")
        self._playwright = await async_playwright().start()

        self._browser = await self._playwright.chromium.launch(
            headless=headless,
            slow_mo=self.config.slow_mo,
            args=[
                "--disable-blink-features=AutomationControlled",
                "--no-sandbox",
                "--disable-web-security",
                "--disable-features=IsolateOrigins,site-per-process",
            ],
        )

        # 尝试加载持久化状态
        storage_state = None
        state_path = Path(self.config.state_file)
        if state_path.exists():
            log.info(f"加载浏览器状态: {state_path}")
            storage_state = str(state_path)

        self._context = await self._browser.new_context(
            viewport={
                "width": self.config.viewport_width,
                "height": self.config.viewport_height,
            },
            user_agent=self.config.user_agent,
            storage_state=storage_state,
            locale="zh-CN",
            timezone_id="Asia/Shanghai",
        )

        # 在每个页面加载前注入 JS：① 清除自动化标记  ② 拦截 fetch 捕获豆包 SSE 回复
        await self._context.add_init_script("""
            // ─── 反自动化检测 ───
            Object.defineProperty(navigator, 'webdriver', { get: () => undefined });
            window.chrome = { runtime: {} };
            Object.defineProperty(navigator, 'plugins', { get: () => [1,2,3,4,5] });
            Object.defineProperty(navigator, 'languages', { get: () => ['zh-CN','zh','en'] });

            // ─── fetch 拦截器：捕获豆包 SSE 流式回复 ───
            window.__doubao_captured_reply = null;
            (function() {
                const _origFetch = window.fetch;
                window.fetch = async function(url, options) {
                    const resp = await _origFetch.apply(this, arguments);
                    const ct = (resp.headers.get('content-type') || '').toLowerCase();
                    const u  = (typeof url === 'string' ? url : (url && url.url)) || '';

                    // 只处理 SSE 或疑似聊天接口
                    const isStream = ct.includes('event-stream') || ct.includes('stream');
                    const isChat   = u.includes('chat') || u.includes('completion')
                                  || u.includes('message') || u.includes('samantha');
                    if (!isStream && !isChat) return resp;

                    const clone = resp.clone();
                    (async () => {
                        try {
                            const reader  = clone.body.getReader();
                            const decoder = new TextDecoder();
                            let   raw     = '';
                            while (true) {
                                const { done, value } = await reader.read();
                                if (done) break;
                                raw += decoder.decode(value, { stream: true });
                            }

                            // 解析 SSE：尝试多种格式
                            let text = '';
                            const lines = raw.split('\\n');
                            
                            // 安全提取字符串值的工具函数
                            function safeStr(v) {
                                if (typeof v === 'string') return v;
                                if (v && typeof v === 'object') {
                                    // 豆包格式: content_block[].content.text_block.text
                                    if (Array.isArray(v)) {
                                        return v.map(item => {
                                            if (typeof item === 'string') return item;
                                            const c = item && item.content;
                                            const tb = c && c.text_block;
                                            if (tb && typeof tb.text === 'string') return tb.text;
                                            if (typeof c === 'string') return c;
                                            return '';
                                        }).filter(Boolean).join('\\n');
                                    }
                                    if (v.text && typeof v.text === 'string') return v.text;
                                    if (v.content && typeof v.content === 'string') return v.content;
                                    // text_block 结构
                                    if (v.text_block && typeof v.text_block.text === 'string') return v.text_block.text;
                                    // content_block 数组
                                    if (v.content_block && Array.isArray(v.content_block)) return safeStr(v.content_block);
                                }
                                return '';
                            }
                            
                            // 检查是否是 SSE 格式
                            const isSSE = lines.some(l => l.trim().startsWith('data:'));
                            
                            if (isSSE) {
                                for (const line of lines) {
                                    const s = line.trim();
                                    if (!s.startsWith('data:')) continue;
                                    const d = s.slice(5).trim();
                                    if (!d || d === '[DONE]') continue;
                                    try {
                                        const obj = JSON.parse(d);
                                        // OpenAI 兼容格式
                                        for (const c of (obj.choices || [])) {
                                            const delta = c.delta || c.message || {};
                                            text += safeStr(delta.content);
                                            text += safeStr(delta.reasoning_content);
                                        }
                                        // 直接字段
                                        if (!text) text += safeStr(obj.text);
                                        if (!text) text += safeStr(obj.content);
                                        // 嵌套结构
                                        if (!text && obj.data) {
                                            text += safeStr(obj.data);
                                        }
                                        // 豆包特有: event_data.content_block
                                        if (!text && obj.event_data) {
                                            text += safeStr(obj.event_data);
                                        }
                                    } catch(e) {
                                        // 非 JSON，跳过
                                    }
                                }
                            } else {
                                // 尝试解析为普通 JSON
                                try {
                                    const obj = JSON.parse(raw);
                                    text = safeStr(obj.content) || safeStr(obj.text) 
                                        || safeStr(obj.message) || safeStr(obj.data)
                                        || safeStr(obj.event_data) || '';
                                } catch(e) {
                                    // 不是 JSON，直接使用原始文本
                                    if (raw.length > 20 && !raw.includes('[object Object]')) text = raw;
                                }
                            }

                            if (text.trim().length > 10) {
                                window.__doubao_captured_reply = text.trim();
                            }
                        } catch(e) {
                            window.__doubao_captured_reply = '[解析错误: ' + e.message + ']';
                        }
                    })();
                    return resp;
                };
            })();
        """)

        self._page = await self._context.new_page()
        log.info("浏览器启动完成")

    async def goto_doubao(self) -> None:
        """打开豆包页面"""
        url = self.doubao_config.url
        log.info(f"打开豆包: {url}")
        await self.page.goto(url, wait_until="domcontentloaded",
                             timeout=self.doubao_config.page_load_timeout * 1000)
        log.info("豆包页面加载完成")

    async def save_state(self, path: str = None) -> None:
        """保存浏览器状态（cookies 等）"""
        path = path or self.config.state_file
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        storage_state = await self.context.storage_state()
        with open(path, "w", encoding="utf-8") as f:
            json.dump(storage_state, f, ensure_ascii=False, indent=2)
        log.info(f"浏览器状态已保存: {path}")

    async def load_state(self, path: str = None) -> None:
        """加载浏览器状态到当前上下文"""
        path = path or self.config.state_file
        state_path = Path(path)
        if not state_path.exists():
            log.warning(f"状态文件不存在: {path}")
            return

        log.info(f"加载浏览器状态: {path}")
        await self.context.add_cookies(
            json.loads(state_path.read_text(encoding="utf-8")).get("cookies", [])
        )

    async def screenshot(self, path: str = None) -> bytes:
        """截图"""
        screenshot_bytes = await self.page.screenshot(
            path=path,
            full_page=False,
        )
        if path:
            log.debug(f"截图已保存: {path}")
        return screenshot_bytes

    async def stop(self) -> None:
        """关闭浏览器"""
        if self._context:
            try:
                await self.save_state()
            except Exception as e:
                log.warning(f"保存状态失败: {e}")

        if self._browser:
            await self._browser.close()
        if self._playwright:
            await self._playwright.stop()

        self._page = None
        self._context = None
        self._browser = None
        self._playwright = None
        log.info("浏览器已关闭")

    async def __aenter__(self):
        await self.start()
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb):
        await self.stop()

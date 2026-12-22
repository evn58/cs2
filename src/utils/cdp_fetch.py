"""Fetch protected HTML pages through headful Chrome CDP to bypass Cloudflare.

``curl_cffi`` can impersonate up to ``chrome152``, but the installed Chrome that
solves HLTV's managed challenge is ``chrome158``. Cloudflare binds the
``cf_clearance`` cookie to the solving browser's TLS/HTTP2 fingerprint, so the
cookie acquired in real Chrome cannot be replayed by ``curl_cffi`` — it keeps
receiving HTTP 403 on protected pages. Fetching the rendered DOM directly out of
the browser sidesteps the fingerprint mismatch entirely.
"""

import asyncio
import json
import logging
import time
from pathlib import Path
from typing import Optional

import websockets

from src.utils.cache import DiskCache
from src.utils.chrome import start_chrome, stop_chrome, wait_for_cdp_endpoint

logger = logging.getLogger(__name__)

CDP_PORT = 9224
CDP_PROFILE_NAME = "chrome_cs2_fetch"

CHALLENGE_MARKERS = (
    "just a moment",
    "cf-turnstile",
    "challenges.cloudflare.com",
    "enable javascript and cookies to continue",
    "attention required! | cloudflare",
    "access denied",
)


def _state_expression() -> str:
    return """(() => {
        const text = document.body ? document.body.innerText : '';
        return {
            title: document.title,
            url: location.href,
            readyState: document.readyState,
            text: text.slice(0, 8000),
            hasContent: Boolean(document.body && text.trim().length > 100)
        };
    })()"""


def _is_rendered(state: dict) -> bool:
    """A page counts as rendered when it is complete, has body text, and no challenge."""
    if state.get("readyState") != "complete" or not state.get("hasContent"):
        return False
    title = str(state.get("title", ""))
    if not title.strip():
        return False
    combined = f"{title}\n{state.get('text', '')}".lower()
    return not any(marker in combined for marker in CHALLENGE_MARKERS)


async def _navigate_and_fetch_html(
    ws_url: str, url: str, referer: Optional[str], timeout: float
) -> str:
    async with websockets.connect(ws_url, max_size=None) as ws:
        counter = 0

        async def call(
            method: str, params: Optional[dict] = None, sid: Optional[str] = None
        ) -> dict:
            nonlocal counter
            counter += 1
            mid = counter
            msg = {"id": mid, "method": method}
            if params:
                msg["params"] = params
            if sid:
                msg["sessionId"] = sid
            await ws.send(json.dumps(msg))
            while True:
                m = json.loads(await ws.recv())
                if m.get("id") == mid:
                    return m

        targets_res = await call("Target.getTargets")
        pages = [
            t
            for t in targets_res.get("result", {}).get("targetInfos", [])
            if t.get("type") == "page"
        ]
        if not pages:
            await call("Target.createTarget", {"url": "about:blank"})
            targets_res = await call("Target.getTargets")
            pages = [
                t
                for t in targets_res.get("result", {}).get("targetInfos", [])
                if t.get("type") == "page"
            ]
        page = pages[0]
        attach_res = await call(
            "Target.attachToTarget", {"targetId": page["targetId"], "flatten": True}
        )
        sid = attach_res["result"]["sessionId"]

        await call("Page.enable", {}, sid)

        navigate_params = {"url": url}
        if referer:
            navigate_params["referrer"] = referer
        logger.info("Browser fetching page: %s", url)
        await call("Page.navigate", navigate_params, sid)

        title = "loading"
        deadline = time.time() + timeout
        while time.time() < deadline:
            state_res = await call(
                "Runtime.evaluate",
                {"expression": _state_expression(), "returnByValue": True},
                sid,
            )
            state = state_res.get("result", {}).get("result", {}).get("value", {}) or {}
            title = str(state.get("title", ""))
            if _is_rendered(state):
                logger.info("Page rendered (title: %s). Extracting DOM...", title)
                html_res = await call(
                    "Runtime.evaluate",
                    {
                        "expression": "document.documentElement.outerHTML",
                        "returnByValue": True,
                    },
                    sid,
                )
                html = html_res.get("result", {}).get("result", {}).get("value")
                if isinstance(html, str) and len(html) > 1000:
                    return html
                logger.warning("Rendered page but outerHTML came back empty; retrying...")
            else:
                logger.info(
                    "Waiting for Cloudflare clearance... (Current title: %s)",
                    title or "loading",
                )
            await asyncio.sleep(1)

        raise RuntimeError(
            f"Timed out waiting for rendered HTML of {url} (last title: {title or 'loading'})"
        )


def fetch_page_html(
    url: str,
    cache_path: Optional[Path] = None,
    referer: Optional[str] = None,
    timeout: float = 180.0,
) -> str:
    """Return the rendered HTML of ``url`` via headful Chrome.

    When ``cache_path`` is provided the result is written to the disk cache, so
    later runs hit the cache instead of launching Chrome again.
    """
    if cache_path and DiskCache.exists(cache_path):
        cached = DiskCache.read(cache_path)
        if cached:
            logger.info("Cache hit in CDP fetch: loaded from %s", cache_path.name)
            return cached

    proc = start_chrome(CDP_PORT, CDP_PROFILE_NAME)
    try:
        ver = wait_for_cdp_endpoint(CDP_PORT, timeout=60.0)
        if not ver:
            raise RuntimeError("Timed out waiting for Chrome CDP endpoint.")
        html = asyncio.run(
            _navigate_and_fetch_html(ver["webSocketDebuggerUrl"], url, referer, timeout)
        )
        if cache_path:
            DiskCache.write(cache_path, html)
        return html
    finally:
        stop_chrome(proc)

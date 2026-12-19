"""Automated session acquisition for HLTV using Chrome CDP."""
import asyncio
import json
import logging
import time
from typing import Any, Dict, Optional
from urllib.parse import urlparse

import websockets

from src.config import CACHE_DIR, HLTV_SESSION_TARGET_URL, setup_logging
from src.utils.chrome import start_chrome, stop_chrome, wait_for_cdp_endpoint

logger = logging.getLogger(__name__)
SESSION_FILE = CACHE_DIR / "session_cookies.json"
CHALLENGE_MARKERS = (
    "just a moment",
    "cf-turnstile",
    "challenges.cloudflare.com",
    "enable javascript and cookies to continue",
    "attention required! | cloudflare",
    "access denied",
)


def _required_selector(url: str) -> Optional[str]:
    """Return a selector proving that a protected page rendered real content."""
    path = urlparse(url).path
    if path == "/stats/events":
        return "table td.name-col a[href*='event=']"
    if path == "/events":
        # Event cards link to /events/{id}/...; proves the real events page rendered.
        return "a[href*='/events/']"
    return None


def _attached_session_id(response: Dict[str, Any]) -> str:
    """Extract a flattened target session from the standard CDP response."""
    session_id = response.get("result", {}).get("sessionId")
    if not isinstance(session_id, str) or not session_id:
        raise RuntimeError("CDP Target.attachToTarget returned no result.sessionId.")
    return session_id


def _page_is_verified(
    page_state: Dict[str, Any], cookies: Dict[str, str], target_url: str
) -> bool:
    """Check browser-rendered content rather than trusting cf_clearance alone."""
    if "cf_clearance" not in cookies:
        return False
    if page_state.get("readyState") != "complete" or not page_state.get("hasContent"):
        return False

    title = str(page_state.get("title", ""))
    page_text = f"{title}\n{page_state.get('text', '')}".lower()
    if not title.strip() or any(marker in page_text for marker in CHALLENGE_MARKERS):
        return False

    if _required_selector(target_url) and not page_state.get("hasRequiredContent"):
        return False
    return True


def load_saved_session() -> Optional[Dict[str, Any]]:
    """Load previously saved cookies and User-Agent if available."""
    if SESSION_FILE.exists():
        try:
            data = json.loads(SESSION_FILE.read_text(encoding="utf-8"))
            if "cookies" in data and "user_agent" in data:
                if "cf_clearance" in data["cookies"]:
                    return data
        except Exception as e:
            logger.warning("Failed to load existing session file: %s", e)
    return None


def acquire_cf_session(
    timeout: int = 90, target_url: str = HLTV_SESSION_TARGET_URL
) -> Dict[str, Any]:
    """Launch Chrome, solve Cloudflare, and verify the requested page itself."""
    logger.info("Launching Chrome via CDP to acquire Cloudflare clearance for %s...", target_url)
    port = 9222

    proc = start_chrome(port, "chrome_cs2_session")
    try:
        ver_data = wait_for_cdp_endpoint(port, timeout)
        if not ver_data:
            raise RuntimeError("Timed out waiting for Chrome CDP endpoint.")

        ua = ver_data["User-Agent"]
        browser_ws = ver_data["webSocketDebuggerUrl"]

        async def _fetch_cookies() -> Dict[str, Any]:
            async with websockets.connect(browser_ws, max_size=16 * 1024 * 1024) as ws:
                async def call(
                    message_id: int,
                    method: str,
                    params: Optional[dict] = None,
                    session_id: Optional[str] = None,
                ) -> Dict[str, Any]:
                    message: Dict[str, Any] = {"id": message_id, "method": method}
                    if params is not None:
                        message["params"] = params
                    if session_id:
                        message["sessionId"] = session_id
                    await ws.send(json.dumps(message))
                    while True:
                        response = json.loads(await ws.recv())
                        if response.get("id") != message_id:
                            continue
                        if "error" in response:
                            detail = response["error"].get("message", "unknown CDP error")
                            raise RuntimeError(f"CDP {method} failed: {detail}")
                        return response

                res = await call(1, "Target.getTargets")
                targets = res.get("result", {}).get("targetInfos", [])
                page_targets = [t for t in targets if t["type"] == "page"]
                if not page_targets:
                    raise RuntimeError("Chrome CDP did not expose a page target.")

                attach_res = await call(
                    2,
                    "Target.attachToTarget",
                    {"targetId": page_targets[0]["targetId"], "flatten": True},
                )
                session_id = _attached_session_id(attach_res)

                # Network domain commands require a page target session in Chrome 158.
                await call(3, "Network.enable", session_id=session_id)
                await call(4, "Network.clearBrowserCookies", session_id=session_id)
                await call(5, "Page.enable", session_id=session_id)

                logger.info(
                    "Chrome is opening %s. Please complete any verification check if prompted...",
                    target_url,
                )
                await call(6, "Page.navigate", {"url": target_url}, session_id)

                required_selector = json.dumps(_required_selector(target_url))
                expression = f"""(() => {{
                    const selector = {required_selector};
                    const text = document.body ? document.body.innerText : '';
                    return {{
                        title: document.title,
                        url: location.href,
                        readyState: document.readyState,
                        text: text.slice(0, 8000),
                        hasContent: Boolean(document.body && text.trim().length > 100),
                        hasRequiredContent: selector
                            ? Boolean(document.querySelector(selector))
                            : true
                    }};
                }})()"""
                page_title = "loading"

                for step in range(timeout * 2):
                    state_res = await call(
                        100 + step,
                        "Runtime.evaluate",
                        {"expression": expression, "returnByValue": True},
                        session_id,
                    )
                    page_state = (
                        state_res.get("result", {}).get("result", {}).get("value", {}) or {}
                    )
                    cookies_res = await call(1000 + step, "Storage.getCookies")
                    cookie_list = cookies_res.get("result", {}).get("cookies", [])
                    cookies = {c["name"]: c["value"] for c in cookie_list}
                    page_title = str(page_state.get("title", ""))

                    if _page_is_verified(page_state, cookies, target_url):
                        logger.info(
                            "[SUCCESS] Verified Cloudflare session on %s (Title: %s)",
                            page_state.get("url", target_url),
                            page_title,
                        )
                        return {
                            "cookies": cookies,
                            "cookie_metadata": cookie_list,
                            "validated_url": page_state.get("url", target_url),
                        }

                    if step % 10 == 0:
                        logger.info(
                            "Waiting for Cloudflare clearance... (Current title: %s)",
                            page_title or "loading",
                        )
                    await asyncio.sleep(0.5)

                raise RuntimeError(
                    f"Timed out waiting for verified HLTV content at {target_url} "
                    f"(last title: {page_title or 'loading'})."
                )

        browser_data = asyncio.run(_fetch_cookies())
        session_data = {"user_agent": ua, "acquired_at": time.time(), **browser_data}
        SESSION_FILE.write_text(json.dumps(session_data, indent=2), encoding="utf-8")
        logger.info(
            "Saved verified session to %s (cookies: %d, validated URL: %s)",
            SESSION_FILE,
            len(session_data["cookies"]),
            session_data["validated_url"],
        )
        return session_data

    finally:
        stop_chrome(proc)


def get_or_create_session(
    force: bool = False, target_url: str = HLTV_SESSION_TARGET_URL
) -> Dict[str, Any]:
    """Return a saved session or acquire one verified against ``target_url``."""
    if not force:
        saved = load_saved_session()
        if saved:
            logger.info("Reusing existing session from %s", SESSION_FILE)
            return saved

    return acquire_cf_session(target_url=target_url)


if __name__ == "__main__":
    setup_logging()
    get_or_create_session(force=True)

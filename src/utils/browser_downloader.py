"""Download files through headful Chrome CDP to bypass Cloudflare managed challenges.

HLTV demo archives are served from ``r2-demos.hltv.org`` behind a Cloudflare
managed challenge that cannot be solved by curl/curl_cffi (requires JS). A real
Chrome browser, driven over the DevTools Protocol, passes the challenge
automatically and downloads the file.
"""
import asyncio
import json
import logging
import os
import time
from pathlib import Path
from typing import List, Optional

import websockets

from src.utils.chrome import start_chrome, stop_chrome, wait_for_cdp_endpoint

logger = logging.getLogger(__name__)

CDP_PORT = 9223


def _find_new_files(download_dir: Path, before: List[str]) -> List[Path]:
    """Return new, non-partial files that appeared in download_dir."""
    out: List[Path] = []
    for name in os.listdir(download_dir):
        if name in before:
            continue
        if name.endswith(".crdownload"):
            continue
        p = download_dir / name
        if p.exists() and p.stat().st_size > 0:
            out.append(p)
    return out


async def _await_file_ready(candidate: Path, upto_seconds: float = 15.0) -> bool:
    """Wait until ``candidate`` exists, is non-empty, and its size stops changing."""
    deadline = time.time() + upto_seconds
    last_size = -1
    stable_since = time.time()
    while time.time() < deadline:
        try:
            cur = candidate.stat().st_size
        except FileNotFoundError:
            await asyncio.sleep(0.5)
            continue
        if cur == 0:
            await asyncio.sleep(0.5)
            continue
        if cur != last_size:
            last_size = cur
            stable_since = time.time()
        elif time.time() - stable_since >= 2.0:
            return True
        await asyncio.sleep(0.5)
    try:
        return candidate.exists() and candidate.stat().st_size > 0
    except FileNotFoundError:
        return False


async def _resolve_downloaded_file(
    download_dir: Path, before: List[str], suggested_name: Optional[str]
) -> Optional[Path]:
    """Locate the finished download by Chrome's reported name, then by directory scan."""
    if suggested_name:
        candidate = download_dir / suggested_name
        if await _await_file_ready(candidate):
            return candidate

    found = _find_new_files(download_dir, before)
    if found:
        return found[0]

    # CIFS/SMB mounts can lag on the .crdownload -> .rar rename; poll a little longer.
    for _ in range(20):
        await asyncio.sleep(0.5)
        found = _find_new_files(download_dir, before)
        if found:
            return found[0]
    return None


async def _navigate_and_download(
    ws_url: str,
    url: str,
    download_dir: Path,
    before: List[str],
    timeout: float,
) -> Path:
    """Drive Chrome to ``url`` and return the downloaded file via CDP download events."""
    async with websockets.connect(ws_url, max_size=None) as ws:
        counter = 0
        suggested_name: Optional[str] = None
        completed = asyncio.Event()

        def handle_event(m: dict) -> None:
            nonlocal suggested_name
            method = m.get("method")
            params = m.get("params") or {}
            if method == "Browser.downloadWillBegin":
                suggested_name = params.get("suggestedFilename")
            elif method == "Browser.downloadProgress":
                if params.get("state") == "completed":
                    completed.set()

        async def call(method: str, params: Optional[dict] = None, sid: Optional[str] = None):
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
                handle_event(m)
                if m.get("id") == mid:
                    return m

        await call(
            "Browser.setDownloadBehavior",
            {"behavior": "allow", "downloadPath": str(download_dir), "eventsEnabled": True},
        )

        targets_res = await call("Target.getTargets")
        pages = [
            t for t in targets_res.get("result", {}).get("targetInfos", [])
            if t["type"] == "page"
        ]
        if not pages:
            await call("Target.createTarget", {"url": "about:blank"})
            targets_res = await call("Target.getTargets")
            pages = [
                t for t in targets_res.get("result", {}).get("targetInfos", [])
                if t["type"] == "page"
            ]
        page = pages[0]
        attach_res = await call(
            "Target.attachToTarget", {"targetId": page["targetId"], "flatten": True}
        )
        sid = attach_res["result"]["sessionId"]

        await call("Page.enable", {}, sid)
        logger.info("Browser downloading: %s", url)
        await call("Page.navigate", {"url": url}, sid)

        deadline = time.time() + timeout
        while not completed.is_set():
            remaining = deadline - time.time()
            if remaining <= 0:
                break
            try:
                raw = await asyncio.wait_for(ws.recv(), timeout=remaining)
            except asyncio.TimeoutError:
                break
            handle_event(json.loads(raw))

        result = await _resolve_downloaded_file(download_dir, before, suggested_name)
        if result is not None:
            logger.info(
                "Browser download complete: %s (%.1f MB)",
                result.name,
                result.stat().st_size / (1024 * 1024),
            )
            return result

        raise RuntimeError(f"Timed out waiting for browser download of {url}")


def download_via_cdp(url: str, download_dir: Path, timeout: float = 1800.0) -> Path:
    """Download ``url`` via headful Chrome, solving any Cloudflare challenge.

    Returns the path to the downloaded file. Caller is responsible for moving
    or renaming it.
    """
    download_dir.mkdir(parents=True, exist_ok=True)
    before = os.listdir(download_dir)

    proc = start_chrome(CDP_PORT, "chrome_cs2_downloads")
    try:
        ver = wait_for_cdp_endpoint(CDP_PORT)
        if not ver:
            raise RuntimeError("Timed out waiting for Chrome CDP endpoint.")
        return asyncio.run(
            _navigate_and_download(ver["webSocketDebuggerUrl"], url, download_dir, before, timeout)
        )
    finally:
        stop_chrome(proc)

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
import subprocess
import time
import urllib.request
from pathlib import Path
from typing import List, Optional

import websockets

logger = logging.getLogger("cs2_pipeline.browser_downloader")

CHROME_BIN = "/usr/bin/google-chrome"
CDP_PORT = 9223
USER_DATA_DIR = "/tmp/chrome_cs2_downloads"


def _wait_for_cdp_endpoint(port: int, timeout: float = 60.0) -> Optional[dict]:
    """Poll Chrome's CDP endpoint until it is responsive."""
    start = time.time()
    while time.time() - start < timeout:
        try:
            resp = urllib.request.urlopen(f"http://127.0.0.1:{port}/json/version", timeout=1.0)
            return json.loads(resp.read().decode("utf-8"))
        except Exception:
            time.sleep(0.5)
    return None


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


async def _navigate_and_download(
    ws_url: str,
    url: str,
    download_dir: Path,
    before: List[str],
    timeout: float,
) -> Path:
    """Drive Chrome to navigate to ``url`` and wait for the resulting file."""
    async with websockets.connect(ws_url, max_size=None) as ws:
        counter = 0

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
        while time.time() < deadline:
            await asyncio.sleep(1)
            candidates = _find_new_files(download_dir, before)
            if not candidates:
                continue

            # Wait for the file size to stabilise (download fully flushed to disk).
            target = candidates[0]
            stable_since = time.time()
            last_size = target.stat().st_size
            while time.time() - stable_since < 3.0:
                await asyncio.sleep(0.5)
                try:
                    cur = target.stat().st_size
                except FileNotFoundError:
                    cur = -1
                if cur != last_size:
                    last_size = cur
                    stable_since = time.time()
            return target

        raise RuntimeError(f"Timed out waiting for browser download of {url}")


def download_via_cdp(url: str, download_dir: Path, timeout: float = 180.0) -> Path:
    """Download ``url`` via headful Chrome, solving any Cloudflare challenge.

    Returns the path to the downloaded file. Caller is responsible for moving
    or renaming it.
    """
    download_dir.mkdir(parents=True, exist_ok=True)
    before = os.listdir(download_dir)

    subprocess.run(
        ["pkill", "-f", f"remote-debugging-port={CDP_PORT}"], stderr=subprocess.DEVNULL
    )
    time.sleep(0.5)

    cmd = [
        CHROME_BIN,
        f"--remote-debugging-port={CDP_PORT}",
        f"--user-data-dir={USER_DATA_DIR}",
        "--no-first-run",
        "--no-default-browser-check",
        "about:blank",
    ]
    proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    try:
        ver = _wait_for_cdp_endpoint(CDP_PORT)
        if not ver:
            raise RuntimeError("Timed out waiting for Chrome CDP endpoint.")
        return asyncio.run(
            _navigate_and_download(ver["webSocketDebuggerUrl"], url, download_dir, before, timeout)
        )
    finally:
        subprocess.run(
            ["pkill", "-f", f"remote-debugging-port={CDP_PORT}"], stderr=subprocess.DEVNULL
        )
        try:
            proc.kill()
        except Exception:
            pass

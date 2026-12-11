"""Start, poll, and stop a Chrome instance with the DevTools (CDP) port open."""
import json
import subprocess
import time
import urllib.request
from typing import Optional

from src.config import CHROME_BIN, CHROME_PROFILE_ROOT


def start_chrome(port: int, profile_name: str) -> subprocess.Popen:
    """Launch Chrome with remote debugging on ``port`` and its own profile dir."""
    cmd = [
        CHROME_BIN,
        f"--remote-debugging-port={port}",
        f"--user-data-dir={CHROME_PROFILE_ROOT / profile_name}",
        "--no-first-run",
        "--no-default-browser-check",
        "about:blank",
    ]
    return subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def wait_for_cdp_endpoint(port: int, timeout: float = 60.0) -> Optional[dict]:
    """Poll Chrome's CDP endpoint until it answers; return its version info or None."""
    start = time.time()
    while time.time() - start < timeout:
        try:
            resp = urllib.request.urlopen(f"http://127.0.0.1:{port}/json/version", timeout=1.0)
            return json.loads(resp.read().decode("utf-8"))
        except OSError:
            time.sleep(0.5)
    return None


def stop_chrome(proc: subprocess.Popen) -> None:
    """Stop only the Chrome process we started."""
    proc.terminate()
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        proc.kill()

"""Configuration settings for CS2 demo pipeline."""
import logging
import os
import shutil
import sys
import tempfile
from pathlib import Path

# Base Paths
PROJECT_ROOT = Path(__file__).resolve().parent.parent


def setup_logging(level: int = logging.INFO) -> None:
    """Configure logging once. Call it from command-line entry points only."""
    logging.basicConfig(
        level=level,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        handlers=[logging.StreamHandler(sys.stdout)],
    )


def _load_env() -> None:
    """Load environment variables from .env.local (or .env) if present."""
    for filename in (".env.local", ".env"):
        env_path = PROJECT_ROOT / filename
        if not env_path.is_file():
            continue
        try:
            from dotenv import load_dotenv

            load_dotenv(dotenv_path=env_path)
        except ImportError:
            with open(env_path, "r", encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if not line or line.startswith("#") or "=" not in line:
                        continue
                    key, val = line.split("=", 1)
                    key = key.strip()
                    val = val.strip()
                    if (val.startswith('"') and val.endswith('"')) or (
                        val.startswith("'") and val.endswith("'")
                    ):
                        val = val[1:-1]
                    if key and key not in os.environ:
                        os.environ[key] = val


_load_env()

# Supabase Configuration (set in .env.local; there is no default project)
SUPABASE_URL = os.getenv("SUPABASE_URL") or os.getenv("NEXT_PUBLIC_SUPABASE_URL") or ""
SUPABASE_SERVICE_ROLE_KEY = (
    os.getenv("SUPABASE_SERVICE_ROLE_KEY") or os.getenv("SERVICE_ROLE_KEY") or ""
)

DATA_DIR = PROJECT_ROOT / "data"
CACHE_DIR = DATA_DIR / "cache"
EVENTS_CACHE_DIR = CACHE_DIR / "events"
MATCHES_CACHE_DIR = CACHE_DIR / "matches"
CATALOG_DIR = DATA_DIR / "catalog"
DATABASE_PATH = CATALOG_DIR / "cs2_pro_demos.sqlite"

# Large artifacts can live on a separate disk. Catalog, cache, and SQLite stay local.
STORAGE_DIR = Path(os.getenv("CS2_STORAGE_DIR", str(DATA_DIR))).expanduser().resolve()
ARCHIVES_DIR = STORAGE_DIR / "archives"
DEMOS_DIR = STORAGE_DIR / "demos"
LAKE_DIR = STORAGE_DIR / "lake"

# External tools. Override with env vars; empty string means "not installed".
# unrar (RARLAB) is preferred for RAR archives such as HLTV demos, since 7-Zip can
# falsely report a valid RAR as corrupt; 7-Zip and unar remain fallbacks.
UNRAR_PATH = os.getenv("UNRAR_PATH") or shutil.which("unrar") or ""
UNAR_PATH = os.getenv("UNAR_PATH") or shutil.which("unar") or ""
SEVEN_ZIP_PATH = os.getenv("SEVEN_ZIP_PATH") or shutil.which("7zz") or shutil.which("7z") or ""
LSAR_PATH = os.getenv("LSAR_PATH") or shutil.which("lsar") or ""
CHROME_BIN = (
    os.getenv("CHROME_BIN")
    or shutil.which("google-chrome")
    or shutil.which("chromium")
    or "/usr/bin/google-chrome"
)
CHROME_PROFILE_ROOT = Path(tempfile.gettempdir())

# Ensure directories exist
for path in (
    DATA_DIR,
    CACHE_DIR,
    EVENTS_CACHE_DIR,
    MATCHES_CACHE_DIR,
    CATALOG_DIR,
    STORAGE_DIR,
    ARCHIVES_DIR,
    DEMOS_DIR,
    LAKE_DIR,
):
    path.mkdir(parents=True, exist_ok=True)

# HLTV URLs
HLTV_BASE_URL = "https://www.hltv.org"
HLTV_MVP_EVENTS_URL = (
    # "https://www.hltv.org/stats/events"
    # "?csVersion=CS2&startDate=2023-01-01&endDate=2026-12-31&matchType=MvpEvents"
    
    # All events
    # https://www.hltv.org/stats/events?csVersion=CS2&startDate=2023-01-01&endDate=2026-12-31
    
    # LAN events only
    # https://www.hltv.org/stats/events?csVersion=CS2&startDate=2023-01-01&endDate=2026-12-31&matchType=Lan
    
    # Top 50 teams each team in amtch
    "https://www.hltv.org/stats/events"
    "?csVersion=CS2&startDate=2023-01-01&endDate=2026-12-31&rankingFilter=Top50"
)

# Page the Cloudflare cookie handshake opens to obtain cf_clearance. /stats/events is
# heavily protected; the lighter /events page usually passes automated Chrome more
# easily while still setting the same hltv.org cf_clearance cookie.
HLTV_SESSION_TARGET_URL = "https://www.hltv.org/events"

# Scraping & Caution Parameters
MIN_REQUEST_DELAY_SECONDS = 5.0
MAX_REQUEST_DELAY_SECONDS = 9.0
MAX_RETRIES = 3
INITIAL_BACKOFF_SECONDS = 45.0

# Closest Chrome TLS/HTTP2 profile available in curl_cffi 0.17.x.
BROWSER_IMPERSONATE = "chrome152"
DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/152.0.0.0 Safari/537.36"
)

# Request headers shared by all callers. Client hints are intentionally omitted:
# curl_cffi otherwise inserts hints for its impersonation profile, which can
# contradict the User-Agent captured from the actual Chrome CDP session.
DEFAULT_HEADERS = {
    "User-Agent": DEFAULT_USER_AGENT,
    "Accept": (
        "text/html,application/xhtml+xml,application/xml;q=0.9,"
        "image/avif,image/webp,image/apng,*/*;q=0.8,"
        "application/signed-exchange;v=b3;q=0.7"
    ),
    "Accept-Language": "en-US,en;q=0.9",
    "Sec-Fetch-Dest": "document",
    "Sec-Fetch-Mode": "navigate",
    "Sec-Fetch-Site": "same-origin",
    "Sec-Fetch-User": "?1",
    "Upgrade-Insecure-Requests": "1",
}

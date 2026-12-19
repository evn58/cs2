# CS2 Professional Match Demo Pipeline

An automated, ultra-defensive data pipeline for discovering, cataloging, downloading, extracting, and parsing Counter-Strike 2 (CS2) professional match demo files (`.dem`) and official HLTV statistics.

The pipeline is designed with Cloudflare resilience, zero-redundancy disk caching, circuit breaker protection, polite human-like jitter, high-performance feature extraction, and columnar Parquet lake partitioning. Peak disk usage is kept minimal through rolling worker processing.

---

## Dataset Overview & Milestones

- **Tournaments Ingested**: 65 / 65 concluded CS2 MVP tournaments (100% of all concluded MVP events from IEM Sydney 2023 through mid-2026).
- **Matches Ingested**: 1,787 matches parsed (out of 1,796 cataloged; 99.5% completion rate).
- **Map Partitions**: 4,321 map partitions under `data/lake/event_{id}/match_{id}/{map_name}/`.
- **Combat Kills**: 598,022 combat kills with 3D coordinates, 2D radar coordinates, trade latency attribution, and opening duel markers.
- **Damage Events**: 2,410,218 damage events.
- **Utility Detonations**: 1,915,181 grenade detonations (smokes, flashes, molotovs, HEs).
- **Rounds Tracked**: 89,836 rounds with freeze end/end tick, win reasons, and winning side.
- **Bomb Events**: 79,557 bomb plants, defusals, and explosions.
- **Official HLTV Stats**: 40,920 player map boxscores (ADR, KAST %, Rating 2.0 / 3.0, Round Swing %).
- **Parquet Data Lake Footprint**: ~472 MB compressed with Snappy (>99.8% compression ratio from >380 GB raw archives).

---

## Architecture

```mermaid
flowchart TD
    subgraph Discovery ["1. Discovery & Scraping"]
        A["HLTV MVP CS2 Events - 65 Tournaments"] -->|Cautious Probe| B["Events Harvester"]
        B -->|Paginated & Chronological| C["data/catalog/mvp_events.json"]
        C -->|Select Event ID| D["Match Crawler"]
        D -->|Parse Results| E["Match Pages"]
        E -->|Resolve GOTV Link| F["Demo Target Queue"]
        E -->|Extract Match Boxscores| S["Official HLTV Stats (Per Map)"]
    end

    subgraph Catalog ["2. State Management"]
        F --> G["SQLite Database - cs2_pro_demos.sqlite"]
        S --> G
    end

    subgraph Defense ["3. Cloudflare & Bot Mitigation"]
        H["Google Chrome CDP - One-time Handshake"] -->|cf_clearance token| I["Session Cache"]
        I --> J["curl_cffi Client - Chrome TLS/HTTP2 Impersonation"]
        J -->|5.0s - 9.0s Jitter| D
        J -->|Circuit Breaker - Instant Stop| K["Protected IP"]
    end

    subgraph Processing ["4. Ingestion & Analytics Engine"]
        G -->|Status: DISCOVERED| L["Streaming Downloader"]
        L --> M["data/archives/*.rar"]
        M -->|unar Unpack| N["data/demos/*.dem"]
        N -->|Verify Magic: PBDEMS2| O["Feature Extraction Engine - src/parser.py"]
        O -->|Snappy Columnar Lake| P["data/lake/event_{id}/match_{id}/{map}/*.parquet"]
    end
```

---

## Project Structure

```text
cs2/
|-- README.md
|-- requirements.txt
|-- pyproject.toml                # pytest and ruff settings
|-- .env.local.example            # Template for the Supabase credentials
|-- explore.py                    # Fast interactive Polars query tool for data lake analytics
|-- data/
|   |-- archives/                 # Downloaded .rar archives (temporary or archived)
|   |-- cache/
|   |   |-- events/               # Raw HTML cache for event results pages
|   |   |-- matches/              # Raw HTML cache for individual match pages
|   |   `-- session_cookies.json  # Stored cf_clearance and browser fingerprint
|   |-- catalog/
|   |   |-- mvp_events.json       # All 73 CS2 MVP events catalog (chronological order)
|   |   `-- cs2_pro_demos.sqlite  # SQLite database tracking events, matches, stats, and demos
|   |-- demos/                    # Extracted CS2 .dem files organized by event/match
|   `-- lake/                     # Snappy-compressed columnar Parquet tables (partitioned)
|-- scripts/
|   |-- extract_radar_full.py     # Match-filterable radar export for the portfolio site
|   |-- extract_radar_events.py   # Radar export for a fixed list of featured players
|   `-- player_profiles.json      # Team, role, and country of the featured players
|-- supabase/migrations/          # PostgreSQL schema for the Supabase upload
|-- tests/                        # Unit tests (one file per module)
`-- src/
    |-- config.py                 # Paths, rate limits, tool paths, browser headers, setup_logging()
    |-- db.py                     # SQLite WAL mode connection, schema, and upsert helpers
    |-- downloader.py             # Streaming downloader, unar extractor, and CS2 header checker
    |-- match_sides.py            # Detects which side (T/CT) each player started on
    |-- models.py                 # Data model: MVPEvent
    |-- parser.py                 # Source 2 feature extraction engine (kills, damage, utility, bomb, rounds)
    |-- pipeline.py               # Rolling worker pipeline orchestrator
    |-- radar.py                  # Per-map radar calibration and world-to-radar coordinates
    |-- tournament_runner.py      # Resilient batch tournament runner with auto-checkpointing
    |-- upload_supabase.py        # Uploads the SQLite catalog to Supabase
    |-- utils/
    |   |-- browser_downloader.py # Downloads demo archives through headful Chrome (CDP)
    |   |-- cache.py              # DiskCache (ensures 0 redundant network calls)
    |   |-- chrome.py             # Starts, polls, and stops Chrome with a CDP port
    |   |-- client.py             # StealthHLTVClient with TLS impersonation & circuit breaker
    |   `-- session_manager.py    # Automated Chrome CDP Cloudflare clearance solver
    `-- scraper/
        |-- harvest_events.py     # Discovers and paginates all CS2 MVP events
        |-- harvest_matches.py    # Crawls event matches, resolves GOTV links, extracts stats
        |-- harvest_stats.py      # Parses official HLTV player boxscores and map results
        `-- sync_live_events.py   # Incremental syncer for newly concluded events and live matches
```

Run every command from the repository root with `python -m` (for example `python -m src.pipeline`). Running `python src/pipeline.py` does not work because the `src` package is not on the import path.

### Entry points

| Command | Purpose |
| :--- | :--- |
| `python -m src.scraper.harvest_events` | Discover all MVP events |
| `python -m src.scraper.harvest_matches --event ID` | Crawl matches, demo links, and stats of one event |
| `python -m src.downloader --demo ID` | Download and unpack one demo |
| `python -m src.pipeline` | Rolling worker (download, parse, clean up) |
| `python -m src.tournament_runner` | Batch runner over whole tournaments |
| `python -m src.scraper.sync_live_events` | Incremental sync of new events |
| `python -m src.upload_supabase` | Upload the catalog to Supabase |
| `python -m scripts.extract_radar_full` | Export radar data for the portfolio |
| `python explore.py` | Analytics on the Parquet lake |
| `python -m unittest discover -s tests -t .` | Run the tests |

### Configuration

Settings live in `src/config.py`. Machine-specific values come from environment variables or `.env.local` (see `.env.local.example`):

| Variable | Meaning | Default |
| :--- | :--- | :--- |
| `CS2_STORAGE_DIR` | Disk for `archives/`, `demos/`, and `lake/` | `data/` |
| `CHROME_BIN` | Chrome or Chromium binary | `google-chrome` or `chromium` from `PATH` |
| `UNAR_PATH`, `SEVEN_ZIP_PATH` | RAR extractors (`unar` is preferred, `7zz` is the fallback) | found on `PATH` |
| `SUPABASE_URL`, `SUPABASE_SERVICE_ROLE_KEY` | Required only for `src.upload_supabase` | none |


---

## Anti-Bot and Cloudflare Defenses

HLTV guards its match pages and demo downloads behind Cloudflare bot management. This pipeline implements a 4-layer defense:

1. **Automated CDP Clearance (`session_manager.py`)**:
   - Uses your installed Google Chrome via Chrome DevTools Protocol (CDP) to clear Cloudflare's interactive Turnstile challenge once.
   - Opens the actual protected target URL and verifies its rendered content before saving the session.
   - Extracts the resulting `cf_clearance` cookie and matching `User-Agent`, persisting them to disk.

2. **TLS and HTTP/2 Impersonation (`curl_cffi`)**:
   - Subsequent requests use the closest supported real desktop Chrome profile (`chrome152`).
   - Explicit request headers prevent `curl_cffi` from adding client hints that contradict the captured Chrome `User-Agent`.

3. **Circuit Breaker**:
   - Every incoming response is checked for Cloudflare challenge markers (`"Just a moment..."`, Turnstile tokens, or 403 status).
   - If detected, the client immediately halts execution rather than spamming requests, protecting your IP address from blocks.

4. **Polite Pacing and Disk-First Caching**:
   - Enforces a randomized 5.0s to 9.0s delay between consecutive requests.
   - Every fetched HTML page is permanently cached locally. If you re-run or inspect matches, it reads from disk with 0 HTTP requests.

---

## Getting Started

### Portfolio radar export

After parsing new demos, rebuild the portfolio heatmap data with:

```bash
python -m scripts.extract_radar_full
```

The script reads `data/lake/**/kills.parquet` and the local SQLite match catalog. It writes a compact manifest and one gzip JSON file per Steam ID to `../portfolio/public/data/cs2/radar/`. Each event retains its match ID, so the portfolio can show all matches or filter to one match. Only kills with valid player IDs and usable attacker and victim radar positions can be plotted. The export is static; run it again after ingesting more demos, then redeploy the portfolio.

### 1. Environment Setup

The project uses the `cs2` conda environment:

```bash
conda activate cs2
```

Required packages:

- `curl_cffi` (TLS/HTTP2 impersonation)
- `beautifulsoup4` (HTML parsing)
- `websockets` (CDP communication)
- `demoparser2` (CS2 Source 2 demo parsing)
- `polars` and `pandas` (data frames and Parquet generation)
- `python-dotenv` (loads `.env.local`)

Install them with `pip install -r requirements.txt`. Extracting `.rar` archives also needs the `unar` or `7zz` command-line tool.

### 2. Harvest MVP CS2 Events

Scrapes all tier-1 CS2 events from HLTV (starting with the inaugural CS2 event, IEM Sydney 2023):

```bash
python -m src.scraper.harvest_events
```

Outputs:

- [`data/catalog/mvp_events.json`](data/catalog/mvp_events.json) (73 events, 4,092+ maps)
- Populates the `events` table in the SQLite database.

### 3. Harvest Matches, Demo Targets, and HLTV Stats

To crawl all completed matches, resolve demo download links, and catalog official player scoreboard statistics:

```bash
# Example: Harvest all 29 matches for IEM Sydney 2023 (Event 6865)
python -m src.scraper.harvest_matches --event 6865

# Or limit to the first 5 matches for quick testing:
python -m src.scraper.harvest_matches --event 6865 --max-matches 5
```

Outputs:

- Populates `matches`, `demos`, `hltv_player_stats`, and `hltv_map_stats` tables in [`data/catalog/cs2_pro_demos.sqlite`](data/catalog/cs2_pro_demos.sqlite).
- HTML cached in `data/cache/matches/match_<id>.html`.
- Filters out aggregate "All maps" rows so that only granular map-by-map statistics are saved.

### 4. Download and Extract Demo Files

To stream-download and unpack demo files for any cataloged demo ID:

```bash
# Example: Download and extract Demo 82728 (Monte vs Complexity)
python -m src.downloader --demo 82728

# Optionally delete the raw .rar archive after extraction to save disk space:
python -m src.downloader --demo 82728 --delete-archive
```

Outputs:

- Streams the `.rar` archive into `data/archives/` using 2MB chunks.
- Decompresses via `unar` into `data/demos/<year>/<event>/match_<id>_<teams>/`.
- Validates the CS2 Source 2 magic header (`PBDEMS2\0`).
- Updates `status` to `EXTRACTED` in the SQLite database.

### 5. Parse Demos into Parquet Lake

To extract rich combat telemetry, trade kills, opening duels, utility events, and round states into columnar Parquet tables:

```python
from pathlib import Path
from src.parser import parse_demo_to_lake

demo_file = Path("data/demos/2023/IEM_Sydney_2023/match_2367128_Monte_vs_Complexity/monte-vs-complexity-anubis.dem")
results = parse_demo_to_lake(demo_file, match_id=2367128, event_id=6865)
print(results)
```

Outputs 5 Snappy-compressed tables under `data/lake/event_{event_id}/match_{match_id}/{map_name}/`:

- `rounds.parquet`: Round durations, winners (`T` or `CT`), win reasons (`target_bombed`, `bomb_defused`, `cts_win`, etc.).
- `kills.parquet`: 3D coordinates `(X, Y, Z)`, 2D normalized radar coordinates `[0.0, 1.0]`, pitch/yaw angles, weapon, hitgroup, headshot, wallbang, smoke status, opening duel flag (`is_first_kill`), and trade attribution (`is_trade_kill`, `traded_player_name`, `trade_ticks_delta`).
- `damage.parquet`: Per-impact damage, remaining HP/armor, attacker and victim coordinates.
- `utility.parquet`: Detonations for smokes, flashes, HE grenades, and molotovs with spatial coordinates.
- `bomb.parquet`: Bomb plant locations, defusals, and explosions.

### 6. Autonomous Rolling Worker Pipeline

The end-to-end rolling worker orchestrates automated downloads, unpacking, parsing, and garbage collection to process thousands of matches without exceeding host disk limits:

```bash
# Check queue status and host disk free space
python -m src.pipeline --status

# Preview next targets for an event without executing
python -m src.pipeline --event 6865 --dry-run --limit 5

# Process next 5 pending demos for IEM Sydney 2023
python -m src.pipeline --event 6865 --limit 5

# Process a specific demo ID
python -m src.pipeline --demo 82721

# Optional flags:
#   --keep-demos     Preserve extracted .dem files on disk
#   --keep-archives  Preserve downloaded .rar archives on disk
#   --force          Reprocess matches even if marked PARSED
```

**Worker Lifecycle per Match:**
1. Verifies host free disk space exceeds the 2.0 GB safety threshold.
2. Streams `.rar` archive directly from HLTV Cloudflare R2 storage.
3. Unpacks CS2 `.dem` files via `unar` and validates Source 2 magic header (`PBDEMS2\0`).
4. Extracts 5 Snappy Parquet tables into `data/lake/event_{id}/match_{id}/{map}/`.
5. Auto-purges temporary `.rar` and `.dem` files, keeping peak disk usage under 1.5 GB.
6. Updates SQLite `demos.status` to `PARSED`.
7. Applies polite pacing delay (5.0s - 9.0s jitter) before downloading the next match.

### 7. Tournament Batch Orchestrator (`src.tournament_runner`)

To orchestrate complete tournaments through harvesting, match crawling, demo resolution, and rolling ingestion with automated checkpointing and SQLite WAL concurrency:

```bash
# Ingest an entire tournament by Event ID
python -m src.tournament_runner --event 6865

# Limit a run to the first three chronological tournaments
python -m src.tournament_runner --all --limit-events 3

# Run all remaining pending tournaments across the entire catalog
python -m src.tournament_runner --all

# Keep every extracted .dem on a separate disk; delete .rar after extraction
CS2_STORAGE_DIR="/mnt/cs2-storage" python -m src.tournament_runner --all --keep-demos

# Optionally retain the downloaded .rar archives as well
CS2_STORAGE_DIR="/mnt/cs2-storage" python -m src.tournament_runner --all --keep-demos --keep-archives
```

`CS2_STORAGE_DIR` moves `archives/`, `demos/`, and `lake/` to the selected disk. The event catalog, HTML cache, and SQLite database remain under the project's `data/` directory. For a persistent setting, add the following line to `.env.local` instead of prefixing every command:

```bash
CS2_STORAGE_DIR=/mnt/cs2-storage
```

Use the same storage setting on subsequent runs. With `--keep-demos`, already parsed demos are processed again only when their retained `.dem` files are missing. Without retention flags, raw `.rar` and `.dem` files are purged after successful parsing.

#### Starting from a clean database

A clean start means removing the SQLite files and creating the tables again. `src.tournament_runner`, `src.pipeline`, and `src.scraper.sync_live_events` create missing tables on startup, but `src.scraper.harvest_events` does not: on an empty database it fails with `no such table: events`. Run `init_db()` explicitly first. Stop any running pipeline, then run from the repository root:

```bash
# 1. Delete the catalog database together with its WAL/SHM side files
rm -f data/catalog/cs2_pro_demos.sqlite data/catalog/cs2_pro_demos.sqlite-wal data/catalog/cs2_pro_demos.sqlite-shm

# 2. Create the empty database schema (safe to repeat: CREATE TABLE IF NOT EXISTS)
python -c "from src.db import init_db; init_db()"

# 3. Rebuild the event catalog (recreates mvp_events.json and the `events` table)
python -m src.scraper.harvest_events

# 4. Ingest all tournaments (matches, demo targets, HLTV stats, parsing)
python -m src.tournament_runner --all --keep-demos
```

To ingest a single tournament instead of the whole catalog, replace step 4 with `python -m src.tournament_runner --event 6865 --keep-demos`. Add `--keep-archives` to retain the `.rar` files as well. Without any retention flags, raw `.rar` and `.dem` files are deleted after parsing and only the Parquet lake remains.

The database always lives in `data/catalog/`, even when `CS2_STORAGE_DIR` points to another disk.

What a database-only reset keeps and what it costs:

| Kept on disk | Effect on the next run |
| :--- | :--- |
| `data/cache/` (HTML pages) | Event and match pages are read from the cache, so no HLTV requests are made for them |
| `archives/*.rar` | Archives are found by their file name and reused instead of downloaded again (`Archive already exists on disk`) |
| `demos/` (`.dem`) | Archives are unpacked again, then parsed again |
| `lake/` (Parquet) | Partitions `lake/event_<id>/match_<id>/<map>/` are overwritten with identical data |

The database forgets which demos were already parsed, so every demo is parsed again. Only the downloads are saved by the archive and HTML cache.

For a fully clean start, also delete the cached and generated data. This forces every page and demo to be downloaded again, so it is slow and sends many requests to HLTV:

```bash
# Default layout (CS2_STORAGE_DIR unset)
rm -rf data/cache data/archives data/demos data/lake

# With a separate storage disk
rm -rf data/cache "$CS2_STORAGE_DIR"/archives "$CS2_STORAGE_DIR"/demos "$CS2_STORAGE_DIR"/lake
```

Use the same `--keep-demos` / `--keep-archives` flags as before, otherwise the raw files are purged after parsing. Do not delete only part of the files (for example the `.sqlite` without its `-wal`), because a stale WAL file can be replayed into the new database.

To retry a single demo without a full reset, remove its `.rar` and set its status back to `DISCOVERED`. Demos with `FAILED` are not picked up automatically:

```bash
rm /path/to/archives/<event>_<match>_<demo>_*.rar
python - <<'PY'
from src.db import get_db
with get_db() as conn:
    conn.execute(
        "UPDATE demos SET status='DISCOVERED', archive_path=NULL, "
        "extracted_paths_json=NULL, error_message=NULL WHERE demo_id=?",
        (82852,),
    )
    conn.commit()
PY
```

### 8. Live Incremental Event Syncer (`src.scraper.sync_live_events`)

Continuously or incrementally queries HLTV to discover newly crowned championship events and detect map count increases while adhering to the concluded-only ingestion policy:

```bash
# One-shot check for newly concluded tournaments or map updates
python -m src.scraper.sync_live_events

# Run sync with automated end-to-end demo parsing for any new events
python -m src.scraper.sync_live_events --parse

# Continuous daemon mode polling HLTV every 30 minutes
python -m src.scraper.sync_live_events --watch --interval 1800 --parse
```

### 9. Interactive Analytics & Telemetry CLI (`explore.py`)

A high-speed interactive command-line tool built on Polars and PyArrow. Scans and aggregates across the entire 598,000+ kill dataset and 1.9M utility events in approximately 2 seconds:

```bash
# Run all telemetry summary benchmarks
python explore.py

# Query a specific metric view
python explore.py --kills          # Top kill leaders and headshot percentages
python explore.py --openers        # Opening duel conversion leaders by weapon
python explore.py --trades         # Trade kill reaction latency leaders
python explore.py --swing          # HLTV Round Swing % peak individual performances
python explore.py --utility        # Grenade detonation totals and map distributions
```

---

## Database Schema (`cs2_pro_demos.sqlite`)

### `events`

| Column | Type | Description |
| :--- | :--- | :--- |
| `event_id` | `INTEGER PRIMARY KEY` | HLTV Event ID (e.g. `6865`) |
| `name` | `TEXT` | Tournament name (e.g. `IEM Sydney 2023`) |
| `winner` | `TEXT` | Tournament winner (e.g. `FaZe`) |
| `maps_count` | `INTEGER` | Total maps played |
| `results_url` | `TEXT` | HLTV results URL |

### `matches`

| Column | Type | Description |
| :--- | :--- | :--- |
| `match_id` | `INTEGER PRIMARY KEY` | HLTV Match ID (e.g. `2367128`) |
| `event_id` | `INTEGER` | Foreign key to `events` |
| `team1` | `TEXT` | Team 1 name |
| `team2` | `TEXT` | Team 2 name |
| `score1` | `INTEGER` | Team 1 score |
| `score2` | `INTEGER` | Team 2 score |
| `format` | `TEXT` | Format (`bo1`, `bo3`, `bo5`) |
| `play_format` | `TEXT` | `LAN` or `Online` (NULL if unknown) |
| `stage` | `TEXT` | Stage/context text (e.g. `Group A upper bracket semi-final`) |
| `map_veto_json` | `TEXT` | JSON list of map veto/pick-ban steps |
| `url` | `TEXT` | Match page URL |
| `match_date` | `TEXT` | Match timestamp |

### `demos`

| Column | Type | Description |
| :--- | :--- | :--- |
| `demo_id` | `INTEGER PRIMARY KEY` | HLTV GOTV demo archive ID (e.g. `82728`) |
| `match_id` | `INTEGER UNIQUE` | Foreign key to `matches` |
| `download_url` | `TEXT` | Direct download URL (`https://www.hltv.org/download/demo/{id}`) |
| `maps_json` | `TEXT` | JSON list of maps played (e.g. `["anubis"]`) |
| `status` | `TEXT` | Queue status (`DISCOVERED`, `DOWNLOADING`, `DOWNLOADED`, `EXTRACTED`, `PARSED`, `FAILED`) |
| `archive_path` | `TEXT` | Local path to `.rar` archive |
| `extracted_paths_json` | `TEXT` | Local paths to extracted `.dem` files |

### `hltv_player_stats`

| Column | Type | Description |
| :--- | :--- | :--- |
| `match_id` | `INTEGER` | Foreign key to `matches` |
| `event_id` | `INTEGER` | HLTV Event ID |
| `map_name` | `TEXT` | Map name (e.g. `Anubis`, `Mirage`) |
| `team` | `TEXT` | Team name |
| `player_id` | `INTEGER` | HLTV Player ID |
| `player_nick` | `TEXT` | Player nickname |
| `kills` | `INTEGER` | Kills |
| `deaths` | `INTEGER` | Deaths |
| `plus_minus` | `INTEGER` | Kill/death differential |
| `adr` | `REAL` | Average Damage per Round |
| `kast_pct` | `REAL` | Percentage of rounds with Kill, Assist, Survived, or Traded |
| `rating` | `REAL` | HLTV Rating 2.0 / 3.0 |
| `round_swing` | `REAL` | HLTV Round Swing % (percentage of round win probability contributed) |

### `hltv_map_stats`

| Column | Type | Description |
| :--- | :--- | :--- |
| `match_id` | `INTEGER` | Foreign key to `matches` |
| `event_id` | `INTEGER` | HLTV Event ID |
| `map_name` | `TEXT` | Map name |
| `team1` | `TEXT` | Team 1 name |
| `team2` | `TEXT` | Team 2 name |
| `score1` | `INTEGER` | Team 1 score |
| `score2` | `INTEGER` | Team 2 score |
| `half_scores` | `TEXT` | Half-time score splits |

---

## CS2 Demo Format Note

> [!NOTE]
> All professional match demos downloaded through this pipeline are Counter-Strike 2 Source 2 replays.
>
> Extracted `.dem` files begin with the 8-byte magic header:
>
> ```text
> PBDEMS2\0  (Protobuf Demo Source 2)
> ```
>
> *(In contrast to legacy CS:GO demos which begin with `HL2DEMO\0`)*.

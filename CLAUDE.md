# Real Estate Agent — CLAUDE.md

## Project Purpose
Automated real estate listing agent: scrapes Yad2 + Madlan, scores listings with AI vision and text models, sends high-scoring results to Telegram.

---

## Pipeline (in order)
1. **Scrape** — `scraper/yad2.py`, `scraper/madlan.py` via Playwright MCP → list of `RawListing`
2. **Deduplicate** — `scraper/deduplicator.py`
3. **Text pre-filter** — `analysis/prefilter.py` → Claude CLI subprocess (skip junk/spam listings)
4. **Gallery fetch** — `scraper/yad2.py:fetch_listing_photos()` → navigate listing detail page, extract full photo gallery from `[data-testid*="gallery"]` (Yad2 only, up to 20 photos)
5. **Photo classify** — `vision/classifier.py` → Gemini CLI, model `gemini-3-flash-preview`
6. **Vision analyze** — `vision/analyzer.py` → Gemini CLI, model `gemini-3-flash-preview` (renovation + layout, two separate calls)
7. **Score synthesis** — `analysis/synthesizer.py` → Claude CLI subprocess → `ScoredListing`
8. **Notify** — `notifications/telegram.py` → Telegram Bot if score ≥ threshold

---

## Architecture

### Containers (Podman pod: `real-estate-agent-pod`)
| Container | Image | Port | Purpose |
|---|---|---|---|
| `agent` | `real-estate-agent:latest` | — | Main Python pipeline |
| `gemini-cli` | `real-estate-agent-gemini:latest` | 3100 | Gemini CLI MCP server (unused by agent — CLI runs inside agent container directly) |
| `playwright-mcp` | `real-estate-agent-playwright:latest` | 8931 | Playwright MCP SSE server |

### Key Design Decisions
- **Playwright**: Via `utils/playwright_mcp_client.py` → HTTP SSE to `localhost:8931`. No Python playwright lib.
- **Gemini**: Via `utils/gemini_mcp_client.py` → spawns `gemini` CLI subprocess inside `agent` container. Model: `gemini-3-flash-preview`. `~/.gemini` volume mount must be **read-write** (writable) so CLI can refresh OAuth tokens.
- **Claude**: Via `utils/claude_cli_client.py` → spawns `claude` CLI subprocess. Uses pre-authenticated `~/.claude` OAuth mount.
- **Images passed to Gemini**: embedded as `Image URL: <url>` text refs — Gemini CLI fetches them via `web_fetch` tool (`--yolo` flag auto-approves).
- **Gallery photos**: search results page has only 1 thumbnail per listing. Full gallery (7–20 photos) fetched from individual listing detail page AFTER prefilter passes.

---

## Key Files

| File | What it does |
|---|---|
| `main.py` | Scheduler + pipeline orchestrator |
| `models.py` | `RawListing`, `VisionAnalysis`, `ScoredListing` dataclasses |
| `config.yaml` | Search profiles, scoring weights, Telegram config |
| `.env` | Secrets (never commit) |
| `pod.yaml` | Podman pod definition (3 containers + volumes) |
| `scraper/yad2.py` | Yad2 scraper + `fetch_listing_photos()` for gallery |
| `scraper/madlan.py` | Madlan scraper |
| `utils/gemini_mcp_client.py` | `call_gemini(prompt, model, images)` — Gemini CLI subprocess |
| `utils/claude_cli_client.py` | `call_claude(prompt, system)` — Claude CLI subprocess |
| `utils/playwright_mcp_client.py` | `PlaywrightMCPSession` — SSE client for browser automation |
| `vision/classifier.py` | Room-type classification of photo URLs |
| `vision/analyzer.py` | Renovation quality + kitchen/light layout analysis |
| `analysis/prefilter.py` | Claude-based text filter (rejects spam/price=0 listings) |
| `analysis/synthesizer.py` | Claude-based weighted scoring + Telegram message generation |
| `cache/db.py` | SQLite `seen_listings` table — prevents duplicate sends |
| `data/listings.db` | SQLite DB (reset by deleting this file) |
| `data/agent.log` | Full pipeline log |
| `scripts/run.sh` | Build + start pod |
| `scripts/stop.sh` | Stop + remove pod |

---

## Models in Use
| Task | Model | File |
|---|---|---|
| Text pre-filter | `claude-sonnet-4-6` | `utils/claude_cli_client.py` |
| Score synthesis + Telegram message | `claude-sonnet-4-6` | `utils/claude_cli_client.py` |
| Photo classification | `gemini-3-flash-preview` | `vision/classifier.py` |
| Renovation analysis | `gemini-3-flash-preview` | `vision/analyzer.py` |
| Layout analysis | `gemini-3-flash-preview` | `vision/analyzer.py` |

---

## Commands
```bash
# Start pod (build + run)
bash scripts/run.sh

# Stop pod
bash scripts/stop.sh

# View live logs
podman logs -f real-estate-agent-pod-agent

# Reset seen-listings DB (forces all listings to be reprocessed)
rm data/listings.db

# Check pod status
podman pod ps

# Start Podman machine if connection refused
podman machine start
```

---

## Common Issues & Fixes

| Symptom | Cause | Fix |
|---|---|---|
| `connection refused` on pod start | Podman machine not running | `podman machine start` |
| Gemini `ModelNotFoundError` 404 | Wrong model name string | Check model name in `vision/classifier.py` and `vision/analyzer.py` |
| Gemini `429 No capacity` | Rate limit on model | Gemini will retry; or switch model |
| Gemini CLI hangs / timeout | `~/.gemini` mount is read-only, can't save refreshed OAuth token | Ensure `pod.yaml` agent container gemini-auth mount has NO `readOnly: true` |
| Photos not extracted | Gallery only on listing detail page, not search results | `fetch_listing_photos()` navigates to listing URL and queries `[data-testid*="gallery"]` |
| Telegram `Chat not found` | Group chat ID missing minus sign | Group IDs are negative: `-5247985844` |
| All listings score 6.3 | Gemini failing silently (defaults used) | Check logs for `ERROR vision.classifier` or `ERROR vision.analyzer` |
| Scheduler misses runs | Mac sleep / Podman VM suspended | Normal — scheduler catches up on next run |

---

## Volume Mounts (pod.yaml)
| Volume | Host path | Container path | Notes |
|---|---|---|---|
| `gemini-auth` | `~/.gemini` | `/root/.gemini` | **Must be writable** for token refresh |
| `claude-auth` | `~/.claude` | `/root/.claude` | Claude CLI OAuth credentials |
| `agent-data` | `./data` | `/app/data` | SQLite DB + logs (persists across restarts) |

---

## Scoring Weights (config.yaml)
```
renovation:      0.30
kitchen_layout:  0.20
price_per_sqm:   0.20
light_and_floor: 0.15
proximity:       0.15
threshold:       6.0  (listings above this are sent to Telegram)
```

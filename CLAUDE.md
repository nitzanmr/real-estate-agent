# Real Estate Agent — CLAUDE.md

## Project Purpose
Automated real estate listing agent: scrapes Yad2 + Madlan, scores listings with AI vision and text models, sends high-scoring results to Telegram.

See `README.md` for user-facing setup instructions.

---

## Pipeline (in order)
1. **Scrape** — `scraper/yad2.py`, `scraper/madlan.py` via Playwright MCP → list of `RawListing`
2. **Deduplicate** — `scraper/deduplicator.py`
3. **Detail fetch** — `scraper/yad2.py:fetch_listing_detail()` → full description + photo gallery (Yad2 only, up to 20 photos)
4. **Text pre-filter** — `analysis/prefilter.py` → `utils/llm_client.py` → Claude Code CLI or Copilot CLI (skip junk/spam listings)
5. **Photo classify** — `vision/classifier.py` → `utils/github_vision_client.py` → GitHub Models vision API (`VISION_MODEL`, default `gpt-4o-mini`)
6. **Vision analyze** — `vision/analyzer.py` → `utils/github_vision_client.py` → GitHub Models vision API — two calls: renovation quality + kitchen/layout
7. **Score synthesis** — `analysis/synthesizer.py` → `utils/llm_client.py` → Claude Code CLI or Copilot CLI → `ScoredListing`
8. **Notify** — `notifications/telegram.py` → Telegram Bot if score ≥ threshold

---

## Architecture

### Containers (Podman pod: `real-estate-agent-pod`)
| Container | Image | Port | Purpose |
|---|---|---|---|
| `agent` | `real-estate-agent:latest` | — | Main Python pipeline |
| `gemini-cli` | `real-estate-gemini-cli:latest` | 3100 | Gemini CLI MCP sidecar |
| `playwright-mcp` | `real-estate-playwright-mcp:latest` | 8931 | Playwright MCP SSE server |

### Key Design Decisions
- **Playwright**: Via `utils/playwright_mcp_client.py` → HTTP SSE to `localhost:8931`. No Python playwright lib.
- **Text LLM** (prefilter + scoring): `utils/llm_client.py` routes to `call_claude()` or `call_copilot()` based on `LLM_BACKEND` env var.
- **Claude CLI client** (`utils/claude_cli_client.py`): Spawns `claude` CLI subprocess. Uses `~/.claude` OAuth mount or `ANTHROPIC_API_KEY`.
- **Copilot CLI client** (`utils/copilot_client.py`): Spawns `copilot` CLI subprocess. Requires `GITHUB_TOKEN`.
- **Vision LLM** (photo classify + analyze): `utils/github_vision_client.py` → GitHub Models vision API at `https://models.inference.ai.azure.com`. Sends images as `image_url` content blocks. Requires `GITHUB_TOKEN`.
- **Gemini MCP client** (`utils/gemini_mcp_client.py`): HTTP client for the Gemini CLI MCP sidecar. Available for Gemini-based calls; has in-memory OAuth token refresh logic.
- **Gallery photos**: search results page has only 1 thumbnail per listing. Full gallery (up to 20 photos) fetched from listing detail page AFTER prefilter passes.

---

## Key Files

| File | What it does |
|---|---|
| `main.py` | Scheduler + pipeline orchestrator |
| `models.py` | `RawListing`, `VisionAnalysis`, `ScoredListing` dataclasses |
| `config.yaml` | Search profiles, scoring weights, Telegram config |
| `.env` | Secrets (never commit) |
| `.env.example` | Secrets template — commit this |
| `pod.yaml` | Podman pod definition (3 containers + volumes) |
| `scraper/yad2.py` | Yad2 scraper + `fetch_listing_detail()` for description + gallery |
| `scraper/madlan.py` | Madlan scraper |
| `utils/llm_client.py` | `call_llm()` — routes to claude or copilot based on `LLM_BACKEND` |
| `utils/claude_cli_client.py` | `call_claude()` — Claude Code CLI subprocess |
| `utils/copilot_client.py` | `call_copilot()` — GitHub Copilot CLI subprocess |
| `utils/github_vision_client.py` | `call_github_vision()` — GitHub Models vision API (photo tasks) |
| `utils/gemini_mcp_client.py` | `call_gemini()` — Gemini MCP sidecar HTTP client |
| `utils/playwright_mcp_client.py` | `PlaywrightMCPSession` — SSE client for browser automation |
| `utils/config_loader.py` | Loads `config.yaml` with `${VAR:-default}` env interpolation |
| `vision/classifier.py` | Room-type classification via `call_github_vision` |
| `vision/analyzer.py` | Renovation quality + kitchen/light layout via `call_github_vision` |
| `analysis/prefilter.py` | Text pre-filter via `call_llm` (rejects spam/price=0 listings) |
| `analysis/synthesizer.py` | Weighted scoring + Telegram message generation via `call_llm` |
| `cache/db.py` | SQLite `seen_listings` table — prevents duplicate sends |
| `data/listings.db` | SQLite DB (reset by deleting this file) |
| `data/agent.log` | Full pipeline log |
| `scripts/run.sh` | Build images + start pod (macOS / Linux) |
| `scripts/run.ps1` | Build images + start pod (Windows PowerShell) |
| `scripts/stop.sh` | Stop + remove pod |
| `scripts/build.sh` | Build all 3 container images |
| `scripts/install-systemd.sh` | Install as systemd user service (Linux, auto-start on login) |

---

## LLM Backend Routing (`utils/llm_client.py`)

`LLM_BACKEND` env var selects the backend for all text tasks:

| Value | Client | Auth |
|---|---|---|
| `claude` (default) | `utils/claude_cli_client.py` | `~/.claude` OAuth mount OR `ANTHROPIC_API_KEY` |
| `copilot` | `utils/copilot_client.py` | `GITHUB_TOKEN` env var |

Note: the Copilot client prepends the system prompt to the user prompt (CLI has no separate `--system-prompt` flag).

---

## Models in Use
| Task | Model | Client file |
|---|---|---|
| Text pre-filter | `claude-sonnet-4-6` (claude) or `COPILOT_MODEL` (copilot) | `utils/llm_client.py` |
| Score synthesis + Telegram message | same as above | `utils/llm_client.py` |
| Photo classification | `VISION_MODEL` (default: `gpt-4o-mini`) | `utils/github_vision_client.py` |
| Renovation analysis | `VISION_MODEL` (default: `gpt-4o-mini`) | `utils/github_vision_client.py` |
| Layout analysis | `VISION_MODEL` (default: `gpt-4o-mini`) | `utils/github_vision_client.py` |

---

## Environment Variables

| Variable | Used by | Notes |
|---|---|---|
| `LLM_BACKEND` | `llm_client.py` | `claude` (default) or `copilot` |
| `ANTHROPIC_API_KEY` | `claude_cli_client.py` | Optional if using `claude auth` OAuth |
| `GITHUB_TOKEN` | `github_vision_client.py`, `copilot_client.py` | Required for vision + Copilot text backend |
| `COPILOT_MODEL` | `copilot_client.py` | Default: `claude-haiku-4.5` |
| `VISION_MODEL` | `github_vision_client.py` | Default: `gpt-4o-mini` |
| `TELEGRAM_BOT_TOKEN` | `notifications/telegram.py` | Bot token from @BotFather |
| `TELEGRAM_CHAT_ID` | `notifications/telegram.py` | Chat/group ID (groups are negative numbers) |
| `GEMINI_MCP_URL` | `gemini_mcp_client.py` | Default: `http://localhost:3000` |
| `PLAYWRIGHT_MCP_URL` | `playwright_mcp_client.py` | Default: `http://localhost:8931` |
| `CLAUDE_BIN` | `claude_cli_client.py` | Path to `claude` binary (default: `claude`) |
| `COPILOT_BIN` | `copilot_client.py` | Path to `copilot` binary (default: `copilot`) |

---

## Commands

```bash
# Build all 3 images
bash scripts/build.sh

# Start pod
bash scripts/run.sh          # macOS / Linux
.\scripts\run.ps1            # Windows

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

# Install as systemd service (Linux)
bash scripts/install-systemd.sh
```

---

## Volume Mounts (pod.yaml)
| Volume | Host path | Container path | Notes |
|---|---|---|---|
| `gemini-auth` | `~/.gemini` | `/root/.gemini` | Must be writable for OAuth token refresh |
| `claude-auth` | `~/.claude` | `/root/.claude` | Claude Code OAuth credentials |
| `agent-data` | `./data` | `/app/data` | SQLite DB + logs (persists across restarts) |
| `config` | `./config.yaml` | `/app/config.yaml` | Search profiles (read-only) |

---

## Common Issues & Fixes

| Symptom | Cause | Fix |
|---|---|---|
| `connection refused` on pod start | Podman machine not running | `podman machine start` |
| Photo analysis fails / all scores ~6.3 | `GITHUB_TOKEN` missing or lacks `models:read` | Check `GITHUB_TOKEN` in `.env` |
| `GITHUB_TOKEN` not found | Not set in `.env` and Keychain lookup failed | Set `GITHUB_TOKEN` manually in `.env` |
| Photos not extracted | Gallery only on listing detail page | `fetch_listing_detail()` navigates to listing URL and extracts gallery |
| Telegram `Chat not found` | Group chat ID missing minus sign | Group IDs are negative: `-5247985844` |
| Gemini CLI hangs / timeout | `~/.gemini` mount is read-only, can't refresh OAuth token | Remove `readOnly: true` from gemini-auth mount in `pod.yaml` |
| Scheduler misses runs | Mac sleep / Podman VM suspended | Normal — scheduler catches up on next run |

---

## Scoring Weights (config.yaml defaults)
```
renovation:      0.25
kitchen_layout:  0.20
light_and_floor: 0.15
price_per_sqm:   0.15
proximity:       0.10
garden:          0.10
mamad:           0.05
threshold:       6.0  (listings at or above this score are sent to Telegram)
```

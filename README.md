# Real Estate Agent

An automated agent that scrapes Israeli real estate listings from **Yad2** and **Madlan**, scores them with AI vision and text models, and sends high-scoring results to a **Telegram** chat.

## How It Works

```
Yad2 / Madlan → Playwright (browser) → Deduplicate → Text pre-filter (Claude / Copilot)
→ Photo gallery fetch → Photo classification (GitHub Vision) → Vision analysis (GitHub Vision)
→ Score synthesis (Claude / Copilot) → Telegram notification (if score ≥ threshold)
```

The agent runs on a configurable schedule (default: every 60 minutes) and never re-sends a listing it has already processed.

---

## Prerequisites

| Requirement | Purpose | Link |
|---|---|---|
| **Podman Desktop** | Runs the 3-container pod | [podman-desktop.io](https://podman-desktop.io) |
| **Node.js 20+** | For Claude Code or Copilot CLI (installed inside container) | [nodejs.org](https://nodejs.org) |
| **Python 3.11+** | Only if running locally without containers | [python.org](https://python.org) |

---

## Quick Start

### 1. Clone the repo

```bash
git clone <your-repo-url>
cd real-estate-agent
```

### 2. Configure secrets

```bash
cp .env.example .env
```

Edit `.env` and fill in your values (see [Environment Variables](#environment-variables) below).

### 3. Choose and authenticate your LLM backend

Pick one of the two backend options (see [LLM Backend Options](#llm-backend-options)):

**Option A — Claude Code (default):**
```bash
# One-time auth — saves credentials to ~/.claude
npx @anthropic-ai/claude-code auth
```
Or skip the CLI and set `ANTHROPIC_API_KEY` in `.env`.

**Option B — GitHub Copilot:**
Set `LLM_BACKEND=copilot` and `GITHUB_TOKEN=<your PAT>` in `.env`.

### 4. Set up photo analysis (GitHub Models vision)

Photo classification and renovation analysis use GitHub Models vision API (`gpt-4o-mini` by default).
This requires a `GITHUB_TOKEN` PAT with `models:read` scope — even when using the Claude backend for text.

### 5. Configure your searches

Edit `config.yaml` to set up your search profiles — cities, price range, room count, etc.
See [Config File Reference](#config-file-reference) for all options.

### 6. Set up Telegram

Create a Telegram bot via [@BotFather](https://t.me/BotFather), add it to your chat/group, and fill in `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID` in `.env`.

> Group chat IDs are **negative** numbers, e.g. `-5247985844`. Get yours by adding [@userinfobot](https://t.me/userinfobot) to your group.

### 7. Build and run

**macOS / Linux:**
```bash
bash scripts/run.sh
```

**Windows (PowerShell):**
```powershell
.\scripts\run.ps1
```

### 8. View logs

```bash
podman logs -f real-estate-agent-pod-agent
```

---

## LLM Backend Options

Set `LLM_BACKEND` in your `.env` to choose how text tasks (pre-filtering and scoring) are handled.

### Option A: Claude Code (default, recommended)

Uses the `claude` CLI (`@anthropic-ai/claude-code`) running inside the container.

```env
LLM_BACKEND=claude
```

**Authentication — two options:**

1. **OAuth (no API key needed):** Run `npx @anthropic-ai/claude-code auth` on your host once. The container mounts `~/.claude` automatically.
2. **API key:** Set `ANTHROPIC_API_KEY=sk-ant-...` in `.env`.

**Model used:** `claude-sonnet-4-6`

---

### Option B: GitHub Copilot

Uses the GitHub Copilot CLI (`@github/copilot-linux-x64`) and the GitHub Models API. No Anthropic API key needed.

```env
LLM_BACKEND=copilot
GITHUB_TOKEN=ghp_your_token_here
COPILOT_MODEL=gpt-4o
```

**Getting a GitHub token:**
1. Go to [github.com/settings/tokens](https://github.com/settings/tokens)
2. Create a Personal Access Token (PAT) with the `models:read` scope
3. Set it as `GITHUB_TOKEN` in your `.env`

**macOS — auto-extraction from Keychain:**
`run.sh` will try to extract `GITHUB_TOKEN` automatically from the macOS Keychain if it's not set in `.env`. To store your token there once:
```bash
security add-internet-password -s api.github.com -a your@email.com -w "ghp_yourtoken"
```

**Windows — Credential Manager:**
`run.ps1` will try to extract from Windows Credential Manager (requires `CredentialManager` module):
```powershell
Install-Module CredentialManager -Scope CurrentUser
New-StoredCredential -Target "api.github.com" -UserName "your@email.com" -Password "ghp_yourtoken" -Persist LocalMachine
```
Or simply set `GITHUB_TOKEN` directly in `.env` — that always works on both platforms.

**Available models for Copilot:**

| Model | Notes |
|---|---|
| `gpt-4o` | Default — fast and capable |
| `gpt-4o-mini` | Faster/cheaper |
| `claude-haiku-4.5` | Claude via GitHub Models |
| `o1-mini` | Better reasoning, slower |

---

## Environment Variables

Copy `.env.example` to `.env` and set these:

| Variable | Required | Description |
|---|---|---|
| `TELEGRAM_BOT_TOKEN` | Yes | Bot token from @BotFather |
| `TELEGRAM_CHAT_ID` | Yes | Chat/group ID where notifications are sent |
| `LLM_BACKEND` | No | `claude` (default) or `copilot` |
| `ANTHROPIC_API_KEY` | If using `claude` backend with API key auth | Anthropic API key |
| `GITHUB_TOKEN` | Yes (photo analysis always uses GitHub Models) | GitHub PAT with `models:read` scope |
| `COPILOT_MODEL` | No | Model for Copilot text backend (default: `gpt-4o`) |
| `VISION_MODEL` | No | GitHub Models vision model for photo analysis (default: `gpt-4o-mini`) |
| `GEMINI_MCP_URL` | No | URL of the Gemini MCP sidecar (default: `http://localhost:3000`) |
| `YAD2_CITY_IDS` | No | Override Yad2 city ID mappings (see `.env.example`) |

---

## Config File Reference

`config.yaml` controls all search preferences and scoring behaviour.

### `searches` — Search profiles

Each entry defines one search query run against both Yad2 and Madlan.

```yaml
searches:
  - name: "Tel Aviv Rent"        # Display name (shown in logs and Telegram)
    city: תל אביב                # City name in Hebrew (must match site spelling)
    type: rent                   # "rent" or "buy"
    price_min: 5000              # Minimum price (ILS/month for rent, ILS for buy)
    price_max: 12000             # Maximum price
    rooms_min: 3                 # Minimum number of rooms
    rooms_max: 5                 # Maximum number of rooms
    size_min: 80                 # Minimum apartment size in m² (optional)
    min_garden_sqm: 0            # Minimum garden/balcony size in m² (0 = no filter)
    scoring_overrides:           # Per-profile overrides (optional)
      threshold: 7.0             # Override the global scoring threshold for this profile
    max_new_per_run: 25          # Max new listings to process per run for this profile
```

Multiple profiles are supported — add as many `- name:` blocks as you want.

---

### `scoring` — AI scoring settings

Controls how listings are ranked on a 0–10 scale.

```yaml
scoring:
  threshold: 6.0          # Listings with score >= threshold are sent to Telegram
  max_new_per_run: 25     # Global default (can be overridden per profile)
  weights:
    renovation: 0.25      # Renovation quality (from photo analysis)
    kitchen_layout: 0.20  # Kitchen openness and layout
    light_and_floor: 0.15 # Natural light and flooring quality
    price_per_sqm: 0.15   # Price per m² vs city baseline
    proximity: 0.10       # Commute time to your defined locations
    garden: 0.10          # Garden/balcony size
    mamad: 0.05           # Has a safe room (ממ"ד)
```

Weights should sum to 1.0.

---

### `proximity_locations` — Commute scoring

Provide addresses you commute to. The agent estimates drive time from each listing and factors it into the score.

```yaml
proximity_locations:
  - name: "Work"
    address: "Rothschild 22, Tel Aviv"
  - name: "School"
    address: "Ha-Yarkon 1, Ramat Gan"
```

---

### `telegram` — Notification settings

```yaml
telegram:
  bot_token: "${TELEGRAM_BOT_TOKEN}"   # Reads from .env automatically
  chat_id: "${TELEGRAM_CHAT_ID}"       # Reads from .env automatically
```

---

### `scheduler` — Run frequency

```yaml
scheduler:
  interval_minutes: 60   # How often to run the full pipeline (default: 60)
```

---

## Useful Commands

```bash
# Build images
bash scripts/build.sh

# Start pod
bash scripts/run.sh          # macOS / Linux
.\scripts\run.ps1            # Windows

# Stop pod
bash scripts/stop.sh

# View live logs
podman logs -f real-estate-agent-pod-agent

# Check pod status
podman pod ps

# Reset seen-listings database (forces all listings to be reprocessed)
rm data/listings.db          # macOS / Linux
Remove-Item data\listings.db # Windows

# Start Podman machine if you get "connection refused"
podman machine start

# Install as a systemd service (Linux — auto-starts on login)
bash scripts/install-systemd.sh
```

---

## Running Locally (without containers)

You need two sidecar services running on your host:

1. **Playwright MCP** — handles browser automation:
   ```bash
   npx @playwright/mcp --port 8931 --browser chromium --headless
   ```

2. **Gemini CLI MCP** — available for Gemini-based calls:
   ```bash
   gemini mcp --port 3000
   ```

Then:
```bash
pip install -r requirements.txt
cp .env.example .env   # fill in your values
python main.py
```

---

## Architecture

```
┌─────────────────── Podman Pod ────────────────────────────────┐
│                                                                │
│  ┌───────────────────────────────────────────────────────┐    │
│  │  agent container                                       │    │
│  │  • main.py (scheduler)                                │    │
│  │  • scraper/ → Playwright MCP → :8931                  │    │
│  │  • vision/ → GitHub Models vision API (GITHUB_TOKEN)  │    │
│  │  • analysis/ → Claude Code CLI or Copilot CLI         │    │
│  │  • notifications/ → Telegram Bot API                  │    │
│  │  • cache/db.py → SQLite (./data/listings.db)          │    │
│  └───────────────────────────────────────────────────────┘    │
│                                                                │
│  ┌─────────────────────┐  ┌───────────────────────────────┐   │
│  │  gemini-cli :3100   │  │  playwright-mcp :8931         │   │
│  │  Gemini CLI MCP     │  │  Chromium browser (headless)  │   │
│  └─────────────────────┘  └───────────────────────────────┘   │
└────────────────────────────────────────────────────────────────┘

Host volume mounts:
  ~/.claude  →  /root/.claude   (Claude Code OAuth)
  ~/.gemini  →  /root/.gemini   (Gemini CLI OAuth)
  ./data     →  /app/data       (SQLite + logs)
  ./config.yaml → /app/config.yaml
```

---

## Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| `connection refused` on pod start | Podman machine not running | `podman machine start` |
| Photo analysis fails / all scores ~6.3 | `GITHUB_TOKEN` missing or no `models:read` scope | Check `GITHUB_TOKEN` in `.env` |
| Telegram `Chat not found` | Group ID missing minus sign | Group IDs are negative: `-5247985844` |
| `claude CLI not found` | Claude Code not installed | Run `npx @anthropic-ai/claude-code auth` on host first |
| `Copilot CLI not found` | Token auth failed | Check `GITHUB_TOKEN` in `.env` |
| Gemini CLI hangs | `~/.gemini` mount is read-only | Remove `readOnly: true` from gemini-auth mount in `pod.yaml` |
| No listings scraped | Possible Cloudflare block on Yad2 | Agent waits 8s and retries; persistent blocks are rate-limit related |
| Scheduler misses runs | Mac sleep / Podman VM suspended | Normal — scheduler catches up on next run |

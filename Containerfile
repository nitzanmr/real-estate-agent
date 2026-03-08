FROM python:3.11-slim

# Install Node.js (for claude CLI) + curl
RUN apt-get update && apt-get install -y --no-install-recommends \
      curl ca-certificates gnupg \
    && curl -fsSL https://deb.nodesource.com/setup_20.x | bash - \
    && apt-get install -y --no-install-recommends nodejs \
    && npm install -g @anthropic-ai/claude-code @google/gemini-cli @github/copilot-linux-x64 \
    && ln -sf "$(which copilot-linux-x64)" /usr/local/bin/copilot \
    && apt-get clean && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# No browser needed — scraping is handled by the playwright-mcp sidecar container
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

# Data dir for SQLite + logs
RUN mkdir -p /app/data

CMD ["python", "main.py"]

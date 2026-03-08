#!/bin/bash
set -e

# Tear down any existing pod so this script is idempotent
podman pod stop real-estate-agent-pod 2>/dev/null || true
podman pod rm   real-estate-agent-pod 2>/dev/null || true

if [ ! -f .env ]; then
  echo "Error: .env file not found. Copy .env.example to .env and fill in secrets."
  exit 1
fi

source .env

# Auto-extract GitHub token from macOS Keychain if not set in .env
if [ -z "$GITHUB_TOKEN" ]; then
  GITHUB_TOKEN=$(security find-generic-password -s "copilot-cli" -w 2>/dev/null || \
                 security find-internet-password -s "api.github.com" -w 2>/dev/null || \
                 true)
  [ -n "$GITHUB_TOKEN" ] && echo "Auto-extracted GitHub token from Keychain"
fi

# Build a combined manifest: Kubernetes Secret + Pod spec separated by ---
MANIFEST_TMP=$(mktemp /tmp/agent-manifest-XXXX.yaml)
trap "rm -f $MANIFEST_TMP" EXIT

cat > "$MANIFEST_TMP" <<EOF
apiVersion: v1
kind: Secret
metadata:
  name: agent-secrets
stringData:
  telegram_bot_token: "$TELEGRAM_BOT_TOKEN"
  telegram_chat_id: "$TELEGRAM_CHAT_ID"
  yad2_city_ids: "$YAD2_CITY_IDS"
  llm_backend: "${LLM_BACKEND:-claude}"
  github_token: "${GITHUB_TOKEN:-}"
  copilot_model: "${COPILOT_MODEL:-gpt-4o}"
---
$(sed -e "s|~|$HOME|g" -e "s|path: \./|path: $(pwd)/|g" pod.yaml)
EOF

mkdir -p data

echo "Starting pod..."
podman play kube "$MANIFEST_TMP"
echo "Pod started. Logs: podman logs -f real-estate-agent-pod-agent"

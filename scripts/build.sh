#!/bin/bash
set -e
echo "Building agent image..."
podman build -f Containerfile -t real-estate-agent:latest .

echo "Building Gemini CLI image..."
podman build -f Containerfile.gemini -t real-estate-gemini-cli:latest .

echo "Building Playwright MCP image..."
podman build -f Containerfile.playwright -t real-estate-playwright-mcp:latest .

echo "Done."

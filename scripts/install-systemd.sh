#!/bin/bash
# Install the Podman pod as a systemd user service for auto-start on login.
set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(dirname "$SCRIPT_DIR")"

mkdir -p ~/.config/systemd/user

cd "$PROJECT_DIR"
podman generate systemd --name real-estate-agent-pod --files --new
mv pod-real-estate-agent-pod.service ~/.config/systemd/user/

systemctl --user daemon-reload
systemctl --user enable pod-real-estate-agent-pod.service
systemctl --user start pod-real-estate-agent-pod.service

echo "Service installed and started."
echo "Pod will start automatically on login."
echo "To start on boot without login: sudo loginctl enable-linger $USER"
echo "To check status: systemctl --user status pod-real-estate-agent-pod.service"

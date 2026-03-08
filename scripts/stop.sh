#!/bin/bash
echo "Stopping pod..."
podman play kube pod.yaml --down
echo "Pod stopped."

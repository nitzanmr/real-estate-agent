"""Load config.yaml with environment variable interpolation."""
from __future__ import annotations

import os
import re
from pathlib import Path

import yaml
from dotenv import load_dotenv

load_dotenv()

_ENV_RE = re.compile(r"\$\{([^}:]+)(?::-(.*?))?\}")

CONFIG_PATH = Path(__file__).parent.parent / "config.yaml"


def _interpolate(value: str) -> str:
    """Replace ${VAR} and ${VAR:-default} patterns with env values."""
    def replacer(m: re.Match) -> str:
        var, default = m.group(1), m.group(2)
        return os.environ.get(var, default or "")
    return _ENV_RE.sub(replacer, value)


def _walk_interpolate(obj):
    if isinstance(obj, dict):
        return {k: _walk_interpolate(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_walk_interpolate(v) for v in obj]
    if isinstance(obj, str):
        return _interpolate(obj)
    return obj


def load_config(path: Path | None = None) -> dict:
    p = path or CONFIG_PATH
    with open(p, encoding="utf-8") as f:
        raw = yaml.safe_load(f)
    return _walk_interpolate(raw)

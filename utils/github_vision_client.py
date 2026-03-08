"""Vision client — calls GitHub Models vision API directly.

Requires GITHUB_TOKEN with models:read scope.
Model is set via VISION_MODEL env var (default: gpt-4o-mini).
Sends images as image_url content blocks — no subprocess needed.

Usage:
    from utils.github_vision_client import call_github_vision
    text = await call_github_vision(prompt="...", images=["https://..."])
"""
from __future__ import annotations

import logging
import os

import openai

logger = logging.getLogger(__name__)

_GITHUB_TOKEN = os.environ.get("GITHUB_TOKEN", "")
_VISION_MODEL = os.environ.get("VISION_MODEL", "gpt-4o-mini")

_client = openai.AsyncOpenAI(
    base_url="https://models.inference.ai.azure.com",
    api_key=_GITHUB_TOKEN or "placeholder",
)


async def call_github_vision(
    prompt: str,
    images: list[str] | None = None,
    model: str = _VISION_MODEL,
) -> str:
    if not _GITHUB_TOKEN:
        raise RuntimeError(
            "GITHUB_TOKEN is not set. Set it in .env with a PAT that has models:read scope."
        )

    content: list[dict] = [
        {"type": "image_url", "image_url": {"url": url}}
        for url in (images or [])[:10]
    ]
    content.append({"type": "text", "text": prompt})

    logger.debug(
        "Calling GitHub Models vision: model=%s, images=%d, prompt_len=%d",
        model,
        len(images or []),
        len(prompt),
    )

    resp = await _client.chat.completions.create(
        model=model,
        messages=[{"role": "user", "content": content}],
    )
    return resp.choices[0].message.content or ""

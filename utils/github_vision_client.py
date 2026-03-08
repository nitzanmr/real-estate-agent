"""Vision client — routes image analysis calls through the AI Gateway.

The gateway handles model selection and GitHub token management.
model=vision maps to gpt-4o-mini on GitHub Models API.

Usage:
    from utils.github_vision_client import call_github_vision
    text = await call_github_vision(prompt="...", images=["https://..."])
"""
from __future__ import annotations

import logging
import os

import openai

logger = logging.getLogger(__name__)

_GATEWAY_URL = os.environ.get("AI_GATEWAY_URL", "http://host.containers.internal:9000")

_client = openai.AsyncOpenAI(base_url=f"{_GATEWAY_URL}/v1", api_key="local")


async def call_github_vision(
    prompt: str,
    images: list[str] | None = None,
    model: str = "vision",
) -> str:
    content: list[dict] = [
        {"type": "image_url", "image_url": {"url": url}}
        for url in (images or [])[:10]
    ]
    content.append({"type": "text", "text": prompt})

    logger.debug(
        "Calling gateway vision: images=%d, prompt_len=%d",
        len(images or []),
        len(prompt),
    )

    resp = await _client.chat.completions.create(
        model=model,
        messages=[{"role": "user", "content": content}],
    )
    return resp.choices[0].message.content or ""

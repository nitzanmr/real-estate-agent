"""LLM client — routes text calls through the AI Gateway.

The gateway (ai-gateway pod) exposes an OpenAI-compatible API at AI_GATEWAY_URL.
Inside the agent pod, the gateway is reachable via host.containers.internal:9000.

Usage:
    from utils.llm_client import call_llm
    text = await call_llm(user_prompt="...", system_prompt="...")
"""
from __future__ import annotations

import logging
import os

import openai

logger = logging.getLogger(__name__)

_GATEWAY_URL = os.environ.get("AI_GATEWAY_URL", "http://host.containers.internal:9000")
_DEFAULT_MODEL = os.environ.get("LLM_MODEL", "claude")

_client = openai.AsyncOpenAI(base_url=f"{_GATEWAY_URL}/v1", api_key="local")


async def call_llm(
    user_prompt: str,
    system_prompt: str = "",
    model: str | None = None,
) -> str:
    messages = []
    if system_prompt:
        messages.append({"role": "system", "content": system_prompt})
    messages.append({"role": "user", "content": user_prompt})

    resp = await _client.chat.completions.create(
        model=model or _DEFAULT_MODEL,
        messages=messages,
    )
    return resp.choices[0].message.content or ""

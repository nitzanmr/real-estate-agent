"""LLM client — routes text calls to Claude Code or GitHub Copilot CLI.

Backend is selected by the LLM_BACKEND environment variable:
  claude   (default) — uses utils/claude_cli_client.py  (requires claude CLI + auth)
  copilot             — uses utils/copilot_client.py      (requires GITHUB_TOKEN)

Usage:
    from utils.llm_client import call_llm
    text = await call_llm(user_prompt="...", system_prompt="...")
"""
from __future__ import annotations

import logging
import os

logger = logging.getLogger(__name__)

_BACKEND = os.environ.get("LLM_BACKEND", "claude").lower()


async def call_llm(
    user_prompt: str,
    system_prompt: str = "",
    model: str | None = None,
) -> str:
    if _BACKEND == "copilot":
        from utils.copilot_client import call_copilot
        return await call_copilot(
            user_prompt=user_prompt,
            system_prompt=system_prompt,
            **({"model": model} if model else {}),
        )

    # Default: claude
    from utils.claude_cli_client import call_claude
    return await call_claude(
        user_prompt=user_prompt,
        system_prompt=system_prompt,
        **({"model": model} if model else {}),
    )

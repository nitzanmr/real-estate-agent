"""Claude client — calls the `claude` CLI binary as a subprocess.

The claude CLI (@anthropic-ai/claude-code) is installed in the container and
authenticated via the ~/.claude directory (OAuth credentials mounted from host).
"""
from __future__ import annotations

import asyncio
import logging
import os

logger = logging.getLogger(__name__)

CLAUDE_BIN = os.environ.get("CLAUDE_BIN", "claude")
DEFAULT_MODEL = "claude-sonnet-4-6"


async def call_claude(
    user_prompt: str,
    system_prompt: str = "",
    model: str = DEFAULT_MODEL,
) -> str:
    """Call the claude CLI with a prompt and return the text response.

    Args:
        user_prompt: User message to send.
        system_prompt: Optional system prompt.
        model: Claude model to use.

    Returns:
        Text response from Claude.
    """
    cmd = [
        CLAUDE_BIN,
        "--model", model,
        "--output-format", "text",
        "-p", user_prompt,
    ]
    if system_prompt:
        cmd += ["--system-prompt", system_prompt]

    logger.debug(
        "Calling claude CLI: model=%s, prompt_len=%d", model, len(user_prompt)
    )

    try:
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=120.0)
    except asyncio.TimeoutError:
        raise RuntimeError("claude CLI timed out after 120s")
    except FileNotFoundError:
        raise RuntimeError(
            f"claude CLI not found at '{CLAUDE_BIN}'. Is @anthropic-ai/claude-code installed?"
        )

    if proc.returncode != 0:
        err = stderr.decode(errors="replace").strip()
        raise RuntimeError(f"claude CLI exited {proc.returncode}: {err}")

    return stdout.decode(errors="replace").strip()

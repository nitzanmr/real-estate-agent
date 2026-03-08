"""GitHub Copilot CLI client — calls the copilot CLI as a subprocess.

The Copilot CLI is installed in the container via @github/copilot-linux-x64
and authenticated via the GITHUB_TOKEN environment variable (extracted from
the macOS Keychain by run.sh, or set manually for non-macOS environments).

The CLI checks these env vars in order: COPILOT_GITHUB_TOKEN, GH_TOKEN, GITHUB_TOKEN.
"""
from __future__ import annotations

import asyncio
import logging
import os

logger = logging.getLogger(__name__)

COPILOT_BIN = os.environ.get("COPILOT_BIN", "copilot")
DEFAULT_MODEL = os.environ.get("COPILOT_MODEL", "claude-haiku-4.5")


async def call_copilot(
    user_prompt: str,
    system_prompt: str = "",
    model: str = DEFAULT_MODEL,
) -> str:
    """Call the GitHub Copilot CLI with a prompt.

    Args:
        user_prompt: User message to send.
        system_prompt: Optional system prompt (prepended to user prompt).
        model: Copilot model to use (default: claude-haiku-4.5).

    Returns:
        Text response from the model.
    """
    full_prompt = f"{system_prompt}\n\n{user_prompt}" if system_prompt else user_prompt

    cmd = [
        COPILOT_BIN,
        "--model", model,
        "--no-color",
        "--silent",   # output only the agent response, no stats
        "--yolo",     # auto-approve all tools (required for non-interactive)
        "-p", full_prompt,
    ]

    logger.debug("Calling copilot CLI: model=%s, prompt_len=%d", model, len(full_prompt))

    try:
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=300.0)
    except asyncio.TimeoutError:
        raise RuntimeError("Copilot CLI timed out after 300s")
    except FileNotFoundError:
        raise RuntimeError(
            f"Copilot CLI not found at '{COPILOT_BIN}'. "
            "Is @github/copilot-linux-x64 installed?"
        )

    if proc.returncode != 0:
        err = stderr.decode(errors="replace").strip()
        raise RuntimeError(f"Copilot CLI exited {proc.returncode}: {err}")

    return stdout.decode(errors="replace").strip()

"""Gemini client — calls the Gemini CLI as a subprocess.

The Gemini CLI is installed in the container and authenticated via the
~/.gemini directory (OAuth credentials mounted from the host).
The mount must be read-write so the CLI can refresh and save tokens.
"""
from __future__ import annotations

import asyncio
import logging
import os

logger = logging.getLogger(__name__)

GEMINI_BIN = os.environ.get("GEMINI_BIN", "gemini")
DEFAULT_MODEL = "gemini-3-flash-preview"


async def call_gemini(
    prompt: str,
    model: str = DEFAULT_MODEL,
    images: list[str] | None = None,
) -> str:
    """Call the Gemini CLI with a prompt and optional image URLs.

    The CLI uses its web_fetch tool to download and analyze each image URL.
    To keep latency reasonable, at most 5 image URLs are included per call.

    Args:
        prompt: Text prompt to send.
        model: Gemini model to use.
        images: Optional list of image URLs; at most 5 are passed.

    Returns:
        Text response from Gemini.
    """
    if images:
        image_refs = "\n".join(f"Image URL: {url}" for url in images[:3])
        prompt = f"{image_refs}\n\n{prompt}"

    cmd = [GEMINI_BIN, "--model", model, "--yolo", "-p", prompt]

    logger.debug("Calling gemini CLI: model=%s, prompt_len=%d", model, len(prompt))

    try:
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=300.0)
    except asyncio.TimeoutError:
        raise RuntimeError("Gemini CLI timed out after 300s")
    except FileNotFoundError:
        raise RuntimeError(
            f"Gemini CLI not found at '{GEMINI_BIN}'. Is @google/gemini-cli installed?"
        )

    if proc.returncode != 0:
        err = stderr.decode(errors="replace").strip()
        raise RuntimeError(f"Gemini CLI exited {proc.returncode}: {err}")

    return stdout.decode(errors="replace").strip()

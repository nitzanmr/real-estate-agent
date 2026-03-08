"""Photo classification via GitHub Models vision API (gpt-4o).

Classifies each listing photo by room type using image_url content blocks —
no subprocess, no web_fetch, no 300 s timeout.
"""
from __future__ import annotations

import json
import logging
import re

from utils.github_vision_client import call_github_vision

logger = logging.getLogger(__name__)

MAX_PHOTOS = 20

CLASSIFY_PROMPT = """
You are a real estate photo classifier. You will be given a list of image URLs from a real estate listing.

Classify each image URL into exactly one of these room types:
- kitchen
- living_room
- bathroom
- bedroom
- exterior
- other

Return ONLY valid JSON in this exact format (no explanation, no markdown code fences):
{{
  "kitchen": ["url1", "url3"],
  "living_room": ["url2"],
  "bathroom": ["url5"],
  "bedroom": ["url4", "url6"],
  "exterior": ["url7"],
  "other": ["url8"]
}}

All provided URLs must appear in exactly one list. Do not invent new URLs.

Photo URLs to classify:
{photo_list}
"""


def _extract_json(text: str) -> dict:
    """Extract the first JSON object from a Gemini response string."""
    # Strip markdown code fences if present
    text = re.sub(r"```(?:json)?\s*", "", text)
    text = re.sub(r"```", "", text)
    m = re.search(r"\{.*\}", text, re.DOTALL)
    if m:
        return json.loads(m.group())
    raise ValueError(f"No JSON found in response: {text[:200]}")


async def classify_photos(photo_urls: list[str]) -> dict[str, list[str]]:
    """Classify photos by room type using Gemini Flash.

    Args:
        photo_urls: List of image URLs (max 20).

    Returns:
        Dict mapping room_type -> [url, ...].
    """
    urls = photo_urls[:MAX_PHOTOS]
    if not urls:
        return {t: [] for t in ["kitchen", "living_room", "bathroom", "bedroom", "exterior", "other"]}

    photo_list = "\n".join(f"- {url}" for url in urls)
    prompt = CLASSIFY_PROMPT.format(photo_list=photo_list)

    response = await call_github_vision(prompt=prompt, images=urls)
    classified = _extract_json(response)

    # Ensure all keys present
    for key in ["kitchen", "living_room", "bathroom", "bedroom", "exterior", "other"]:
        classified.setdefault(key, [])

    # Validate: any URL not classified → put in "other"
    classified_all = {u for urls_list in classified.values() for u in urls_list}
    for url in urls:
        if url not in classified_all:
            classified["other"].append(url)

    return classified

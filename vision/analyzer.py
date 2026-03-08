"""Vision analysis via GitHub Models vision API (gpt-4o).

Performs two analyses:
  A. Renovation quality (all interior photos)
  B. Kitchen & living room layout (kitchen + living_room photos)

Uses image_url content blocks — no subprocess, no web_fetch, no 300 s timeout.
"""
from __future__ import annotations

import json
import logging
import re

from models import VisionAnalysis
from utils.github_vision_client import call_github_vision

logger = logging.getLogger(__name__)

RENOVATION_PROMPT = """
You are a professional real estate assessor. Analyse the provided interior photos of an apartment and return your assessment as JSON.

Evaluate:
1. renovation_score: integer 1-5 where:
   1 = very poor condition, needs full renovation
   2 = needs significant work
   3 = average/liveable but dated
   4 = good renovation, modern finish
   5 = high-end, excellent renovation

2. renovation_reasoning: one concise sentence explaining the score

3. flooring: brief note on flooring material quality (e.g. "old ceramic tiles", "new large-format porcelain", "wood laminate")

4. kitchen_finish: brief note (e.g. "dated white cabinets", "modern handle-free cabinets")

5. bathroom_quality: brief note

Return ONLY valid JSON, no markdown fences:
{
  "renovation_score": 4,
  "renovation_reasoning": "Modern finishes throughout with high-quality fittings and new flooring.",
  "flooring": "large-format porcelain tiles",
  "kitchen_finish": "modern handle-free cabinets",
  "bathroom_quality": "fully tiled with modern fixtures"
}
"""

LAYOUT_PROMPT = """
You are a real estate layout assessor. Analyse the provided kitchen and living room photos and return a JSON assessment.

Evaluate:
1. kitchen_open_plan: true if the kitchen is open to the living room or dining area, false if it is a separate enclosed kitchen
2. kitchen_size_estimate: "small" | "medium" | "large"
3. has_island_or_bar: true if there is a kitchen island or breakfast bar visible
4. living_room_natural_light: integer 1-5 (1=dark/no windows visible, 5=very bright, large windows)
5. light_reasoning: one sentence about the natural light
6. apparent_floor_from_windows: estimated floor level based on window views — "ground", "low" (1-3), "mid" (4-7), "high" (8+), or "unknown"

Return ONLY valid JSON, no markdown fences:
{
  "kitchen_open_plan": true,
  "kitchen_size_estimate": "large",
  "has_island_or_bar": false,
  "living_room_natural_light": 4,
  "light_reasoning": "Large south-facing windows with good natural light.",
  "apparent_floor_from_windows": "mid"
}
"""


def _extract_json(text: str) -> dict:
    text = re.sub(r"```(?:json)?\s*", "", text)
    text = re.sub(r"```", "", text)
    m = re.search(r"\{.*\}", text, re.DOTALL)
    if m:
        return json.loads(m.group())
    raise ValueError(f"No JSON in response: {text[:200]}")


async def analyze_listing(classified_photos: dict[str, list[str]]) -> VisionAnalysis:
    """Run renovation and layout analysis using Gemini Pro.

    Args:
        classified_photos: Output from vision.classifier.classify_photos().

    Returns:
        VisionAnalysis dataclass.
    """
    interior_urls = (
        classified_photos.get("kitchen", [])
        + classified_photos.get("living_room", [])
        + classified_photos.get("bathroom", [])
        + classified_photos.get("bedroom", [])
    )
    kitchen_living_urls = (
        classified_photos.get("kitchen", [])
        + classified_photos.get("living_room", [])
    )

    # Analysis A — Renovation quality
    reno_data: dict = {}
    if interior_urls:
        try:
            response = await call_github_vision(
                prompt=RENOVATION_PROMPT,
                images=interior_urls[:5],
            )
            reno_data = _extract_json(response)
        except Exception as e:
            logger.error("Renovation analysis failed: %s", e)

    renovation_score = float(reno_data.get("renovation_score", 3))
    renovation_reasoning = reno_data.get("renovation_reasoning", "Unable to assess from available photos.")

    # Analysis B — Kitchen & layout
    layout_data: dict = {}
    if kitchen_living_urls:
        try:
            response = await call_github_vision(
                prompt=LAYOUT_PROMPT,
                images=kitchen_living_urls[:3],
            )
            layout_data = _extract_json(response)
        except Exception as e:
            logger.error("Layout analysis failed: %s", e)

    kitchen_open_plan = bool(layout_data.get("kitchen_open_plan", False))
    kitchen_size = layout_data.get("kitchen_size_estimate", "unknown")
    living_connected = kitchen_open_plan  # synonymous
    light_score = float(layout_data.get("living_room_natural_light", 3))
    light_reasoning = layout_data.get("light_reasoning", "Unable to assess.")

    return VisionAnalysis(
        classified_photos=classified_photos,
        renovation_score=renovation_score,
        renovation_reasoning=renovation_reasoning,
        kitchen_open_plan=kitchen_open_plan,
        kitchen_size_estimate=kitchen_size,
        living_room_connected=living_connected,
        light_quality_score=light_score,
        light_reasoning=light_reasoning,
    )

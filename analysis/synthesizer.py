"""Score synthesis and Telegram message generation via Claude Sonnet."""
from __future__ import annotations

import json
import logging
import re

from models import RawListing, VisionAnalysis, ScoredListing
from utils.llm_client import call_llm

logger = logging.getLogger(__name__)

# Hardcoded price/sqm baselines (ILS/sqm)
PRICE_BASELINES_RENT: dict[str, tuple[int, int]] = {
    "תל אביב": (80, 130),
    "tel aviv": (80, 130),
    "רמת גן": (65, 100),
    "ramat gan": (65, 100),
    "גבעתיים": (70, 110),
    "default": (70, 110),
}

PRICE_BASELINES_BUY: dict[str, tuple[int, int]] = {
    "הרצליה": (28000, 38000),
    "herzliya": (28000, 38000),
    "הוד השרון": (20000, 28000),
    "hod hasharon": (20000, 28000),
    "כפר סבא": (18000, 25000),
    "kfar saba": (18000, 25000),
    "default": (20000, 30000),
}

SYNTHESIS_SYSTEM = """
You are a real estate investment analyst. Given a structured apartment listing with vision analysis
and scoring weights, produce a detailed score breakdown and a formatted Telegram notification message.

Respond ONLY with valid JSON in the exact format specified. No markdown fences.
"""

SYNTHESIS_USER_TEMPLATE = """
Search profile: {profile_name}
City: {city}
Listing type: {listing_type}
Price baseline for city: {price_min_sqm}–{price_max_sqm} ILS/sqm

Listing:
{listing_json}

Vision Analysis:
{vision_json}

Proximity: {proximity_minutes} minutes to nearest POI ({proximity_name})

Scoring weights:
{weights_json}

Price per sqm for this listing: {price_per_sqm} ILS/sqm

Scoring guidance:
- renovation: Map vision's 1-5 score → 0-10 (linear: score*2). If is_renovated=true from description, add +1 bonus (cap at 10). If is_renovated=false, subtract 1 (floor at 0).
- kitchen_layout: open_plan + large=10, open_plan + medium=8, closed + large=6, closed + medium=4, closed + small=2
- light_and_floor: combine light_quality_score (1-5 → 0-10 linear: score*2) with floor bonus. Floor >=5 add 1 point. Floor 0 or ground subtract 2. Cap at 10.
- price_per_sqm: calculated on built area only (not including garden). below baseline_min=10, within range=7, 10-20% above=5, >20% above=3, >40% above=1
- proximity: <10 min=10, 10-20 min=7, 20-30 min=5, >30 min=2, unknown=5
- garden: >=30 sqm=10, 15-29 sqm=6, 1-14 sqm=3, none/unknown=0
- mamad: present=10, not present or unknown=0

Produce:
1. subscores: dict with keys renovation, kitchen_layout, light_and_floor, price_per_sqm, proximity, garden, mamad (each 0-10)
2. overall_score: weighted sum using provided weights, rounded to 1 decimal
3. highlights: list of 2-3 best qualities (concise, in English)
4. red_flags: list of 1-2 honest concerns (concise, in English)
5. telegram_message: formatted Telegram message exactly in this style (use HTML tags for bold/links).
   For the size line: if built_sqm is known show "{{built_sqm}} sqm built" and if garden_sqm is known
   append "+ {{garden_sqm}} sqm garden/porch". Otherwise fall back to "{{size_sqm}} sqm".

🏠 {{rooms}}BR in {{neighborhood}}, {{city}} | ₪{{price}} (for rent: append "/mo"; for sale: append " total")
📊 Score: {{overall_score}}/10 | {{size_line}} | Floor {{floor}}

✅ {{highlight1}}
✅ {{highlight2}}

⚠️ {{red_flag1}}

💰 ₪{{price_per_sqm}}/sqm (built area)
📍 {{profile_name}}

🔗 <a href="{{url}}">View listing</a>

Return ONLY JSON:
{{
  "subscores": {{"renovation": 8.0, "kitchen_layout": 7.0, "light_and_floor": 6.0, "price_per_sqm": 7.0, "proximity": 8.0, "garden": 6.0, "mamad": 0.0}},
  "overall_score": 7.3,
  "highlights": ["...","..."],
  "red_flags": ["..."],
  "telegram_message": "..."
}}
"""


def _get_price_baseline(city: str, listing_type: str = "rent") -> tuple[int, int]:
    baselines = PRICE_BASELINES_BUY if listing_type == "buy" else PRICE_BASELINES_RENT
    city_lower = city.lower().strip()
    for key, val in baselines.items():
        if key in city_lower or city_lower in key:
            return val
    return baselines["default"]


def _extract_json(text: str) -> dict:
    text = re.sub(r"```(?:json)?\s*", "", text)
    text = re.sub(r"```", "", text)
    m = re.search(r"\{.*\}", text, re.DOTALL)
    if m:
        return json.loads(m.group())
    raise ValueError(f"No JSON in synthesis response: {text[:200]}")


async def synthesize(
    listing: RawListing,
    vision: VisionAnalysis,
    proximity_minutes: int | None,
    proximity_name: str | None,
    profile: dict,
    weights: dict,
    client=None,  # kept for backward compatibility, unused
) -> ScoredListing:
    """Produce a ScoredListing using Claude CLI for scoring and message generation."""
    # Use built area for price/sqm if available (more accurate than total including garden)
    effective_sqm = listing.built_sqm or listing.size_sqm
    price_per_sqm = round(listing.price / effective_sqm) if effective_sqm else 0
    price_min_sqm, price_max_sqm = _get_price_baseline(listing.city, listing.listing_type or "rent")

    listing_dict = {
        "url": listing.url,
        "title": listing.title,
        "price": listing.price,
        "rooms": listing.rooms,
        "size_sqm": listing.size_sqm,
        "built_sqm": listing.built_sqm,
        "garden_sqm": listing.garden_sqm,
        "has_mamad": listing.has_mamad,
        "is_renovated": listing.is_renovated,
        "floor": listing.floor,
        "total_floors": listing.total_floors,
        "address": listing.address,
        "neighborhood": listing.neighborhood,
        "city": listing.city,
        "description": (listing.description or "")[:400],
        "listing_type": listing.listing_type,
        "duplicate_urls": listing.duplicate_urls,
    }
    vision_dict = {
        "renovation_score": vision.renovation_score,
        "renovation_reasoning": vision.renovation_reasoning,
        "kitchen_open_plan": vision.kitchen_open_plan,
        "kitchen_size_estimate": vision.kitchen_size_estimate,
        "living_room_connected": vision.living_room_connected,
        "light_quality_score": vision.light_quality_score,
        "light_reasoning": vision.light_reasoning,
        "photo_counts": {k: len(v) for k, v in vision.classified_photos.items()},
    }

    user_msg = SYNTHESIS_USER_TEMPLATE.format(
        profile_name=profile.get("name", ""),
        city=listing.city,
        listing_type=listing.listing_type or "rent",
        price_min_sqm=price_min_sqm,
        price_max_sqm=price_max_sqm,
        listing_json=json.dumps(listing_dict, ensure_ascii=False, indent=2),
        vision_json=json.dumps(vision_dict, ensure_ascii=False, indent=2),
        proximity_minutes=proximity_minutes if proximity_minutes is not None else "unknown",
        proximity_name=proximity_name or "POI",
        weights_json=json.dumps(weights, indent=2),
        price_per_sqm=price_per_sqm,
    )

    data: dict = {}
    for attempt in range(2):
        try:
            text = await call_llm(user_prompt=user_msg, system_prompt=SYNTHESIS_SYSTEM)
            data = _extract_json(text)
            break
        except Exception as e:
            logger.warning("Synthesis attempt %d failed: %s", attempt + 1, e)

    subscores = data.get("subscores", {})
    overall_score = float(data.get("overall_score", 0.0))
    highlights = data.get("highlights", [])
    red_flags = data.get("red_flags", [])
    telegram_message = data.get("telegram_message", f"🏠 {listing.title}\n📊 Score: {overall_score}/10\n🔗 {listing.url}")

    return ScoredListing(
        listing=listing,
        vision=vision,
        subscores=subscores,
        overall_score=overall_score,
        highlights=highlights,
        red_flags=red_flags,
        telegram_message=telegram_message,
        proximity_minutes=proximity_minutes,
    )

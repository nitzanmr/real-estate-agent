"""Text pre-filter using Claude Sonnet — eliminates listings before vision API calls."""
from __future__ import annotations

import json
import logging
import re

from models import RawListing
from utils.llm_client import call_llm

logger = logging.getLogger(__name__)

PREFILTER_SYSTEM = """
You are a real estate listing screener. Given a listing's text details and search constraints,
decide whether the listing is worth proceeding with for full AI vision analysis.

Also parse the description carefully to extract the true built area and any garden/porch/balcony area.
The listed size_sqm may be total area (built + garden) or just built — read the description to clarify.

Respond with ONLY valid JSON in this exact format:
{
  "proceed": true,
  "reason": "",
  "built_sqm": null,
  "garden_sqm": null,
  "has_mamad": null,
  "is_renovated": null
}

- built_sqm: the net built area in sqm extracted from the description. null if not mentioned.
- garden_sqm: total outdoor area (garden + porch/balcony) in sqm extracted from description. null if not mentioned.
- If the description says e.g. "80 בנוי + 40 גינה" then built_sqm=80, garden_sqm=40.
- If description only mentions total with no breakdown, set built_sqm to size_sqm and garden_sqm to null.
- has_mamad: true if the description explicitly mentions a ממ"ד / mamad (מרחב מוגן דירתי / protected security room). false if explicitly absent. null if not mentioned at all.
- is_renovated: true if the description indicates the apartment is renovated or new condition (keywords: משופץ, שופץ, מחודש, חדש לחלוטין, כחדש, נוצץ, מטופח). false if it indicates it needs renovation (keywords: לשיפוץ, דורש שיפוץ, ניתן לשיפוץ, ישן, מיושן, במצב ירוד). null if renovation state is not mentioned.
"""

PREFILTER_USER_TEMPLATE = """
Search profile: {profile_name}
Constraints: {rooms_min}–{rooms_max} rooms, price {price_min}–{price_max} ILS, min size {size_min} sqm built

Listing:
- Title: {title}
- Price: {price} ILS
- Rooms: {rooms}
- Size (as listed): {size_sqm} sqm
- Floor: {floor}
- Address: {address}
- Description: {description}

Instructions:
1. Parse the description to find actual built area, garden/porch area, ממ"ד (mamad), and renovation state.
2. Check hard constraints (rooms, price, built size).
3. Flag obvious red flags: needs full renovation, ground floor only, spam/placeholder, clearly wrong data.

Garden/porch, mamad, and renovation state are NOT hard requirements — just extract them accurately so scoring can reward them.
For renovation: look for Hebrew keywords like משופץ/שופץ/מחודש/כחדש (renovated) or לשיפוץ/דורש שיפוץ/ישן (needs work).

Respond with JSON only.
"""


def _extract_json(text: str) -> dict:
    text = re.sub(r"```(?:json)?\s*", "", text)
    text = re.sub(r"```", "", text)
    m = re.search(r"\{.*\}", text, re.DOTALL)
    if m:
        return json.loads(m.group())
    raise ValueError(f"No JSON in prefilter response: {text[:200]}")


async def prefilter_listing(
    listing: RawListing,
    profile: dict,
    client=None,  # kept for backward compatibility, unused
) -> tuple[bool, str, int | None, int | None, bool | None, bool | None]:
    """Check listing against hard constraints using Claude CLI.

    Also parses built area, garden/porch area, mamad presence, and renovation state.

    Returns:
        (proceed, reason, built_sqm, garden_sqm, has_mamad, is_renovated)
    """
    user_msg = PREFILTER_USER_TEMPLATE.format(
        profile_name=profile.get("name", ""),
        rooms_min=profile.get("rooms_min", 3),
        rooms_max=profile.get("rooms_max", 4),
        price_min=profile.get("price_min", 0),
        price_max=profile.get("price_max", 99999),
        size_min=profile.get("size_min", 0),
        title=listing.title or "(no title)",
        price=listing.price,
        rooms=listing.rooms,
        size_sqm=listing.size_sqm,
        floor=listing.floor if listing.floor is not None else "unknown",
        address=listing.address or "(unknown)",
        description=(listing.description or "")[:600],
    )

    for attempt in range(2):
        try:
            text = await call_llm(user_prompt=user_msg, system_prompt=PREFILTER_SYSTEM)
            data = _extract_json(text)
            built = data.get("built_sqm")
            garden = data.get("garden_sqm")
            mamad = data.get("has_mamad")
            renovated = data.get("is_renovated")
            return (
                bool(data.get("proceed", True)),
                data.get("reason", ""),
                int(built) if built is not None else None,
                int(garden) if garden is not None else None,
                bool(mamad) if mamad is not None else None,
                bool(renovated) if renovated is not None else None,
            )
        except Exception as e:
            logger.warning("Prefilter attempt %d failed: %s", attempt + 1, e)

    # Default to proceeding if Claude is unavailable
    return True, "prefilter unavailable", None, None, None, None

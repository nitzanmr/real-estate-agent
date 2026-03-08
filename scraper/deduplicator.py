"""Cross-site deduplication: detect the same apartment listed on both Yad2 and Madlan."""
from __future__ import annotations

import logging
import re

from models import RawListing

logger = logging.getLogger(__name__)

# Tolerance for price matching (within 5%)
PRICE_TOLERANCE = 0.05
# Tolerance for size matching (within 10 sqm)
SIZE_TOLERANCE = 10
# Tolerance for rooms matching (exact half-room increments)
ROOMS_TOLERANCE = 0.5


def _normalise_address(addr: str) -> str:
    """Strip noise and normalise Hebrew address for fuzzy matching."""
    addr = addr.strip().lower()
    # Remove floor/apartment numbers
    addr = re.sub(r"\d+", "", addr)
    # Remove punctuation
    addr = re.sub(r"[,.\-/]", " ", addr)
    return re.sub(r"\s+", " ", addr).strip()


def _prices_match(a: int, b: int) -> bool:
    if a == 0 or b == 0:
        return False
    diff = abs(a - b) / max(a, b)
    return diff <= PRICE_TOLERANCE


def _likely_duplicate(a: RawListing, b: RawListing) -> bool:
    """Return True if two listings from different sites appear to be the same apartment."""
    if a.site == b.site:
        return False
    if a.city and b.city and a.city != b.city:
        return False
    if not _prices_match(a.price, b.price):
        return False
    if abs(a.rooms - b.rooms) > ROOMS_TOLERANCE:
        return False
    if a.size_sqm and b.size_sqm and abs(a.size_sqm - b.size_sqm) > SIZE_TOLERANCE:
        return False
    # If addresses are non-empty, do a rough token overlap check
    if a.address and b.address:
        na = set(_normalise_address(a.address).split())
        nb = set(_normalise_address(b.address).split())
        if na and nb:
            overlap = len(na & nb) / max(len(na), len(nb))
            if overlap < 0.3:
                return False
    return True


def deduplicate(listings: list[RawListing]) -> list[RawListing]:
    """Merge duplicates across sites. Keep the listing with more photos.

    Returns a deduplicated list where merged listings have `duplicate_urls` populated.
    """
    yad2 = [l for l in listings if l.site == "yad2"]
    madlan = [l for l in listings if l.site == "madlan"]

    merged_madlan_ids: set[str] = set()
    result: list[RawListing] = []

    for a in yad2:
        match: RawListing | None = None
        for b in madlan:
            if b.listing_id in merged_madlan_ids:
                continue
            if _likely_duplicate(a, b):
                match = b
                break

        if match:
            merged_madlan_ids.add(match.listing_id)
            # Keep the one with more photos
            primary, secondary = (a, match) if len(a.photo_urls) >= len(match.photo_urls) else (match, a)
            primary.duplicate_urls = [secondary.url]
            # Merge photos if primary has fewer than 10
            if len(primary.photo_urls) < 10:
                for url in secondary.photo_urls:
                    if url not in primary.photo_urls:
                        primary.photo_urls.append(url)
            primary.photo_urls = primary.photo_urls[:20]
            logger.debug("Merged duplicate: %s ↔ %s", a.listing_id, match.listing_id)
            result.append(primary)
        else:
            result.append(a)

    # Add unmatched Madlan listings
    for b in madlan:
        if b.listing_id not in merged_madlan_ids:
            result.append(b)

    logger.info("Deduplication: %d yad2 + %d madlan → %d unique", len(yad2), len(madlan), len(result))
    return result

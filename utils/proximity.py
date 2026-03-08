"""Estimate travel time (minutes) from a listing address to known locations.

Uses geopy geodesic distance as a proxy. Assumes ~30 km/h average urban speed.
For accurate travel times, replace with Google Maps Distance Matrix API.
"""
from __future__ import annotations

import logging

from geopy.geocoders import Nominatim
from geopy.distance import geodesic

logger = logging.getLogger(__name__)

_geocoder = Nominatim(user_agent="real-estate-agent/1.0")
_cache: dict[str, tuple[float, float] | None] = {}

AVG_SPEED_KMH = 30  # urban average


def _geocode(address: str) -> tuple[float, float] | None:
    if address in _cache:
        return _cache[address]
    try:
        loc = _geocoder.geocode(address, timeout=10)
        result = (loc.latitude, loc.longitude) if loc else None
    except Exception as e:
        logger.warning("Geocoding failed for %r: %s", address, e)
        result = None
    _cache[address] = result
    return result


def estimate_minutes(listing_address: str, target_address: str) -> int | None:
    """Return estimated travel minutes between two addresses, or None if geocoding fails."""
    origin = _geocode(listing_address)
    dest = _geocode(target_address)
    if origin is None or dest is None:
        return None
    dist_km = geodesic(origin, dest).km
    minutes = int((dist_km / AVG_SPEED_KMH) * 60)
    return max(1, minutes)


def closest_location(listing_address: str, locations: list[dict]) -> tuple[str, int] | None:
    """Return (location_name, minutes) for the nearest proximity location, or None."""
    best: tuple[str, int] | None = None
    for loc in locations:
        minutes = estimate_minutes(listing_address, loc["address"])
        if minutes is not None:
            if best is None or minutes < best[1]:
                best = (loc["name"], minutes)
    return best

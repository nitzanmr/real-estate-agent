"""Shared data model dataclasses for the real estate agent pipeline."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime


@dataclass
class RawListing:
    site: str                       # "yad2" | "madlan"
    listing_id: str                 # site-native ID
    url: str
    title: str
    price: int                      # monthly rent or sale price in ILS
    rooms: float                    # supports 3.5
    size_sqm: int
    floor: int | None
    total_floors: int | None
    address: str
    neighborhood: str
    city: str
    description: str
    photo_urls: list[str]           # all listing photos
    listing_type: str               # "rent" | "sale"
    search_profile: str             # name of the search profile that found this
    scraped_at: datetime = field(default_factory=datetime.utcnow)
    duplicate_urls: list[str] = field(default_factory=list)  # alternate site URLs if deduped
    built_sqm: int | None = None    # built area parsed from description (may differ from size_sqm)
    garden_sqm: int | None = None   # garden/porch area parsed from description
    has_mamad: bool | None = None   # ממ"ד (protected security room) mentioned in description
    is_renovated: bool | None = None  # True=renovated, False=needs renovation, None=unknown


@dataclass
class VisionAnalysis:
    classified_photos: dict[str, list[str]]   # room_type -> [urls]
    renovation_score: float                    # 1–5
    renovation_reasoning: str
    kitchen_open_plan: bool
    kitchen_size_estimate: str                 # "small" | "medium" | "large"
    living_room_connected: bool
    light_quality_score: float                 # 1–5
    light_reasoning: str


@dataclass
class ScoredListing:
    listing: RawListing
    vision: VisionAnalysis
    subscores: dict[str, float]     # per-category scores 0–10
    overall_score: float            # weighted final score 0–10
    highlights: list[str]           # 2–3 best things
    red_flags: list[str]            # 1–2 concerns
    telegram_message: str
    proximity_minutes: int | None

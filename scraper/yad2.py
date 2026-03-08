"""Yad2 scraper via the Playwright MCP sidecar.

Navigates Yad2 search results using browser_navigate / browser_evaluate
through the Playwright MCP server — no playwright Python library required.
"""
from __future__ import annotations

import asyncio
import logging
import os
import random
from datetime import datetime

from models import RawListing
from utils.playwright_mcp_client import PlaywrightMCPSession

logger = logging.getLogger(__name__)

# City name → Yad2 numeric city ID
# Loaded from YAD2_CITY_IDS env var: "תל אביב:5000,רמת גן:8600,..."
_DEFAULT_CITY_IDS = "תל אביב:5000,רמת גן:8600,גבעתיים:6300,פתח תקווה:7900,חולון:6800,בת ים:6200"

def _load_city_ids() -> dict[str, str]:
    raw = os.environ.get("YAD2_CITY_IDS", _DEFAULT_CITY_IDS)
    result: dict[str, str] = {}
    for pair in raw.split(","):
        pair = pair.strip()
        if ":" in pair:
            name, city_id = pair.split(":", 1)
            result[name.strip()] = city_id.strip()
    return result

CITY_IDS: dict[str, str] = _load_city_ids()

# JS that extracts listing data from the current Yad2 results page.
# Anchors on listing links (/realestate/item/{region}/{id}) which are reliable.
_EXTRACT_JS = """
() => {
  const seen = new Set();
  const results = [];
  const links = Array.from(document.querySelectorAll('a[href*="/realestate/item/"]'));

  for (const link of links) {
    const href = link.getAttribute('href') || '';
    // Listing ID is the last path segment before query string
    const id = href.split('?')[0].split('/').filter(Boolean).pop();
    if (!id || id.length < 4 || seen.has(id)) continue;
    seen.add(id);

    const text = (link.textContent || '').replace(/[\\u200e\\u200f]/g, '');

    // Price: ₪ 4,300
    const priceMatch = text.match(/₪\\s*([\\d,]+)/);
    const price = priceMatch ? parseInt(priceMatch[1].replace(/,/g, '')) : 0;

    // Rooms: "3 חדרים" or "3.5 חדרים"
    const roomsMatch = text.match(/([\\d.]+)\\s*חדרים/);
    const rooms = roomsMatch ? parseFloat(roomsMatch[1]) : 0;

    // Size: "62 מ״ר"
    const sizeMatch = text.match(/(\\d+)\\s*מ[״"]/);
    const size_sqm = sizeMatch ? parseInt(sizeMatch[1]) : 0;

    // Floor: "קומה 3"
    const floorMatch = text.match(/קומה\\s*[\\u200e\\u200f]*(\\d+)/);
    const floor = floorMatch ? parseInt(floorMatch[1]) : null;

    // Photos — images may be in a sibling/parent card element, not inside the <a>
    // Walk up to find the listing card container, then collect all imgs within it
    let card = link;
    for (let i = 0; i < 5; i++) {
      if (!card.parentElement) break;
      card = card.parentElement;
      // Stop at a container that looks like a card or list item
      const cls = (card.className || '').toLowerCase();
      if (cls.includes('item') || cls.includes('card') || cls.includes('listing') ||
          card.tagName === 'LI' || card.tagName === 'ARTICLE') break;
    }
    const imgs = Array.from(card.querySelectorAll('img'));
    const photo_urls = imgs
      .map(i => i.getAttribute('src') || i.getAttribute('data-src') || i.getAttribute('data-lazy-src') || '')
      .filter(s => s && s.startsWith('http') && !s.endsWith('.svg') &&
                   !s.includes('placeholder') && !s.includes('logo') &&
                   (s.includes('/photos/') || s.includes('/images/') || s.includes('img') ||
                    s.includes('.jpg') || s.includes('.jpeg') || s.includes('.webp')))
      .slice(0, 20);

    // Address from h2 heading: "רחוב X\\nדירה, שכונה, עיר\\n3 חדרים • קומה X • XX מ״ר"
    const h = link.querySelector('h2, h3');
    const headText = h ? h.textContent.replace(/[\\u200e\\u200f]/g, '').trim() : '';
    const headParts = headText.split(/[\\n•]/).map(s => s.trim()).filter(Boolean);
    const street = headParts[0] || '';
    const address = headParts.slice(0, 2).join(', ');

    results.push({
      listing_id: id,
      href: href.split('?')[0],
      title: headText,
      price,
      rooms,
      size_sqm,
      floor,
      total_floors: null,
      address,
      description: '',
      photo_urls,
    });
  }

  return results.filter(l => l.price > 0 || l.rooms > 0);
}
"""

_TOTAL_PAGES_JS = """
() => {
  // Check for any button/link with text "2" — indicates multiple pages exist
  const els = Array.from(document.querySelectorAll('button, a, li'));
  return els.some(el => el.textContent.trim() === '2');
}
"""

_HAS_NEXT_JS = """
() => {
  const byLabel = Array.from(document.querySelectorAll('[aria-label]'))
    .find(el => (el.getAttribute('aria-label') || '').includes('הבא') && !el.disabled);
  if (byLabel) return true;
  if (document.querySelector('a[rel="next"]')) return true;
  return false;
}
"""

_CLICK_NEXT_JS = """
() => {
  const byLabel = Array.from(document.querySelectorAll('[aria-label]'))
    .find(el => (el.getAttribute('aria-label') || '').includes('הבא') && !el.disabled);
  if (byLabel) { byLabel.click(); return true; }
  const byRel = document.querySelector('a[rel="next"]');
  if (byRel) { byRel.click(); return true; }
  return false;
}
"""


_GALLERY_PHOTOS_JS = """
() => {
  const gallery = document.querySelector('[data-testid*="gallery"]');
  if (!gallery) return [];
  const imgs = Array.from(gallery.querySelectorAll('img'));
  return imgs
    .map(i => (i.getAttribute('src') || '').split('?')[0])
    .filter(s => s && s.startsWith('https://img.yad2.co.il') &&
                 (s.endsWith('.jpg') || s.endsWith('.jpeg') || s.endsWith('.webp')))
    .slice(0, 20);
}
"""

_DESCRIPTION_JS = """
() => {
  // Try common description containers on Yad2 detail pages
  const selectors = [
    '[data-testid="description"]',
    '[class*="description"]',
    '[class*="Description"]',
    '[class*="item-description"]',
    'section[class*="info"] p',
  ];
  for (const sel of selectors) {
    const el = document.querySelector(sel);
    if (el && el.innerText && el.innerText.trim().length > 10) {
      return el.innerText.trim().slice(0, 800);
    }
  }
  return '';
}
"""


async def fetch_listing_detail(url: str) -> tuple[list[str], str]:
    """Navigate to a Yad2 listing detail page and return (photos, description)."""
    try:
        async with PlaywrightMCPSession() as pw:
            await pw.navigate(url)
            await asyncio.sleep(2.5)
            photos = await pw.evaluate(_GALLERY_PHOTOS_JS)
            description = await pw.evaluate(_DESCRIPTION_JS)
            photos = [p for p in (photos or []) if p]
            description = description or ""
            if photos:
                logger.info("[yad2] Fetched %d gallery photos from %s", len(photos), url)
            if description:
                logger.debug("[yad2] Fetched description (%d chars) from %s", len(description), url)
            return photos, description
    except Exception as e:
        logger.warning("[yad2] Failed to fetch detail from %s: %s", url, e)
    return [], ""


async def fetch_listing_photos(url: str) -> list[str]:
    """Navigate to a Yad2 listing detail page and return all gallery photos."""
    photos, _ = await fetch_listing_detail(url)
    return photos


def _build_url(profile: dict) -> str:
    city_id = CITY_IDS.get(profile.get("city", ""), "5000")
    rooms_min = profile.get("rooms_min", 3)
    rooms_max = profile.get("rooms_max", 4)
    price_min = profile.get("price_min", 100)
    price_max = profile.get("price_max", 99999)
    base = "https://www.yad2.co.il/realestate/" + (
        "rent" if profile.get("type", "rent") == "rent" else "forsale"
    )
    return f"{base}?city={city_id}&rooms={rooms_min}-{rooms_max}&price={price_min}-{price_max}"


def _to_listing(raw: dict, profile: dict) -> RawListing | None:
    if not raw.get("listing_id"):
        return None
    href = raw.get("href", "")
    url = f"https://www.yad2.co.il{href}" if href.startswith("/") else href
    return RawListing(
        site="yad2",
        listing_id=f"yad2_{raw['listing_id']}",
        url=url,
        title=raw.get("title", ""),
        price=raw.get("price", 0),
        rooms=raw.get("rooms", 0.0),
        size_sqm=raw.get("size_sqm", 0),
        floor=raw.get("floor"),
        total_floors=raw.get("total_floors"),
        address=raw.get("address", ""),
        neighborhood="",
        city=profile.get("city", ""),
        description=raw.get("description", ""),
        photo_urls=raw.get("photo_urls", []),
        listing_type=profile.get("type", "rent"),
        search_profile=profile.get("name", ""),
        scraped_at=datetime.utcnow(),
    )


async def scrape_yad2(profile: dict) -> list[RawListing]:
    """Scrape Yad2 via the Playwright MCP server.

    Uses a single persistent SSE session so browser state (page, cookies,
    scroll position) is retained across all tool calls.
    """
    results: list[RawListing] = []
    start_url = _build_url(profile)
    profile_name = profile.get("name", "unknown")
    logger.info("[yad2] Scraping profile=%r url=%s", profile_name, start_url)

    try:
        async with PlaywrightMCPSession() as pw:
            await pw.navigate(start_url)
            await asyncio.sleep(random.uniform(2.0, 3.5))

            # Check for bot-protection challenges (Cloudflare, ShieldSquare/perfdrive)
            snap = await pw.snapshot()
            bot_signals = ["checking your browser", "cf-challenge", "perfdrive.com", "shieldsquare", "captcha"]
            if any(sig in snap.lower() for sig in bot_signals):
                logger.warning("[yad2] Bot protection detected — waiting 10s for challenge to clear")
                await asyncio.sleep(10)
                snap = await pw.snapshot()
                if any(sig in snap.lower() for sig in bot_signals):
                    logger.error("[yad2] Bot protection not resolved — skipping profile")
                    return results

            page_num = 1
            while page_num <= 20:
                await pw.scroll(400)
                await asyncio.sleep(0.7)
                await pw.scroll(800)
                await asyncio.sleep(0.7)

                raw_listings = await pw.evaluate(_EXTRACT_JS)
                if not isinstance(raw_listings, list):
                    logger.warning("[yad2] Unexpected evaluate result on page %d", page_num)
                    break

                logger.info("[yad2] Page %d: %d raw listings", page_num, len(raw_listings))
                if not raw_listings:
                    break

                for raw in raw_listings:
                    listing = _to_listing(raw, profile)
                    if listing:
                        results.append(listing)
                        logger.debug("[yad2] Listing %s: %d photos", listing.listing_id, len(listing.photo_urls))

                if page_num == 1:
                    has_multiple = await pw.evaluate(_TOTAL_PAGES_JS)
                    if not has_multiple:
                        logger.info("[yad2] Only one page of results — stopping pagination")
                        break
                has_next = await pw.evaluate(_HAS_NEXT_JS)
                if not has_next:
                    break
                await pw.evaluate(_CLICK_NEXT_JS)
                page_num += 1
                await asyncio.sleep(random.uniform(2.0, 3.5))

    except Exception as e:
        logger.error("[yad2] Scraper failed: %s", e, exc_info=True)

    logger.info("[yad2] Done: %d listings for profile=%r", len(results), profile_name)
    return results

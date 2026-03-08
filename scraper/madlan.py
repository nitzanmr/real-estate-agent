"""Madlan scraper via the Playwright MCP sidecar.

Navigates Madlan search results using browser_navigate / browser_evaluate
through the Playwright MCP server — no playwright Python library required.
"""
from __future__ import annotations

import asyncio
import logging
import random
from datetime import datetime

from models import RawListing
from utils.playwright_mcp_client import PlaywrightMCPSession

logger = logging.getLogger(__name__)

CITY_SLUGS: dict[str, str] = {
    "תל אביב": "tel-aviv",
    "רמת גן": "ramat-gan",
    "גבעתיים": "givatayim",
    "פתח תקווה": "petah-tikva",
    "חולון": "holon",
    "בת ים": "bat-yam",
    "הרצליה": "herzliya",
    "הוד השרון": "hod-hasharon",
    "כפר סבא": "kfar-saba",
}

_EXTRACT_JS = """
() => {
  const cardSelectors = [
    '[class*="ListingItem"]',
    '[class*="listing-card"]',
    '[class*="PropertyCard"]',
    '[data-listing-id]',
    'article'
  ];

  let cards = [];
  for (const sel of cardSelectors) {
    cards = Array.from(document.querySelectorAll(sel));
    if (cards.length > 0) break;
  }

  const getText = (card, ...sels) => {
    for (const s of sels) {
      const el = card.querySelector(s);
      if (el && el.textContent.trim()) return el.textContent.trim();
    }
    return '';
  };

  return cards.slice(0, 60).map(card => {
    const link = card.querySelector('a[href*="/listing/"]') || card.querySelector('a[href]');
    const href = link ? link.getAttribute('href') : '';
    const idMatch = href.match(/\\/listing\\/([^/?#]+)/);
    const listingId = idMatch ? idMatch[1] : href.slice(-20);

    const priceText = getText(card,
      '[class*="price"]', '[class*="Price"]', '[class*="cost"]'
    );
    const price = parseInt(priceText.replace(/[^\\d]/g, '')) || 0;

    // Madlan often puts rooms/size inline — scan full card text
    const fullText = card.textContent || '';

    const roomsMatch = fullText.match(/([\\d.]+)\\s*(?:חדרים|חד'|חד)/);
    const rooms = roomsMatch ? parseFloat(roomsMatch[1]) : 0;

    const sizeMatch = fullText.match(/(\\d+)\\s*מ"?ר/);
    const size_sqm = sizeMatch ? parseInt(sizeMatch[1]) : 0;

    const floorMatch = fullText.match(/קומה\\s+(\\d+)(?:\\s*\\/\\s*(\\d+))?/);
    const floor = floorMatch ? parseInt(floorMatch[1]) : null;
    const total_floors = (floorMatch && floorMatch[2]) ? parseInt(floorMatch[2]) : null;

    const address = getText(card,
      '[class*="address"]', '[class*="Address"]', '[class*="location"]', '[class*="Location"]'
    );

    const description = getText(card,
      '[class*="description"]', '[class*="Description"]', 'p'
    );

    const title = getText(card, 'h2', 'h3', '[class*="title"]', '[class*="Title"]');

    const imgs = Array.from(card.querySelectorAll('img[src], img[data-src]'));
    const photo_urls = imgs
      .map(i => i.getAttribute('src') || i.getAttribute('data-src') || '')
      .filter(s => s && !s.endsWith('.svg') && !s.includes('placeholder') && s.startsWith('http'))
      .slice(0, 20);

    return { listing_id: listingId, href, title, price, rooms, size_sqm, floor, total_floors, address, description, photo_urls };
  }).filter(l => l.price > 0 || l.rooms > 0);
}
"""

_HAS_NEXT_JS = """
() => {
  const sels = ['[aria-label="הבא"]', 'button[class*="next"]', 'a[class*="next"]', '[class*="nextPage"]'];
  for (const s of sels) {
    const el = document.querySelector(s);
    if (el && !el.disabled) return true;
  }
  return false;
}
"""

_CLICK_NEXT_JS = """
() => {
  const sels = ['[aria-label="הבא"]', 'button[class*="next"]', 'a[class*="next"]', '[class*="nextPage"]'];
  for (const s of sels) {
    const el = document.querySelector(s);
    if (el && !el.disabled) { el.click(); return true; }
  }
  return false;
}
"""


def _build_url(profile: dict) -> str:
    city = profile.get("city", "תל אביב")
    slug = CITY_SLUGS.get(city, city.lower().replace(" ", "-"))
    listing_type = profile.get("type", "rent")
    rooms_min = profile.get("rooms_min", 3)
    rooms_max = profile.get("rooms_max", 4)
    price_min = profile.get("price_min", 100)
    price_max = profile.get("price_max", 99999)
    base = "for-rent" if listing_type == "rent" else "for-sale"
    return (
        f"https://www.madlan.co.il/{base}/{slug}"
        f"?price={price_min}-{price_max}&rooms={rooms_min}-{rooms_max}"
    )


def _to_listing(raw: dict, profile: dict) -> RawListing | None:
    if not raw.get("listing_id"):
        return None
    href = raw.get("href", "")
    url = f"https://www.madlan.co.il{href}" if href.startswith("/") else href
    return RawListing(
        site="madlan",
        listing_id=f"madlan_{raw['listing_id']}",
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


async def scrape_madlan(profile: dict) -> list[RawListing]:
    """Scrape Madlan via the Playwright MCP server.

    Uses a single persistent SSE session so browser state is retained
    across all tool calls within a scraping run.
    """
    results: list[RawListing] = []
    start_url = _build_url(profile)
    profile_name = profile.get("name", "unknown")
    logger.info("[madlan] Scraping profile=%r url=%s", profile_name, start_url)

    try:
        async with PlaywrightMCPSession() as pw:
            await pw.navigate(start_url)
            await asyncio.sleep(random.uniform(2.0, 3.5))

            page_num = 1
            while True:
                await pw.scroll(400)
                await asyncio.sleep(0.7)
                await pw.scroll(800)
                await asyncio.sleep(0.7)

                raw_listings = await pw.evaluate(_EXTRACT_JS)
                if not isinstance(raw_listings, list):
                    logger.warning("[madlan] Unexpected evaluate result on page %d", page_num)
                    break

                logger.info("[madlan] Page %d: %d raw listings", page_num, len(raw_listings))
                if not raw_listings:
                    break

                for raw in raw_listings:
                    listing = _to_listing(raw, profile)
                    if listing:
                        results.append(listing)

                has_next = await pw.evaluate(_HAS_NEXT_JS)
                if not has_next:
                    break
                await pw.evaluate(_CLICK_NEXT_JS)
                page_num += 1
                await asyncio.sleep(random.uniform(2.0, 3.5))

    except Exception as e:
        logger.error("[madlan] Scraper failed: %s", e, exc_info=True)

    logger.info("[madlan] Done: %d listings for profile=%r", len(results), profile_name)
    return results

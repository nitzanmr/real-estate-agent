"""Main entry point — APScheduler loop wiring all pipeline stages."""
from __future__ import annotations

import asyncio
import logging
import sys
from pathlib import Path

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from dotenv import load_dotenv

load_dotenv()

# ---------------------------------------------------------------------------
# Logging setup
# ---------------------------------------------------------------------------
LOG_PATH = Path(__file__).parent / "data" / "agent.log"
LOG_PATH.parent.mkdir(parents=True, exist_ok=True)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)-8s %(name)s — %(message)s",
    handlers=[
        logging.FileHandler(str(LOG_PATH), encoding="utf-8"),
        logging.StreamHandler(sys.stdout),
    ],
)
logger = logging.getLogger("main")

# ---------------------------------------------------------------------------
# Imports (after logging is set up)
# ---------------------------------------------------------------------------
from cache.db import init_db, is_seen, mark_seen, get_stats
from models import RawListing
from scraper.yad2 import scrape_yad2, fetch_listing_detail, fetch_listing_photos
from scraper.madlan import scrape_madlan
from scraper.deduplicator import deduplicate
from vision.classifier import classify_photos
from vision.analyzer import analyze_listing
from analysis.prefilter import prefilter_listing
from analysis.synthesizer import synthesize
from notifications.telegram import send_listing
from utils.config_loader import load_config
from utils.proximity import closest_location


async def run_pipeline(config: dict) -> None:
    """Execute one full scrape → analyse → notify cycle."""
    logger.info("=== Pipeline run starting ===")
    stats = get_stats()
    logger.info("Cache: %d seen, %d sent", stats["total_seen"], stats["sent_to_telegram"])

    searches = config.get("searches", [])
    scoring_cfg = config.get("scoring", {})
    global_threshold = float(scoring_cfg.get("threshold", 6.0))
    weights = scoring_cfg.get("weights", {
        "renovation": 0.30,
        "kitchen_layout": 0.20,
        "light_and_floor": 0.15,
        "price_per_sqm": 0.20,
        "proximity": 0.15,
    })
    proximity_locations = config.get("proximity_locations", [])
    telegram_cfg = config.get("telegram", {})
    bot_token = telegram_cfg.get("bot_token", "")
    chat_id = telegram_cfg.get("chat_id", "")

    total_scraped = 0
    total_sent = 0

    for profile in searches:
        profile_name = profile.get("name", "unknown")
        threshold = float(
            profile.get("scoring_overrides", {}).get("threshold", global_threshold)
        )
        logger.info("--- Profile: %s (threshold %.1f) ---", profile_name, threshold)

        # Stage 1: Scrape
        yad2_listings: list[RawListing] = []
        madlan_listings: list[RawListing] = []

        try:
            yad2_listings = await scrape_yad2(profile)
        except Exception as e:
            logger.error("[yad2] Scraper exception for profile %s: %s", profile_name, e)

        try:
            madlan_listings = await scrape_madlan(profile)
        except Exception as e:
            logger.error("[madlan] Scraper exception for profile %s: %s", profile_name, e)

        all_listings = yad2_listings + madlan_listings

        if not all_listings:
            logger.warning("No listings scraped for profile %s — possible bot block", profile_name)
            continue

        # Stage 2: Deduplicate
        unique_listings = deduplicate(all_listings)
        total_scraped += len(unique_listings)
        logger.info("Profile %s: %d unique listings after dedup", profile_name, len(unique_listings))

        max_new = int(profile.get("max_new_per_run", scoring_cfg.get("max_new_per_run", 30)))
        new_processed = 0

        for listing in unique_listings:
            if new_processed >= max_new:
                logger.info(
                    "Profile %s: max_new_per_run=%d reached — remaining listings deferred to next run",
                    profile_name, max_new,
                )
                break

            lid = listing.listing_id

            # Skip if already seen
            if is_seen(lid):
                logger.debug("Skipping seen listing: %s", lid)
                continue

            new_processed += 1
            try:
                # Stage 3: Fetch detail page so prefilter sees real description (מרפסת, גינה, ממ"ד…)
                if listing.site == "yad2" and listing.url:
                    full_photos, detail_desc = await fetch_listing_detail(listing.url)
                    if full_photos:
                        listing.photo_urls = full_photos
                    if detail_desc and not listing.description:
                        listing.description = detail_desc

                # Stage 3b: Text pre-filter (now has real description)
                proceed, reason, built_sqm, garden_sqm, has_mamad, is_renovated = await prefilter_listing(listing, profile)
                if built_sqm is not None:
                    listing.built_sqm = built_sqm
                if garden_sqm is not None:
                    listing.garden_sqm = garden_sqm
                if has_mamad is not None:
                    listing.has_mamad = has_mamad
                if is_renovated is not None:
                    listing.is_renovated = is_renovated
                if not proceed:
                    logger.info("Pre-filtered %s: %s", lid, reason)
                    mark_seen(lid, score=None, sent=False)
                    continue

                # Stage 4: Photo classification — propagates on failure
                try:
                    classified = await classify_photos(listing.photo_urls)
                except Exception as vision_err:
                    logger.warning(
                        "Image recognition failed for %s (%s) — stopping profile, will retry next run",
                        lid, vision_err,
                    )
                    break  # leave listing unseen so next run retries it

                # Stage 5: Vision analysis
                vision = await analyze_listing(classified)

                # Proximity
                prox_result = closest_location(listing.address, proximity_locations) if listing.address else None
                prox_minutes = prox_result[1] if prox_result else None
                prox_name = prox_result[0] if prox_result else None

                # Stage 6: Score synthesis
                scored = await synthesize(
                    listing=listing,
                    vision=vision,
                    proximity_minutes=prox_minutes,
                    proximity_name=prox_name,
                    profile=profile,
                    weights=weights,
                )

                logger.info(
                    "Listing %s scored %.1f/10 (threshold %.1f)",
                    lid, scored.overall_score, threshold,
                )

                # Stage 7: Notify if above threshold
                sent = False
                if scored.overall_score >= threshold and bot_token and chat_id:
                    sent = await send_listing(scored, bot_token, chat_id)
                    if sent:
                        total_sent += 1

                mark_seen(lid, score=scored.overall_score, sent=sent)

            except Exception as e:
                logger.error("Pipeline error for listing %s: %s", lid, e, exc_info=True)
                # Still mark as seen so we don't retry endlessly on a broken listing
                mark_seen(lid, score=None, sent=False)

    logger.info("=== Pipeline complete: %d scraped, %d sent ===", total_scraped, total_sent)


async def _run_scheduler(config: dict) -> None:
    interval_minutes = int(config.get("scheduler", {}).get("interval_minutes", 60))
    logger.info("Starting scheduler (interval=%d min)", interval_minutes)

    scheduler = AsyncIOScheduler()
    scheduler.add_job(
        run_pipeline,
        "interval",
        minutes=interval_minutes,
        args=[config],
        id="pipeline",
        next_run_time=__import__("datetime").datetime.utcnow(),  # run immediately on start
    )
    scheduler.start()

    try:
        while True:
            await asyncio.sleep(3600)
    except (KeyboardInterrupt, SystemExit, asyncio.CancelledError):
        logger.info("Shutting down scheduler")
        scheduler.shutdown()


def main() -> None:
    config = load_config()
    init_db()

    try:
        asyncio.run(_run_scheduler(config))
    except (KeyboardInterrupt, SystemExit):
        pass


if __name__ == "__main__":
    main()

"""Telegram notification sender using python-telegram-bot."""
from __future__ import annotations

import logging

import telegram
from telegram.constants import ParseMode

from models import ScoredListing

logger = logging.getLogger(__name__)


async def send_listing(
    scored: ScoredListing,
    bot_token: str,
    chat_id: str,
) -> bool:
    """Send a scored listing to the Telegram chat.

    Sends the best interior photo as image with caption if available,
    otherwise sends as a plain text message.

    Returns True on success, False on failure.
    """
    bot = telegram.Bot(token=bot_token)
    message_text = scored.telegram_message

    # Pick best interior photo (prefer kitchen or living_room)
    best_photo: str | None = None
    classified = scored.vision.classified_photos if scored.vision else {}
    for room_type in ["kitchen", "living_room", "bedroom", "bathroom"]:
        photos = classified.get(room_type, [])
        if photos:
            best_photo = photos[0]
            break
    if not best_photo and scored.listing.photo_urls:
        best_photo = scored.listing.photo_urls[0]

    try:
        if best_photo:
            await bot.send_photo(
                chat_id=chat_id,
                photo=best_photo,
                caption=message_text,
                parse_mode=ParseMode.HTML,
            )
        else:
            await bot.send_message(
                chat_id=chat_id,
                text=message_text,
                parse_mode=ParseMode.HTML,
                disable_web_page_preview=False,
            )
        logger.info("Sent listing %s to Telegram (score=%.1f)", scored.listing.listing_id, scored.overall_score)
        return True
    except telegram.error.TelegramError as e:
        logger.error("Telegram send failed for %s: %s", scored.listing.listing_id, e)
        return False


async def send_test_message(bot_token: str, chat_id: str, text: str = "Real estate agent is running!") -> bool:
    """Send a simple test message to verify bot configuration."""
    bot = telegram.Bot(token=bot_token)
    try:
        await bot.send_message(chat_id=chat_id, text=text)
        logger.info("Test message sent successfully")
        return True
    except telegram.error.TelegramError as e:
        logger.error("Test message failed: %s", e)
        return False

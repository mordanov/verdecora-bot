import os
import json
import asyncio
import logging
import hashlib
import time
import aiohttp
from html import unescape
import re

from telegram import Bot, Update
from telegram.constants import ParseMode
from telegram.error import TelegramError
from telegram.ext import Application, CommandHandler, ContextTypes

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
)
logger = logging.getLogger(__name__)

TELEGRAM_TOKEN = os.environ["TELEGRAM_TOKEN"]
CHAT_ID = os.environ["CHAT_ID"]
CHECK_INTERVAL = int(os.environ.get("CHECK_INTERVAL", "300"))  # seconds
API_URL = "https://www.eventos-verdecora.link/front/mostrarEventosAbajo/28"

STATE_FILE = "/data/seen_events.json"

next_check_at: float = 0.0


def load_seen_events() -> set:
    try:
        with open(STATE_FILE) as f:
            return set(json.load(f))
    except (FileNotFoundError, json.JSONDecodeError):
        return set()


def save_seen_events(seen: set):
    os.makedirs(os.path.dirname(STATE_FILE), exist_ok=True)
    with open(STATE_FILE, "w") as f:
        json.dump(list(seen), f)


def strip_html(text: str) -> str:
    """Strip HTML tags and decode entities, truncate long descriptions."""
    text = unescape(text)
    text = re.sub(r"<[^>]+>", "", text)
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) > 300:
        text = text[:300] + "…"
    return text


def format_event(event: dict) -> str:
    name = event.get("nombre_evento", "Unknown event")
    store = event.get("nombre_tienda", "")
    address = event.get("address", "")
    date = event.get("fecha_evento", "")
    time_start = event.get("hora_ini_evento", "")
    time_end = event.get("hora_fin_evento", "")
    tipo = event.get("nombre_tipo", "")
    pvp = event.get("pvp")
    pvpclub = event.get("pvpclub")
    plazas = event.get("plazas", 0)
    aforo = event.get("aforo", 0)
    nivel = event.get("nivel", "")
    duracion = event.get("duracion", "")
    impartido = event.get("impartido", "")
    descripcion = strip_html(event.get("descripcion", ""))
    map_url = event.get("url_mapa", "")

    if aforo and aforo > 0:
        free_spots = f"🪑 Spots: {plazas}/{aforo} free"
    elif event.get("plazas_agotadas") == "1":
        free_spots = "❌ Sold out"
    else:
        free_spots = "✅ Free entry"

    price_line = ""
    if pvp:
        price_line = f"💶 Price: {pvp}€"
        if pvpclub:
            price_line += f" (Club: {pvpclub}€)"

    lines = [
        f"🌿 *{name}*",
        f"📍 {store} — {address}" if store else f"📍 {address}",
        f"📅 {date}  🕐 {time_start}–{time_end}",
    ]
    if tipo:
        lines.append(f"🏷 Type: {tipo}")
    if nivel:
        lines.append(f"📊 Level: {nivel.capitalize()}")
    if duracion:
        lines.append(f"⏱ Duration: {duracion}")
    if impartido:
        lines.append(f"👤 Teacher: {impartido}")
    if price_line:
        lines.append(price_line)
    lines.append(free_spots)
    if descripcion:
        lines.append(f"\n_{descripcion}_")
    if map_url:
        lines.append(f"\n[📍 Open in Maps]({map_url})")

    return "\n".join(lines)


async def fetch_events(session: aiohttp.ClientSession) -> list:
    try:
        async with session.get(
            API_URL, timeout=aiohttp.ClientTimeout(total=30)
        ) as resp:
            resp.raise_for_status()
            data = await resp.json(content_type=None)
            result = data.get("result")
            if result and isinstance(result, list):
                return result
            return []
    except Exception as e:
        logger.error(f"Failed to fetch events: {e}")
        return []


def event_id(event: dict) -> str:
    """Stable ID for an event — prefer id_ev, fall back to hash of key fields."""
    if ev_id := event.get("id_ev"):
        return str(ev_id)
    key = (
        f"{event.get('id_evento')}_{event.get('fecha_evento')}_{event.get('id_tienda')}"
    )
    return hashlib.md5(key.encode()).hexdigest()


async def notify(bot: Bot, event: dict):
    text = format_event(event)
    img_url: str = event.get("url_img", "")
    try:
        if img_url:
            await bot.send_photo(
                chat_id=CHAT_ID,
                photo=img_url,
                caption=text,
                parse_mode=ParseMode.MARKDOWN,
            )
        else:
            await bot.send_message(
                chat_id=CHAT_ID,
                text=text,
                parse_mode=ParseMode.MARKDOWN,
                disable_web_page_preview=False,
            )
        logger.info(f"Notified: {event.get('nombre_evento')} [{event_id(event)}]")
    except TelegramError as e:
        logger.error(f"Telegram send error: {e}")


async def time_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    remaining = max(0, next_check_at - time.monotonic())
    minutes, seconds = divmod(int(remaining), 60)
    if minutes:
        text = f"⏳ Next check in {minutes}m {seconds}s"
    else:
        text = f"⏳ Next check in {seconds}s"
    await update.message.reply_text(text)


async def check_loop(bot: Bot):
    global next_check_at
    seen = load_seen_events()
    logger.info(
        f"Bot started. Poll interval: {CHECK_INTERVAL}s. Known events: {len(seen)}"
    )

    first_run = len(seen) == 0

    async with aiohttp.ClientSession() as session:
        while True:
            events = await fetch_events(session)
            logger.info(f"Fetched {len(events)} event(s)")

            new_events = [e for e in events if event_id(e) not in seen]

            if first_run:
                for e in events:
                    seen.add(event_id(e))
                save_seen_events(seen)
                logger.info(f"First run: seeded {len(seen)} existing events.")
                first_run = False
            else:
                if new_events:
                    logger.info(f"Found {len(new_events)} new event(s), notifying…")
                    for event in new_events:
                        await notify(bot, event)
                        seen.add(event_id(event))
                    save_seen_events(seen)
                else:
                    logger.info("No new events.")

            next_check_at = time.monotonic() + CHECK_INTERVAL
            await asyncio.sleep(CHECK_INTERVAL)


async def main():
    app = Application.builder().token(TELEGRAM_TOKEN).build()
    app.add_handler(CommandHandler("time", time_command))

    async with app:
        await app.start()
        await app.updater.start_polling()
        await check_loop(app.bot)


if __name__ == "__main__":
    asyncio.run(main())

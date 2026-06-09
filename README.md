# Verdecora Events Telegram Bot

A lightweight Python bot that periodically polls the Verdecora events API and sends Telegram notifications whenever new events appear at store #28.

---

## How It Works

```
┌─────────────────┐        every N seconds        ┌──────────────────────────────┐
│   Docker/VDS    │ ──── GET /mostrarEventosAbajo ─▶  eventos-verdecora.link API  │
│   (bot.py)      │ ◀──── JSON { result: [...] } ──  (store ID 28)               │
└────────┬────────┘                                └──────────────────────────────┘
         │ new events only
         ▼
┌─────────────────┐
│  Telegram API   │  sendPhoto / sendMessage
│  (your chat)    │
└─────────────────┘
```

1. The bot fetches the URL on startup and every `CHECK_INTERVAL` seconds.
2. It tracks which events have already been announced using a persistent JSON file (`/data/seen_events.json`).
3. On the **first run**, existing events are silently seeded — no flood of old notifications.
4. Every subsequent run only sends messages for events whose `id_ev` has not been seen before.
5. If the event has an image (`url_img`), it is sent as a Telegram photo with a caption. Otherwise a text message is sent.

---

## Project Structure

```
verdecora-bot/
├── bot.py              # Main application
├── requirements.txt    # Python dependencies
├── Dockerfile          # Container image definition
├── docker-compose.yml  # Deployment configuration
├── .env.example        # Environment variable template
└── .gitignore
```

---

## Prerequisites

- A Linux VDS/VPS with Docker and Docker Compose installed
- A Telegram bot token (from [@BotFather](https://t.me/BotFather))
- The Telegram `chat_id` of the channel/group/user to notify

---

## Setup

### 1. Create a Telegram Bot

1. Open Telegram, search for **@BotFather** and start a conversation.
2. Send `/newbot`, follow the prompts, and copy the **token** you receive.
3. Add the bot to your target chat (channel or group) and give it permission to post.

### 2. Get your Chat ID

**For a private chat with yourself:**
- Message your bot, then open:
  `https://api.telegram.org/bot<YOUR_TOKEN>/getUpdates`
- Look for `"chat":{"id": 123456789}`.

**For a group or channel:**
- Add [@userinfobot](https://t.me/userinfobot) to the chat.
- It will report the chat ID (usually a negative number like `-1001234567890`).
- Remove @userinfobot afterwards.

### 3. Deploy on VDS

```bash
# 1. Copy the project to your server
scp -r verdecora-bot/ user@your-vds:/opt/verdecora-bot

# 2. SSH into the server
ssh user@your-vds
cd /opt/verdecora-bot

# 3. Create your environment file
cp .env.example .env
nano .env   # fill in TELEGRAM_TOKEN and CHAT_ID

# 4. Build and start
docker compose up -d --build

# 5. Verify it's running
docker compose logs -f
```

---

## Environment Variables

| Variable | Required | Default | Description |
|---|---|---|---|
| `TELEGRAM_TOKEN` | ✅ | — | Bot token from BotFather |
| `CHAT_ID` | ✅ | — | Target chat/channel/user ID |
| `CHECK_INTERVAL` | ❌ | `300` | Poll interval in seconds |

### Choosing CHECK_INTERVAL

| Value | Frequency | Use case |
|---|---|---|
| `60` | Every minute | Events change frequently |
| `300` | Every 5 min | Good default balance |
| `900` | Every 15 min | Low-traffic, respectful to API |
| `3600` | Every hour | Minimal load |

---

## Docker Compose Reference

The `docker-compose.yml` mounts a named volume `bot-data` to `/data` inside the container. This is where `seen_events.json` is persisted across container restarts.

```yaml
services:
  verdecora-bot:
    build: .
    restart: unless-stopped     # Auto-restart on crash or server reboot
    environment:
      - TELEGRAM_TOKEN=${TELEGRAM_TOKEN}
      - CHAT_ID=${CHAT_ID}
      - CHECK_INTERVAL=${CHECK_INTERVAL:-300}
    volumes:
      - bot-data:/data           # State persistence
```

---

## Managing the Bot

```bash
# View live logs
docker compose logs -f

# Stop the bot
docker compose down

# Restart
docker compose restart

# Rebuild after code changes
docker compose up -d --build

# Inspect persisted state
docker run --rm -v verdecora-bot_bot-data:/data alpine cat /data/seen_events.json
```

### Resetting seen events (re-notify all current events)

```bash
docker compose down
docker run --rm -v verdecora-bot_bot-data:/data alpine rm /data/seen_events.json
docker compose up -d
```

---

## Notification Format

Each new event sends a message like this:

```
🌿 EVENTO PREMIUM Crea tu propio Terrario
📍 Parquesur — Centro Comercial Parquesur, Avda. Gran Bretaña, 28916, Leganés
📅 2026-06-12  🕐 18:30–20:00
🏷 Type: Formativo
📊 Level: Principiante
⏱ Duration: 1h y media
👤 Teacher: Sandra GREEN ART
💶 Price: 45€ (Club: 30€)
🪑 Spots: 0/12 free

_Un taller práctico para amantes de las plantas y la creatividad…_

📍 Open in Maps
```

If the event has a photo, it is sent as the message thumbnail.

---

## API Response Reference

The bot reads `response["result"]` from the JSON payload at:

```
GET https://www.eventos-verdecora.link/front/mostrarEventosAbajo/28
```

**Empty response** (no events active):
```json
{ "result": null, "response": false }
```

**Active events**:
```json
{ "result": [ { "id_ev": "3790", "nombre_evento": "...", ... } ], "response": true }
```

Key fields used per event:

| Field | Used for |
|---|---|
| `id_ev` | Deduplication key |
| `nombre_evento` | Event title |
| `nombre_tienda` / `address` | Location |
| `fecha_evento` / `hora_ini_evento` / `hora_fin_evento` | Date & time |
| `nombre_tipo` | Category (Formativo, Adopción, …) |
| `pvp` / `pvpclub` | Pricing |
| `aforo` / `plazas` | Capacity |
| `nivel` / `duracion` / `impartido` | Workshop details |
| `descripcion` | HTML description (stripped) |
| `url_img` | Event photo |
| `url_mapa` | Google Maps link |

---

## Troubleshooting

### Bot starts but sends no messages
- Check logs: `docker compose logs -f`
- Confirm `CHAT_ID` is correct and the bot is a member of the chat.
- Delete `seen_events.json` to force re-notification (see reset instructions above).

### `Unauthorized` error
- Your `TELEGRAM_TOKEN` is wrong. Regenerate it with `/token` in BotFather.

### `Chat not found` / `Forbidden`
- For channels: make sure the bot is added as an **administrator**.
- For groups: the bot must be a member, not just invited.

### No events appearing in the API
- The endpoint may return `null` outside of event periods. This is normal.
- Test manually: `curl https://www.eventos-verdecora.link/front/mostrarEventosAbajo/28`

### Container exits immediately
- Run `docker compose logs` and check for Python tracebacks.
- Most common cause: missing `TELEGRAM_TOKEN` or `CHAT_ID` environment variables.

---

## Security Notes

- Never commit `.env` to version control (it's in `.gitignore`).
- The bot token grants full control over your bot — treat it like a password.
- The `bot-data` volume is stored on the host at `/var/lib/docker/volumes/verdecora-bot_bot-data/`.

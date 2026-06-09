import hashlib
import json
import os
import sys
import tempfile
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

os.environ.setdefault("TELEGRAM_TOKEN", "test-token")
os.environ.setdefault("CHAT_ID", "123456")

import bot  # noqa: E402


# ---------------------------------------------------------------------------
# strip_html
# ---------------------------------------------------------------------------

class TestStripHtml:
    def test_removes_tags(self):
        assert bot.strip_html("<b>Hello</b>") == "Hello"

    def test_decodes_entities(self):
        # entities are decoded first, then the resulting tags are stripped
        assert bot.strip_html("&lt;b&gt;Hello&lt;/b&gt;") == "Hello"

    def test_collapses_whitespace(self):
        assert bot.strip_html("a  \n  b") == "a b"

    def test_truncates_long_text(self):
        long = "x" * 400
        result = bot.strip_html(long)
        assert len(result) == 301  # 300 chars + ellipsis
        assert result.endswith("…")

    def test_short_text_not_truncated(self):
        assert bot.strip_html("short") == "short"

    def test_empty_string(self):
        assert bot.strip_html("") == ""


# ---------------------------------------------------------------------------
# event_id
# ---------------------------------------------------------------------------

class TestEventId:
    def test_prefers_id_ev(self):
        event = {"id_ev": "42", "id_evento": "99"}
        assert bot.event_id(event) == "42"

    def test_falls_back_to_hash(self):
        event = {"id_evento": "10", "fecha_evento": "2024-01-01", "id_tienda": "5"}
        expected = hashlib.md5("10_2024-01-01_5".encode()).hexdigest()
        assert bot.event_id(event) == expected

    def test_hash_stable_across_calls(self):
        event = {"id_evento": "1", "fecha_evento": "2024-06-01", "id_tienda": "2"}
        assert bot.event_id(event) == bot.event_id(event)

    def test_missing_fields_produce_none_key(self):
        event = {}
        result = bot.event_id(event)
        expected = hashlib.md5("None_None_None".encode()).hexdigest()
        assert result == expected


# ---------------------------------------------------------------------------
# load_seen_events / save_seen_events
# ---------------------------------------------------------------------------

class TestSeenEventsIO:
    def test_save_and_load_roundtrip(self, tmp_path):
        state_file = tmp_path / "seen_events.json"
        with patch.object(bot, "STATE_FILE", str(state_file)):
            seen = {"abc", "def", "123"}
            bot.save_seen_events(seen)
            loaded = bot.load_seen_events()
        assert loaded == seen

    def test_load_returns_empty_set_when_file_missing(self, tmp_path):
        missing = str(tmp_path / "nonexistent.json")
        with patch.object(bot, "STATE_FILE", missing):
            assert bot.load_seen_events() == set()

    def test_load_returns_empty_set_on_corrupt_json(self, tmp_path):
        bad_file = tmp_path / "bad.json"
        bad_file.write_text("not-json")
        with patch.object(bot, "STATE_FILE", str(bad_file)):
            assert bot.load_seen_events() == set()

    def test_save_creates_parent_dirs(self, tmp_path):
        nested = tmp_path / "a" / "b" / "seen.json"
        with patch.object(bot, "STATE_FILE", str(nested)):
            bot.save_seen_events({"x"})
            assert nested.exists()


# ---------------------------------------------------------------------------
# format_event
# ---------------------------------------------------------------------------

class TestFormatEvent:
    def _base_event(self, **overrides):
        base = {
            "nombre_evento": "Test Event",
            "nombre_tienda": "Store Name",
            "address": "123 Street",
            "fecha_evento": "2024-06-01",
            "hora_ini_evento": "10:00",
            "hora_fin_evento": "12:00",
        }
        base.update(overrides)
        return base

    def test_contains_event_name(self):
        result = bot.format_event(self._base_event())
        assert "Test Event" in result

    def test_contains_store_and_address(self):
        result = bot.format_event(self._base_event())
        assert "Store Name" in result
        assert "123 Street" in result

    def test_sold_out_shown(self):
        result = bot.format_event(self._base_event(plazas_agotadas="1", aforo=0))
        assert "Sold out" in result

    def test_free_entry_shown(self):
        result = bot.format_event(self._base_event(aforo=0))
        assert "Free entry" in result

    def test_spots_shown_when_aforo_positive(self):
        result = bot.format_event(self._base_event(plazas=3, aforo=10))
        assert "3/10" in result

    def test_price_shown(self):
        result = bot.format_event(self._base_event(pvp="15.00"))
        assert "15.00" in result

    def test_club_price_shown(self):
        result = bot.format_event(self._base_event(pvp="20.00", pvpclub="15.00"))
        assert "Club:" in result

    def test_map_url_included(self):
        result = bot.format_event(self._base_event(url_mapa="https://maps.example.com"))
        assert "https://maps.example.com" in result

    def test_no_store_uses_address_only(self):
        event = self._base_event()
        event.pop("nombre_tienda")
        result = bot.format_event(event)
        assert "123 Street" in result

    def test_optional_fields_absent_when_empty(self):
        result = bot.format_event(self._base_event())
        assert "Level:" not in result
        assert "Duration:" not in result
        assert "Teacher:" not in result


# ---------------------------------------------------------------------------
# fetch_events
# ---------------------------------------------------------------------------

class TestFetchEvents:
    @pytest.mark.asyncio
    async def test_returns_result_list(self):
        events = [{"id_ev": "1"}, {"id_ev": "2"}]
        mock_response = AsyncMock()
        mock_response.raise_for_status = MagicMock()
        mock_response.json = AsyncMock(return_value={"result": events})
        mock_response.__aenter__ = AsyncMock(return_value=mock_response)
        mock_response.__aexit__ = AsyncMock(return_value=False)

        mock_session = MagicMock()
        mock_session.get = MagicMock(return_value=mock_response)

        result = await bot.fetch_events(mock_session)
        assert result == events

    @pytest.mark.asyncio
    async def test_returns_empty_on_missing_result_key(self):
        mock_response = AsyncMock()
        mock_response.raise_for_status = MagicMock()
        mock_response.json = AsyncMock(return_value={"other": "data"})
        mock_response.__aenter__ = AsyncMock(return_value=mock_response)
        mock_response.__aexit__ = AsyncMock(return_value=False)

        mock_session = MagicMock()
        mock_session.get = MagicMock(return_value=mock_response)

        result = await bot.fetch_events(mock_session)
        assert result == []

    @pytest.mark.asyncio
    async def test_returns_empty_on_exception(self):
        mock_session = MagicMock()
        mock_session.get = MagicMock(side_effect=Exception("network error"))

        result = await bot.fetch_events(mock_session)
        assert result == []

    @pytest.mark.asyncio
    async def test_returns_empty_when_result_not_list(self):
        mock_response = AsyncMock()
        mock_response.raise_for_status = MagicMock()
        mock_response.json = AsyncMock(return_value={"result": "not-a-list"})
        mock_response.__aenter__ = AsyncMock(return_value=mock_response)
        mock_response.__aexit__ = AsyncMock(return_value=False)

        mock_session = MagicMock()
        mock_session.get = MagicMock(return_value=mock_response)

        result = await bot.fetch_events(mock_session)
        assert result == []


# ---------------------------------------------------------------------------
# notify
# ---------------------------------------------------------------------------

class TestNotify:
    @pytest.mark.asyncio
    async def test_sends_photo_when_img_url_present(self):
        mock_bot = AsyncMock()
        event = {
            "nombre_evento": "Flower Workshop",
            "url_img": "https://example.com/img.jpg",
            "fecha_evento": "2024-06-01",
            "hora_ini_evento": "10:00",
            "hora_fin_evento": "12:00",
        }
        await bot.notify(mock_bot, event)
        mock_bot.send_photo.assert_awaited_once()
        mock_bot.send_message.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_sends_message_when_no_img_url(self):
        mock_bot = AsyncMock()
        event = {
            "nombre_evento": "Seminar",
            "fecha_evento": "2024-06-01",
            "hora_ini_evento": "10:00",
            "hora_fin_evento": "12:00",
        }
        await bot.notify(mock_bot, event)
        mock_bot.send_message.assert_awaited_once()
        mock_bot.send_photo.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_telegram_error_is_caught(self):
        from telegram.error import TelegramError

        mock_bot = AsyncMock()
        mock_bot.send_message = AsyncMock(side_effect=TelegramError("fail"))
        event = {
            "nombre_evento": "Event",
            "fecha_evento": "2024-06-01",
            "hora_ini_evento": "09:00",
            "hora_fin_evento": "10:00",
        }
        await bot.notify(mock_bot, event)  # must not raise

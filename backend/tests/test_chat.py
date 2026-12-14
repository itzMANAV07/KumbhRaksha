"""Tests for chat intent classification (M4)."""
import json
import pathlib
import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.chat.intent import classify_keywords, find_matching_zone_id

ZONES_GEOJSON = pathlib.Path(__file__).resolve().parents[2] / "data" / "zones.geojson"

def test_crowd_status_en():
    assert classify_keywords("how is the crowd at ghat") == "crowd_status"

def test_crowd_status_hi():
    assert classify_keywords("घाट पर भीड़ कैसी है") == "crowd_status"

def test_divert():
    assert classify_keywords("where should I go to avoid crowd") == "divert"

def test_lost():
    assert classify_keywords("I lost my child near the ghat") == "lost_person"

def test_sos():
    from app.sos import is_sos
    assert is_sos("help") is True
    assert is_sos("बचाओ") is True
    assert is_sos("hello world") is False

def test_menu_fallback():
    assert classify_keywords("xyzzy") == "menu"

def test_ticket():
    assert classify_keywords("book snan pass for ghat") == "ticket"
    assert classify_keywords("स्नान पास चाहिए") == "ticket"

def test_facilities():
    assert classify_keywords("where is the nearest medical doctor and toilet") == "facilities"
    assert classify_keywords("पानी और शौचालय कहाँ है") == "facilities"

def test_language_switch():
    assert classify_keywords("switch language to hindi") == "language_switch"
    assert classify_keywords("বাংলা language") == "language_switch"


def test_zone_matching():
    from app.chat.intent import find_matching_zone_id
    assert find_matching_zone_id("How is the crowd at Har Ki Pauri?") == "har-ki-pauri"
    assert find_matching_zone_id("हर की पौड़ी पर कितनी भीड़ है?") == "har-ki-pauri"
    assert find_matching_zone_id("subhash ghat crowd") == "subhash-ghat"
    assert find_matching_zone_id("random text") is None


def test_sos_transliterated_and_regional():
    from app.sos import is_sos
    assert is_sos("bachao") is True
    assert is_sos("madad") is True
    assert is_sos("emergency!") is True
    assert is_sos("Emergency Help / SOS") is True
    assert is_sos("জরুরি সাহায্য") is True
    assert is_sos("मदत / आपत्कालीन") is True
    assert is_sos("મદદ / કટોકટી") is True
    assert is_sos("அவசர உதவி") is True


def test_website():
    assert classify_keywords("open live dashboard") == "website"
    assert classify_keywords("show live map & website") == "website"
    assert classify_keywords("वेबसाइट दिखाएं") == "website"
    assert classify_keywords("लाइव डैशबोर्ड खोलें") == "website"
    assert classify_keywords("লাইভ ড্যাশবোর্ড") == "website"


def test_intent_regression_false_positives_and_priority():
    assert classify_keywords("good morning") == "menu"
    assert classify_keywords("I need a coffee") == "menu"
    assert classify_keywords("passport lost") == "menu"
    assert classify_keywords("my child is lost near the station") == "lost_person"
    assert classify_keywords("where is the toilet") == "facilities"
    assert classify_keywords("how do I get a pass") == "ticket"
    assert classify_keywords("crowd at Moti Bazaar") == "crowd_status"


def test_removed_keywords_return_menu():
    for text in [
        "let us go",
        "turn off",
        "move ahead",
        "send link",
        "construction site",
        "bus stop",
        "train schedule",
        "stay here",
        "no problem",
        "food court",
        "time slot",
    ]:
        assert classify_keywords(text) == "menu", f"Expected menu for {text!r}"


def test_language_switch_and_unsubscribe_strict_rules():
    assert classify_keywords("change language") == "language_switch"
    assert classify_keywords("switch language") == "language_switch"
    assert classify_keywords("bhasha badlo") == "language_switch"
    assert classify_keywords("hindi") == "language_switch"
    assert classify_keywords("I speak english") == "menu"

    assert classify_keywords("stop") == "unsubscribe"
    assert classify_keywords("unsubscribe") == "unsubscribe"
    assert classify_keywords("stop alerts") == "unsubscribe"
    assert classify_keywords("cancel alerts") == "unsubscribe"
    assert classify_keywords("please stop talking") == "menu"

    # Priority order checks
    assert classify_keywords("lost person near toilet") == "lost_person"
    assert classify_keywords("found person near toilet") == "found_person"
    assert classify_keywords("avoid crowd") == "divert"


def test_every_geojson_zone_resolves_and_unknowns_are_none():
    raw = json.loads(ZONES_GEOJSON.read_text(encoding="utf-8"))
    for feature in raw["features"]:
        props = feature["properties"]
        assert find_matching_zone_id(props["name"]) == props["id"]
        assert find_matching_zone_id(props["id"]) == props["id"]

    assert find_matching_zone_id("crowd at Moti Bazaar") == "moti-bazaar"
    assert find_matching_zone_id("मोती बाजार में भीड़") == "moti-bazaar"
    assert find_matching_zone_id("railway road") == "railway-road"
    assert find_matching_zone_id("रेलवे रोड पर भीड़") == "railway-road"

    assert find_matching_zone_id("malviya ghat") is None
    assert find_matching_zone_id("bilkeshwar road") is None
    assert find_matching_zone_id("malviya") is None
    assert find_matching_zone_id("bilkeshwar") is None
    assert find_matching_zone_id("brahmakundal") is None


def test_zone_aliases_startup_validation_rejects_unknown_zone_id(tmp_path):
    from app.chat.intent import load_zone_aliases

    bad_aliases = tmp_path / "bad_aliases.json"
    bad_aliases.write_text(
        json.dumps({"malviya-ghat": ["Malviya Ghat"]}),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="malviya-ghat"):
        load_zone_aliases(aliases_path=bad_aliases, zones_path=ZONES_GEOJSON)


@pytest.mark.asyncio
async def test_chat_unknown_zone_vs_no_zone_top_3():
    from app.database import Base
    from app.models import Zone
    from app.risk import ZoneState, update_state
    from app.routers.chat import chat as chat_endpoint
    from app.schemas import ChatRequest
    from app.sim import engine as sim_engine

    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    session_maker = async_sessionmaker(engine, expire_on_commit=False)

    raw = json.loads(ZONES_GEOJSON.read_text(encoding="utf-8"))
    saved_states = dict(sim_engine.zone_state)
    try:
        async with session_maker() as db:
            sim_engine.zone_state.clear()
            # Give distinct densities so top-3 order is deterministic:
            # moti-bazaar (highest), railway-road, subhash-ghat, then the other 3
            densities = {
                "moti-bazaar": 3.5,
                "railway-road": 2.8,
                "subhash-ghat": 2.0,
                "har-ki-pauri": 1.2,
                "brahmakund": 0.6,
                "ganga-ghat-upper": 0.2,
            }
            for feature in raw["features"]:
                props = feature["properties"]
                zone = Zone(
                    id=props["id"],
                    name=props["name"],
                    area_m2=props["area_m2"],
                    capacity_assumed=props["capacity_assumed"],
                )
                zone.adjacency = props["adjacency"]
                zone.geometry = feature["geometry"]
                db.add(zone)

                count = int(props["area_m2"] * densities[props["id"]])
                st = ZoneState(
                    zone_id=props["id"],
                    count=count,
                    count_prev=count,
                    area_m2=props["area_m2"],
                    adjacency=props["adjacency"],
                )
                update_state(st)
                st.divert_to = None
                sim_engine.zone_state[props["id"]] = st
            await db.commit()

            # 1. Unknown named place -> clear message listing valid zones
            unknown_resp = await chat_endpoint(
                ChatRequest(chat_id="z-test", text="crowd at Malviya Ghat", language="en"),
                db,
            )
            assert unknown_resp.text.startswith("I could not find that zone. Zones: ")
            for feature in raw["features"]:
                assert feature["properties"]["name"] in unknown_resp.text

            # 2. Valid Moti Bazaar query -> returns Moti Bazaar, not Har Ki Pauri
            mb_resp = await chat_endpoint(
                ChatRequest(chat_id="z-test", text="crowd at Moti Bazaar", language="en"),
                db,
            )
            assert "Moti Bazaar" in mb_resp.text
            assert "Har Ki Pauri" not in mb_resp.text

            # 3. No zone named -> top 3 zones by density
            top3_resp = await chat_endpoint(
                ChatRequest(chat_id="z-test", text="check crowd", language="en"),
                db,
            )
            assert "Moti Bazaar" in top3_resp.text
            assert "Railway Road Entry" in top3_resp.text
            assert "Subhash Ghat" in top3_resp.text
            assert "Har Ki Pauri" not in top3_resp.text
            assert "Brahmakund" not in top3_resp.text
            assert "Ganga Ghat (Upper)" not in top3_resp.text
    finally:
        sim_engine.zone_state.clear()
        sim_engine.zone_state.update(saved_states)
        await engine.dispose()


def test_session_store_ttl_and_max_entries_eviction():
    from app.chat.sessions import SessionStore, session_store

    assert session_store.ttl_seconds == 2 * 60 * 60
    assert session_store.max_entries == 10_000

    now = [1000.0]
    store = SessionStore(ttl_seconds=7200, max_entries=3, clock=lambda: now[0])

    s1 = store.get_or_create("u1")
    s1["language"] = "hi"
    now[0] += 10
    store.get_or_create("u2")
    now[0] += 10
    store.get_or_create("u3")
    # Touch u1 so u2 becomes oldest
    now[0] += 10
    assert store.get_or_create("u1")["language"] == "hi"
    # Adding u4 evicts oldest (u2)
    now[0] += 10
    store.get_or_create("u4")
    assert "u2" not in store
    assert set(store.keys()) == {"u1", "u3", "u4"}

    # Advance past 2h TTL -> entries expire
    now[0] += 7201
    assert len(store) == 0


@pytest.mark.asyncio
async def test_chat_language_sticks_lite_and_full_mode_and_short_variants():
    from app.database import Base
    from app.models import Facility, Zone
    from app.risk import ZoneState, update_state
    from app.routers.chat import chat as chat_endpoint
    from app.schemas import ChatRequest
    from app.chat.sessions import session_store
    from app.sim import engine as sim_engine

    req_default = ChatRequest(chat_id="x", text="hi")
    assert req_default.language is None

    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    session_maker = async_sessionmaker(engine, expire_on_commit=False)

    raw = json.loads(ZONES_GEOJSON.read_text(encoding="utf-8"))
    fac_path = pathlib.Path(__file__).resolve().parents[2] / "data" / "facilities.json"
    fac_raw = json.loads(fac_path.read_text(encoding="utf-8"))

    saved_states = dict(sim_engine.zone_state)
    session_store.clear()
    try:
        async with session_maker() as db:
            sim_engine.zone_state.clear()
            for feature in raw["features"]:
                props = feature["properties"]
                zone = Zone(
                    id=props["id"],
                    name=props["name"],
                    area_m2=props["area_m2"],
                    capacity_assumed=props["capacity_assumed"],
                )
                zone.adjacency = props["adjacency"]
                zone.geometry = feature["geometry"]
                db.add(zone)
                st = ZoneState(
                    zone_id=props["id"],
                    count=int(props["area_m2"] * 2.6),
                    count_prev=int(props["area_m2"] * 2.0),
                    area_m2=props["area_m2"],
                    adjacency=props["adjacency"],
                )
                update_state(st)
                st.divert_to = "brahmakund" if props["id"] == "har-ki-pauri" else None
                sim_engine.zone_state[props["id"]] = st
            for fac in fac_raw["facilities"]:
                db.add(Facility(**fac))
            await db.commit()

            # Session language sticks when ChatRequest.language is omitted
            r_lang = await chat_endpoint(
                ChatRequest(chat_id="sticky-1", text="switch language to hindi"),
                db,
            )
            assert "हिन्दी" in r_lang.text
            r_crowd_hi = await chat_endpoint(
                ChatRequest(chat_id="sticky-1", text="crowd at Har Ki Pauri"),
                db,
            )
            assert "श्रद्धालु" in r_crowd_hi.text

            # /lite mode returns concise, non-truncated variants <= 200 chars with no buttons
            r_lite = await chat_endpoint(ChatRequest(chat_id="lite-1", text="/lite"), db)
            assert len(r_lite.text) <= 200 and r_lite.buttons is None

            r_crowd_lite = await chat_endpoint(
                ChatRequest(chat_id="lite-1", text="crowd at Har Ki Pauri"), db
            )
            assert len(r_crowd_lite.text) <= 200
            assert r_crowd_lite.buttons is None
            assert "Har Ki Pauri" in r_crowd_lite.text
            assert r_crowd_lite.text.endswith("[SIM]")

            r_divert_lite = await chat_endpoint(
                ChatRequest(chat_id="lite-1", text="divert route Har Ki Pauri"), db
            )
            assert len(r_divert_lite.text) <= 200
            assert r_divert_lite.buttons is None
            assert "Brahmakund" in r_divert_lite.text
            assert r_divert_lite.text.endswith("[SIM]")

            r_sos_lite = await chat_endpoint(
                ChatRequest(
                    chat_id="lite-1",
                    text="help",
                    lat=29.9250,
                    lon=78.0035,
                ),
                db,
            )
            assert len(r_sos_lite.text) <= 200
            assert r_sos_lite.buttons is None
            assert "112" in r_sos_lite.text

            # /full restores full mode with buttons
            r_full = await chat_endpoint(ChatRequest(chat_id="lite-1", text="/full"), db)
            assert r_full.buttons is not None
            r_crowd_full = await chat_endpoint(
                ChatRequest(chat_id="lite-1", text="crowd at Har Ki Pauri"), db
            )
            assert r_crowd_full.buttons is not None
            assert "[SIMULATED DATA]" in r_crowd_full.text
    finally:
        session_store.clear()
        sim_engine.zone_state.clear()
        sim_engine.zone_state.update(saved_states)
        await engine.dispose()


@pytest.mark.asyncio
async def test_subscribe_consent_unsubscribe_and_divert_no_global_fallback():
    from sqlalchemy import select
    from app.chat import service
    from app.chat.sessions import session_store
    from app.database import Base
    from app.models import Subscription, Zone
    from app.risk import ZoneState, update_state
    from app.sim import engine as sim_engine

    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    session_maker = async_sessionmaker(engine, expire_on_commit=False)

    raw = json.loads(ZONES_GEOJSON.read_text(encoding="utf-8"))
    saved_states = dict(sim_engine.zone_state)
    session_store.clear()
    try:
        async with session_maker() as db:
            sim_engine.zone_state.clear()
            for feature in raw["features"]:
                props = feature["properties"]
                zone = Zone(
                    id=props["id"],
                    name=props["name"],
                    area_m2=props["area_m2"],
                    capacity_assumed=props["capacity_assumed"],
                )
                zone.adjacency = props["adjacency"]
                zone.geometry = feature["geometry"]
                db.add(zone)

                # Har Ki Pauri & neighbors are red (divert_to=None), while Moti Bazaar (non-adjacent) is green
                density = 0.2 if props["id"] == "moti-bazaar" else 4.5
                st = ZoneState(
                    zone_id=props["id"],
                    count=int(props["area_m2"] * density),
                    count_prev=int(props["area_m2"] * density),
                    area_m2=props["area_m2"],
                    adjacency=props["adjacency"],
                )
                update_state(st)
                st.divert_to = None
                sim_engine.zone_state[props["id"]] = st
            await db.commit()

            # Divert when divert_to is None must NOT fall back globally to Moti Bazaar or Subhash Ghat
            div_reply = await service.handle_message(
                "web-div", "divert Har Ki Pauri", None, None, "web", db
            )
            assert (
                div_reply.text
                == "No safe adjacent zone right now. Stay where you are, follow marshal instructions, call 112 if in danger."
            )

            # Subscribe without zone -> asks 'Which zone?', then waits and persists on 'हां'
            r1 = await service.handle_message("web-sub", "subscribe", None, None, "web", db)
            assert "Which zone?" in r1.text

            r2 = await service.handle_message("web-sub", "Moti Bazaar", None, None, "web", db)
            assert "Moti Bazaar" in r2.text

            r3 = await service.handle_message("web-sub", "हां", None, None, "web", db)
            assert "Moti Bazaar" in r3.text
            rows = (
                await db.execute(select(Subscription).where(Subscription.chat_id == "web-sub"))
            ).scalars().all()
            assert len(rows) == 1 and rows[0].zone_id == "moti-bazaar"

            # Unsubscribe deletes row and replies 'Unsubscribed'
            r4 = await service.handle_message("web-sub", "unsubscribe", None, None, "web", db)
            assert r4.text == "Unsubscribed"
            rows_after = (
                await db.execute(select(Subscription).where(Subscription.chat_id == "web-sub"))
            ).scalars().all()
            assert rows_after == []

            # Subscribe directly with zone name on telegram channel & all consent variants
            for idx, word in enumerate(("yes", "y", "ok", "haan", "ha", "हां", "हाँ")):
                cid = f"tg-sub-{idx}"
                await service.handle_message(cid, "alert Ganga Ghat (Upper)", None, None, "telegram", db)
                await service.handle_message(cid, word, None, None, "telegram", db)
                sub_rows = (
                    await db.execute(select(Subscription).where(Subscription.chat_id == cid))
                ).scalars().all()
                assert len(sub_rows) == 1 and sub_rows[0].zone_id == "ganga-ghat-upper"
    finally:
        session_store.clear()
        sim_engine.zone_state.clear()
        sim_engine.zone_state.update(saved_states)
        await engine.dispose()


def test_dashboard_url_default_and_telegram_keyboard(monkeypatch):
    from app.adapters.telegram import _build_website_keyboard
    from app.chat import templates
    from app.config import Settings, is_public_url, settings

    for env_key in ("DASHBOARD_URL", "VERCEL_PROJECT_PRODUCTION_URL", "VERCEL_URL"):
        monkeypatch.delenv(env_key, raising=False)

    fresh = Settings(_env_file=None)
    assert fresh.dashboard_url == "http://localhost:5173"
    assert "kumbhraksha.org.in" not in fresh.dashboard_url

    assert is_public_url("http://localhost:5173") is False
    assert is_public_url("http://127.0.0.1:5173") is False
    assert is_public_url("https://kumbhraksha-demo.vercel.app") is True

    monkeypatch.setattr(settings, "dashboard_url", "http://localhost:5173")
    assert _build_website_keyboard("en") is None
    local_text, _ = templates.website_reply("en", dashboard_url=settings.dashboard_url)
    assert "http://localhost:5173" in local_text
    assert "kumbhraksha.org.in" not in local_text
    assert "button below" not in local_text

    monkeypatch.setattr(settings, "dashboard_url", "https://kumbhraksha-demo.vercel.app")
    kb = _build_website_keyboard("en")
    assert kb is not None
    assert kb.inline_keyboard[0][0].url == "https://kumbhraksha-demo.vercel.app"
    pub_text, _ = templates.website_reply("en", dashboard_url=settings.dashboard_url)
    assert "https://kumbhraksha-demo.vercel.app" in pub_text
    assert "button below" in pub_text


@pytest.mark.asyncio
async def test_telegram_website_localhost_sends_and_recovers_from_keyboard_error(monkeypatch):
    import asyncio
    from types import SimpleNamespace
    from unittest.mock import patch
    from telegram import InlineKeyboardMarkup, ReplyKeyboardMarkup
    from app.adapters import telegram as tg_adapter
    from app.chat.sessions import session_store
    from app.config import settings

    handlers = []

    class FakeUpdater:
        async def start_polling(self, **kwargs):
            return None

        async def stop(self):
            return None

    class FakeApp:
        def __init__(self):
            self.updater = FakeUpdater()

        def add_handler(self, handler):
            handlers.append(handler)

        def add_error_handler(self, handler):
            pass

        async def initialize(self):
            pass

        async def start(self):
            pass

        async def stop(self):
            pass

        async def shutdown(self):
            pass

    class FakeBuilder:
        def token(self, _):
            return self

        def build(self):
            return FakeApp()

    fake_app_cls = SimpleNamespace(builder=lambda: FakeBuilder())
    session_store.clear()

    with patch.dict("os.environ", {"TELEGRAM_BOT_TOKEN": "123456:fake-token"}), \
         patch("telegram.ext.Application", fake_app_cls):
        task = asyncio.create_task(tg_adapter.run_polling())
        try:
            while len(handlers) < 2:
                await asyncio.sleep(0.01)

            website_handler = next(
                h.callback for h in handlers if getattr(h, "commands", None) and "website" in h.commands
            )

            # 1) Localhost URL skips InlineKeyboardMarkup completely and uses persistent ReplyKeyboardMarkup
            monkeypatch.setattr(settings, "dashboard_url", "http://localhost:5173")
            sent_local = []

            async def capture_local(msg, reply_markup=None, **kwargs):
                sent_local.append((msg, reply_markup))

            update_local = SimpleNamespace(
                effective_chat=SimpleNamespace(id=555111),
                effective_user=SimpleNamespace(username="tester"),
                message=SimpleNamespace(text="/website", location=None, reply_text=capture_local),
                effective_message=None,
            )
            await website_handler(update_local, None)
            assert len(sent_local) == 1
            assert "http://localhost:5173" in sent_local[0][0]
            assert isinstance(sent_local[0][1], ReplyKeyboardMarkup)

            # 2) If Telegram rejects an inline URL button on custom_keyboard, _send falls back to default keyboard
            monkeypatch.setattr(settings, "dashboard_url", "https://bad-reject.example.com")
            sent_fallback = []

            async def reject_inline(msg, reply_markup=None, **kwargs):
                if isinstance(reply_markup, InlineKeyboardMarkup):
                    raise RuntimeError("BadRequest: Wrong HTTP URL")
                sent_fallback.append((msg, reply_markup))

            update_fallback = SimpleNamespace(
                effective_chat=SimpleNamespace(id=555112),
                effective_user=SimpleNamespace(username="tester"),
                message=SimpleNamespace(text="/website", location=None, reply_text=reject_inline),
                effective_message=None,
            )
            await website_handler(update_fallback, None)
            assert len(sent_fallback) == 1
            assert "https://bad-reject.example.com" in sent_fallback[0][0]
            assert isinstance(sent_fallback[0][1], ReplyKeyboardMarkup)
        finally:
            session_store.clear()
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass





import asyncio
from datetime import UTC, datetime
from types import SimpleNamespace

import httpx
import pytest
from telethon import errors, functions, types, utils

from app.config import Settings
from app.main import create_app
from app.telegram import Telegram


def make_video_message(
    chat_id: int,
    message_id: int,
    filename: str,
    caption: str = "",
    doc_id: int = 1000,
    size: int = 1024 * 1024,
):
    return SimpleNamespace(
        id=message_id,
        chat_id=chat_id,
        document=SimpleNamespace(id=doc_id, size=size, mime_type="video/x-matroska"),
        file=SimpleNamespace(name=filename, ext=".mkv"),
        raw_text=caption,
        date=datetime(2026, 2, 1, tzinfo=UTC),
    )


class SearchableClient:
    def __init__(self, dialogs, filters=None, messages=None, history=None, me_id=777001):
        self.dialogs = dialogs
        self.filters = filters or []
        self.messages = messages or {}
        self.history = history or {}
        self.me_id = me_id
        self.search_calls = []
        self.handlers = []
        self.delay = 0.0
        self.fail_with = None

    def is_connected(self):
        return True

    def add_event_handler(self, callback, event):
        self.handlers.append((callback, event))

    async def connect(self):
        pass

    async def disconnect(self):
        pass

    async def is_user_authorized(self):
        return True

    async def iter_dialogs(self):
        for dialog in self.dialogs:
            yield dialog

    async def get_entity(self, source):
        for dialog in self.dialogs:
            if dialog.id == source or getattr(dialog, "username", None) == source:
                return dialog.entity
        raise ValueError(f"Unknown entity {source}")

    async def get_input_entity(self, entity):
        return getattr(entity, "input_entity", entity)

    async def get_me(self):
        return types.User(id=self.me_id, access_hash=1)

    async def __call__(self, request):
        assert isinstance(request, functions.messages.GetDialogFiltersRequest)
        return types.messages.DialogFilters(filters=self.filters)

    async def iter_messages(self, entity, search=None, limit=None, **_kwargs):
        if self.delay:
            await asyncio.sleep(self.delay)
        if self.fail_with is not None:
            raise self.fail_with
        if search is None:
            pool = self.history.get(utils.get_peer_id(entity), []) if entity is not None else []
            for msg in pool[:limit]:
                yield msg
            return
        self.search_calls.append((entity, search, limit))
        query = search.casefold()
        if entity is None:
            pool = [msg for key, msgs in self.messages.items() if key is not None for msg in msgs]
            if None in self.messages:
                pool = self.messages[None]
        else:
            pool = self.messages.get(utils.get_peer_id(entity), [])
        count = 0
        for msg in pool:
            haystack = f"{msg.file.name} {msg.raw_text}".casefold()
            if all(token in haystack for token in query.split()):
                yield msg
                count += 1
                if limit and count >= limit:
                    break


def make_dialog(chat_id: int, name: str, *, is_channel=True, is_group=False, archived=False):
    if str(chat_id).startswith("-100"):
        raw_id = int(str(chat_id)[4:])
        input_entity = types.InputPeerChannel(raw_id, 999)
        entity = types.Channel(
            id=raw_id, title=name, photo=types.ChatPhotoEmpty(),
            date=datetime(2026, 1, 1, tzinfo=UTC),
        )
    else:
        raw_id = abs(chat_id)
        input_entity = types.InputPeerChat(raw_id)
        entity = types.Chat(
            id=raw_id, title=name, photo=types.ChatPhotoEmpty(),
            participants_count=5, date=datetime(2026, 1, 1, tzinfo=UTC), version=1,
        )
    return SimpleNamespace(
        id=chat_id, name=name, is_channel=is_channel, is_group=is_group,
        archived=archived, input_entity=input_entity, entity=entity,
    )


def install_mock_cinemeta(metadata):
    def handle(request):
        if request.url.path == "/meta/movie/tt0133093.json":
            return httpx.Response(200, json={"meta": {
                "name": "The Matrix", "releaseInfo": "1999",
                "poster": "https://example.com/matrix.jpg",
            }})
        if request.url.path == "/meta/series/tt0944947.json":
            return httpx.Response(200, json={"meta": {
                "name": "Game of Thrones", "releaseInfo": "2011-2019",
                "poster": "https://example.com/got.jpg",
            }})
        return httpx.Response(200, json={"metas": []})

    old_http = metadata.http
    metadata.http = httpx.AsyncClient(transport=httpx.MockTransport(handle))
    asyncio.get_running_loop().create_task(old_http.aclose())
    return metadata


async def test_folder_discovery_saved_messages_and_dynamic_on_message(tmp_path):
    ch1 = make_dialog(-1001111111111, "Movies One")
    ch2 = make_dialog(-1002222222222, "Movies Excluded")
    grp = make_dialog(-55555, "Family Group", is_channel=False, is_group=True)
    dm_user = SimpleNamespace(
        id=44444, name="Friend", is_channel=False, is_group=False,
        archived=False, input_entity=types.InputPeerUser(44444, 1),
        entity=types.User(id=44444),
    )
    filters = [
        types.DialogFilterDefault(),
        types.DialogFilter(
            id=2,
            title=types.TextWithEntities(text="Movies", entities=[]),
            pinned_peers=[types.InputPeerSelf(), ch1.input_entity],
            include_peers=[ch2.input_entity, types.InputPeerUser(44444, 1)],
            exclude_peers=[ch2.input_entity],
            broadcasts=False,
            groups=True,
        ),
    ]
    client = SearchableClient([ch1, ch2, grp, dm_user], filters=filters)
    settings = Settings(
        _env_file=None, telegram_api_id=123, telegram_api_hash="fake",
        telegram_folder="movies", telegram_saved_messages=True,
        data_dir=tmp_path, metadata_lookup=False,
    )

    def factory(cfg, db, metadata):
        tg = Telegram(cfg, db, metadata)
        tg.client = client
        return tg

    app = create_app(settings, factory)
    async with app.router.lifespan_context(app):
        tg = app.state.telegram
        assert set(tg.allowed_chats) == {-1001111111111, -55555, 777001}
        assert 44444 not in tg.allowed_chats
        assert -1002222222222 not in tg.allowed_chats

        # Dynamic folder update: remove group, add ch2.
        filters[1].groups = False
        filters[1].exclude_peers = []
        filters[1].include_peers = [ch2.input_entity]
        await tg.refresh_sources()
        assert set(tg.allowed_chats) == {-1001111111111, -1002222222222, 777001}

        # Live event handler checks self.entities dynamically and handles Saved Messages ID > 0.
        msg_saved = make_video_message(777001, 10, "Inception.2010.1080p.mkv", doc_id=501)
        msg_ignored = make_video_message(-1009999999999, 11, "Ignored.2020.mkv", doc_id=502)
        await tg.on_message(SimpleNamespace(chat_id=777001, message=msg_saved))
        await tg.on_message(SimpleNamespace(chat_id=-1009999999999, message=msg_ignored))
        assert await app.state.db.get_file(777001, 10) is not None
        assert await app.state.db.get_file(-1009999999999, 11) is None

        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as http:
            catalog = (await http.get("/catalog/movie/telegram.json")).json()["metas"]
            assert catalog[0]["id"] == "tg:777001:10"
            meta = (await http.get("/meta/movie/tg:777001:10.json")).json()
            assert meta["meta"]["name"] == "Inception"
            streams = (await http.get("/stream/movie/tg:777001:10.json")).json()["streams"]
            assert streams[0]["url"].endswith("/video/777001/10")


async def test_cross_catalog_live_search_movie_and_series_and_dedup(tmp_path):
    ch = make_dialog(-1001111111111, "Main Movies")
    wrong_year = make_video_message(
        -1001111111111, 1, "The.Matrix.2021.1080p.mkv", doc_id=101
    )
    right_movie = make_video_message(
        -1001111111111, 2, "The.Matrix.1999.1080p.H264.mkv", doc_id=102, size=2048
    )
    wrong_ep = make_video_message(
        -1001111111111, 3, "Game.of.Thrones.S01E03.1080p.mkv", doc_id=103
    )
    right_ep = make_video_message(
        -1001111111111, 4, "Game.of.Thrones.S01E02.1080p.mkv", doc_id=104, size=4096
    )
    client = SearchableClient(
        [ch],
        messages={ch.id: [wrong_year, right_movie, wrong_ep, right_ep]},
    )
    client.delay = 0.05
    settings = Settings(
        _env_file=None, telegram_api_id=123, telegram_api_hash="fake",
        telegram_chats="-1001111111111", telegram_live_search=True,
        data_dir=tmp_path, metadata_lookup=True,
    )

    def factory(cfg, db, metadata):
        tg = Telegram(cfg, db, install_mock_cinemeta(metadata))
        tg.client = client
        return tg

    app = create_app(settings, factory)
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as http:
            # Concurrent cross-catalog clicks for the same IMDb ID run one Telegram search.
            r1, r2 = await asyncio.gather(
                http.get("/stream/movie/tt0133093.json"),
                http.get("/stream/movie/tt0133093.json"),
            )
            assert r1.status_code == 200 and r2.status_code == 200
            streams = r1.json()["streams"]
            assert len(streams) == 1
            assert streams[0]["url"].endswith("/video/-1001111111111/2")
            assert len(client.search_calls) == 1

            # Subsequent call hits SQLite directly with zero additional Telegram search calls.
            r3 = await http.get("/stream/movie/tt0133093.json")
            assert len(r3.json()["streams"]) == 1
            assert len(client.search_calls) == 1

            # Cross-catalog click for a series episode triggers episode-specific search.
            ep_resp = await http.get("/stream/series/tt0944947:1:2.json")
            ep_streams = ep_resp.json()["streams"]
            assert len(ep_streams) == 1
            assert ep_streams[0]["url"].endswith("/video/-1001111111111/4")

            # Missing movie sets negative cache so immediate retry does not re-query Telegram.
            before_miss = len(client.search_calls)
            assert (await http.get("/stream/movie/tt8888888.json")).json() == {"streams": []}
            after_first_miss = len(client.search_calls)
            assert after_first_miss > before_miss
            assert (await http.get("/stream/movie/tt8888888.json")).json() == {"streams": []}
            assert len(client.search_calls) == after_first_miss


async def test_live_search_all_chats_preserves_catalog_and_overrides(tmp_path):
    primary = make_dialog(-1001111111111, "Primary")
    extra = make_dialog(-1003333333333, "Extra Joined")
    extra_movie = make_video_message(
        -1003333333333, 55, "The.Matrix.1999.2160p.mkv", doc_id=555, size=5000
    )
    client = SearchableClient(
        [primary, extra],
        messages={None: [extra_movie], extra.id: [extra_movie]},
    )
    settings = Settings(
        _env_file=None, telegram_api_id=123, telegram_api_hash="fake",
        telegram_chats="-1001111111111", telegram_live_search=True,
        telegram_search_all_chats=True, data_dir=tmp_path, metadata_lookup=True,
    )

    def factory(cfg, db, metadata):
        tg = Telegram(cfg, db, install_mock_cinemeta(metadata))
        tg.client = client
        return tg

    app = create_app(settings, factory)
    async with app.router.lifespan_context(app):
        # Pre-register manual override pointing message 55 to another IMDb ID; must survive.
        await app.state.db.set_override(-1003333333333, 55, "tt9999999", {"name": "Manual"})
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as http:
            # Should NOT map message 55 to tt0133093 because of manual override!
            assert (await http.get("/stream/movie/tt0133093.json")).json() == {"streams": []}
            # Clear override and test discovery in extra joined channel without catalog clutter.
            await app.state.db.execute("DELETE FROM overrides")
            app.state.telegram._negative_cache.clear()
            streams = (await http.get("/stream/movie/tt0133093.json")).json()["streams"]
            assert len(streams) == 1
            assert streams[0]["url"].endswith("/video/-1003333333333/55")
            catalog = (await http.get("/catalog/movie/telegram.json")).json()["metas"]
            assert catalog == []


async def test_live_search_resilience_on_timeout_and_floodwait(tmp_path):
    ch = make_dialog(-1001111111111, "Primary")
    client = SearchableClient([ch])
    settings = Settings(
        _env_file=None, telegram_api_id=123, telegram_api_hash="fake",
        telegram_chats="-1001111111111", telegram_live_search=True,
        live_search_timeout=0.05, data_dir=tmp_path, metadata_lookup=False,
    )

    def factory(cfg, db, metadata):
        tg = Telegram(cfg, db, metadata)
        tg.client = client
        return tg

    app = create_app(settings, factory)
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as http:
            client.delay = 0.2
            resp = await http.get("/stream/movie/tt0133093.json")
            assert resp.status_code == 200 and resp.json() == {"streams": []}

            client.delay = 0.0
            client.fail_with = errors.FloodWaitError(None, capture=30)
            resp2 = await http.get("/stream/movie/tt0133094.json")
            assert resp2.status_code == 200 and resp2.json() == {"streams": []}
            assert app.state.telegram._flood_until > 0
            # Subsequent click honors flood cooldown without calling Telegram.
            calls = len(client.search_calls)
            resp3 = await http.get("/stream/movie/tt0133095.json")
            assert resp3.status_code == 200 and resp3.json() == {"streams": []}
            assert len(client.search_calls) == calls


async def test_live_search_disabled_and_imdb_fallback_without_metadata(tmp_path):
    ch = make_dialog(-1001111111111, "Primary")
    caption_movie = make_video_message(
        -1001111111111, 77, "Some.Release.1080p.mkv", caption="Watch tt0133093", doc_id=777
    )
    client = SearchableClient([ch], messages={ch.id: [caption_movie]})
    settings_off = Settings(
        _env_file=None, telegram_api_id=123, telegram_api_hash="fake",
        telegram_chats="-1001111111111", telegram_live_search=False,
        data_dir=tmp_path / "off", metadata_lookup=False,
    )

    def factory(cfg, db, metadata):
        tg = Telegram(cfg, db, metadata)
        tg.client = client
        return tg

    app_off = create_app(settings_off, factory)
    async with app_off.router.lifespan_context(app_off):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app_off), base_url="http://test"
        ) as http:
            assert (await http.get("/stream/movie/tt0133093.json")).json() == {"streams": []}
            assert client.search_calls == []

    # With live search enabled and metadata_lookup=False, searching by raw IMDb ID still finds it.
    settings_on = Settings(
        _env_file=None, telegram_api_id=123, telegram_api_hash="fake",
        telegram_chats="-1001111111111", telegram_live_search=True,
        data_dir=tmp_path / "on", metadata_lookup=False,
    )
    app_on = create_app(settings_on, factory)
    async with app_on.router.lifespan_context(app_on):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app_on), base_url="http://test"
        ) as http:
            streams = (await http.get("/stream/movie/tt0133093.json")).json()["streams"]
            assert len(streams) == 1
            assert streams[0]["url"].endswith("/video/-1001111111111/77")


async def test_folder_chatlist_and_missing_sources_validation(tmp_path):
    ch = make_dialog(-1001111111111, "Shared List Channel")
    filters = [
        types.DialogFilterChatlist(
            id=3,
            title=types.TextWithEntities(text="SharedMovies", entities=[]),
            pinned_peers=[],
            include_peers=[ch.input_entity],
        )
    ]
    client = SearchableClient([ch], filters=filters)
    settings = Settings(
        _env_file=None, telegram_api_id=123, telegram_api_hash="fake",
        telegram_folder="SharedMovies", data_dir=tmp_path / "ok", metadata_lookup=False,
    )

    def factory(cfg, db, metadata):
        tg = Telegram(cfg, db, metadata)
        tg.client = client
        return tg

    app = create_app(settings, factory)
    async with app.router.lifespan_context(app):
        assert app.state.telegram.allowed_chats == [-1001111111111]

    empty_settings = Settings(
        _env_file=None, telegram_api_id=123, telegram_api_hash="fake",
        data_dir=tmp_path / "empty", metadata_lookup=False,
    )
    empty_app = create_app(empty_settings, factory)
    with pytest.raises(RuntimeError, match="TELEGRAM_CHATS"):
        async with empty_app.router.lifespan_context(empty_app):
            pass

import asyncio
import json
import logging
import time
from contextlib import suppress
from datetime import UTC, datetime
from pathlib import Path

from fastapi import HTTPException
from telethon import TelegramClient, errors, events, functions, types, utils

from app.config import Settings
from app.database import Database
from app.metadata import Metadata, matches_target, parse_filename

log = logging.getLogger(__name__)
VIDEO_EXTENSIONS = {".mkv", ".mp4", ".avi", ".mov", ".webm", ".m4v", ".ts"}
MIME_TYPES = {".mkv": "video/x-matroska", ".mp4": "video/mp4", ".m4v": "video/mp4"}


def _dialog_filter_title(item) -> str:
    title = getattr(item, "title", "")
    return str(getattr(title, "text", title)).strip()


def _safe_peer_id(peer) -> int | None:
    if isinstance(peer, types.InputPeerSelf):
        return None
    try:
        return utils.get_peer_id(peer)
    except (TypeError, ValueError):
        return None


def make_client(settings: Settings) -> TelegramClient:
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    return TelegramClient(
        settings.session_path, settings.telegram_api_id,
        settings.telegram_api_hash.get_secret_value(),
        flood_sleep_threshold=0, request_retries=2,
    )


class Telegram:
    def __init__(self, settings: Settings, db: Database, metadata: Metadata):
        self.settings = settings
        self.db = db
        self.metadata = metadata
        self.client = make_client(settings)
        self.entities = {}
        self.joined_entities = {}
        self.index_lock = asyncio.Lock()
        self.sync_error = None
        self.last_sync = None
        self.task = None
        self._negative_cache: dict[tuple, float] = {}
        self._inflight_searches: dict[tuple, asyncio.Task] = {}
        self._flood_until = 0.0

    @property
    def allowed_chats(self) -> list[int]:
        return list(self.entities)

    @property
    def streamable_entities(self) -> dict:
        if getattr(self.settings, "telegram_search_all_chats", False):
            return {**self.joined_entities, **self.entities}
        return self.entities

    @property
    def streamable_chats(self) -> list[int]:
        return list(self.streamable_entities)

    async def _resolve_folder_entities(self, dialogs_by_id: dict[int, object]) -> dict[int, object]:
        wanted = {name.casefold() for name in self.settings.folders}
        if not wanted:
            return {}
        response = await self.client(functions.messages.GetDialogFiltersRequest())
        filters = getattr(response, "filters", response) or []
        resolved: dict[int, object] = {}
        for item in filters:
            title = _dialog_filter_title(item)
            if not title or title.casefold() not in wanted:
                continue
            excluded = {
                pid for peer in (getattr(item, "exclude_peers", None) or ())
                if (pid := _safe_peer_id(peer)) is not None
            }
            for peer in (
                *(getattr(item, "pinned_peers", None) or ()),
                *(getattr(item, "include_peers", None) or ()),
            ):
                pid = _safe_peer_id(peer)
                if pid is None or pid >= 0 or pid in excluded:
                    continue
                dialog = dialogs_by_id.get(pid)
                resolved[pid] = dialog.input_entity if dialog is not None else peer
            want_broadcasts = bool(getattr(item, "broadcasts", False))
            want_groups = bool(getattr(item, "groups", False))
            exclude_archived = bool(getattr(item, "exclude_archived", False))
            if want_broadcasts or want_groups:
                for pid, dialog in dialogs_by_id.items():
                    if pid >= 0 or pid in excluded:
                        continue
                    if exclude_archived and getattr(dialog, "archived", False):
                        continue
                    is_group = bool(getattr(dialog, "is_group", False))
                    is_channel = bool(getattr(dialog, "is_channel", False)) and not is_group
                    if (is_channel and want_broadcasts) or (is_group and want_groups):
                        resolved[pid] = dialog.input_entity
        return resolved

    async def refresh_sources(self, initial: bool = False):
        dialogs_by_id: dict[int, object] = {}
        joined_entities: dict[int, object] = {}
        # Populate access hashes so configured numeric private-channel IDs can resolve.
        async for dialog in self.client.iter_dialogs():
            dialogs_by_id[dialog.id] = dialog
            if (dialog.is_channel or dialog.is_group) and dialog.id < 0:
                joined_entities[dialog.id] = dialog.input_entity
        entities: dict[int, object] = {}
        for source in self.settings.chats:
            entity = await self.client.get_entity(source)
            chat_id = utils.get_peer_id(entity)
            if chat_id >= 0:
                raise RuntimeError("TELEGRAM_CHATS must reference channels or groups, not users")
            entities[chat_id] = await self.client.get_input_entity(entity)
        if self.settings.folders:
            entities.update(await self._resolve_folder_entities(dialogs_by_id))
        if self.settings.telegram_saved_messages:
            me = await self.client.get_me()
            me_id = utils.get_peer_id(me)
            entities[me_id] = await self.client.get_input_entity(me)
        if initial and not entities and not (
            self.settings.telegram_search_all_chats and joined_entities
        ):
            raise RuntimeError(
                "Set TELEGRAM_CHATS, TELEGRAM_FOLDER, TELEGRAM_SAVED_MESSAGES, "
                "or TELEGRAM_SEARCH_ALL_CHATS"
            )
        self.joined_entities = joined_entities
        self.entities = entities

    async def connect(self):
        await self.client.connect()
        if not await self.client.is_user_authorized():
            raise RuntimeError("Telegram login required. Run: python -m app.cli login")
        await self.refresh_sources(initial=True)

    def start(self):
        self.client.add_event_handler(self.on_message, events.NewMessage())
        self.client.add_event_handler(self.on_message, events.MessageEdited())
        self.client.add_event_handler(self.on_deleted, events.MessageDeleted())
        self.task = asyncio.create_task(self.sync_loop(), name="telegram-indexer")

    async def close(self):
        for task in list(self._inflight_searches.values()):
            task.cancel()
        if self.task:
            self.task.cancel()
            with suppress(asyncio.CancelledError):
                await self.task
        await self.client.disconnect()

    async def on_message(self, event):
        if event.chat_id not in self.entities:
            return
        try:
            async with self.index_lock:
                await self.index_message(event.chat_id, event.message)
        except Exception:
            log.exception("Could not index Telegram update")

    async def on_deleted(self, event):
        # Telegram does not identify the chat for some basic-group deletions.
        # Never delete IDs from other groups when a deletion's source is unknown.
        if event.chat_id in self.streamable_entities:
            async with self.index_lock:
                for message_id in event.deleted_ids:
                    await self.db.delete(event.chat_id, message_id)

    async def index_message(
        self, chat_id: int, message, imdb_hint: tuple[str, dict] | None = None
    ) -> bool:
        document = message.document
        if not document:
            await self.db.delete(chat_id, message.id)
            return False
        filename = message.file.name or f"video-{message.id}{message.file.ext or '.mp4'}"
        extension = Path(filename).suffix.lower()
        if not (document.mime_type.startswith("video/") or extension in VIDEO_EXTENSIONS):
            await self.db.delete(chat_id, message.id)
            return False
        parsed = await asyncio.to_thread(parse_filename, filename, message.raw_text or "")
        if not parsed or document.size <= 0:
            await self.db.delete(chat_id, message.id)
            return False
        override = await self.db.override(chat_id, message.id)
        if override:
            parsed["imdb_id"] = override
            imdb_id, meta = await self.metadata.match(parsed)
        elif imdb_hint and not parsed["imdb_id"]:
            imdb_id, meta = imdb_hint
            if not meta and self.metadata.enabled:
                meta = await self.metadata.get(imdb_id, parsed["type"])
        else:
            imdb_id, meta = await self.metadata.match(parsed)
        meta = dict(meta)
        meta["type"] = parsed.get("type", "movie")
        if parsed.get("season") is not None:
            meta["season"] = parsed["season"]
        if parsed.get("episode") is not None:
            meta["episode"] = parsed["episode"]
        await self.db.upsert({
            "chat_id": chat_id, "message_id": message.id, "document_id": document.id,
            "filename": filename, "size": document.size,
            "mime_type": MIME_TYPES.get(extension, document.mime_type),
            "title": parsed["title"], "year": parsed["year"], "quality": parsed["quality"],
            "caption": message.raw_text or "", "imdb_id": imdb_id, "metadata": json.dumps(meta),
            "posted_at": message.date.isoformat(),
            "media_type": parsed["type"], "season": parsed["season"], "episode": parsed["episode"],
        })
        return True

    async def _search_entity(
        self, entity, query: str, limit: int, semaphore: asyncio.Semaphore
    ) -> list:
        async with semaphore:
            return [
                message async for message in self.client.iter_messages(
                    entity, search=query, limit=limit
                )
            ]

    async def live_search(
        self, media_type: str, imdb_id: str, season: int | None = None, episode: int | None = None
    ) -> list[dict]:
        key = (media_type, imdb_id, season, episode)
        now = time.monotonic()
        if self._negative_cache.get(key, 0.0) > now or self._flood_until > now:
            return []
        task = self._inflight_searches.get(key)
        if task is None:
            task = asyncio.create_task(
                self._run_live_search(media_type, imdb_id, season, episode)
            )
            self._inflight_searches[key] = task
            task.add_done_callback(lambda _, k=key: self._inflight_searches.pop(k, None))
        return await asyncio.shield(task)

    def _build_search_queries(
        self, media_type: str, imdb_id: str, target_title: str | None,
        season: int | None, episode: int | None,
    ) -> list[str]:
        queries: list[str] = []
        if media_type == "series" and target_title and season is not None and episode is not None:
            queries.append(f"{target_title} S{season:02d}E{episode:02d}")
            queries.append(f"{target_title} {season}x{episode:02d}")
        if target_title:
            queries.append(target_title)
        if not target_title or media_type == "movie":
            queries.append(imdb_id)
        return list(dict.fromkeys(queries))

    def _search_calls(self, query: str, semaphore: asyncio.Semaphore) -> list:
        calls = []
        global_added = False
        if len(self.entities) <= 8:
            calls.extend(
                self._search_entity(entity, query, 15, semaphore)
                for entity in self.entities.values()
            )
        elif self.entities:
            calls.append(self._search_entity(None, query, 40, semaphore))
            global_added = True
        if (
            self.settings.telegram_search_all_chats
            and self.joined_entities
            and not global_added
        ):
            calls.append(self._search_entity(None, query, 40, semaphore))
        return calls

    async def _index_search_batch(
        self, batch, target_chats: dict, seen_ids: set[tuple[int, int]],
        imdb_id: str, target_title: str | None, target_year: int | None,
        target_meta: dict, media_type: str, season: int | None, episode: int | None,
    ) -> int:
        indexed = 0
        for message in batch:
            chat_id = getattr(message, "chat_id", None)
            if chat_id not in target_chats:
                continue
            msg_key = (chat_id, message.id)
            if msg_key in seen_ids or not getattr(message, "document", None):
                continue
            seen_ids.add(msg_key)
            filename = (
                message.file.name or f"video-{message.id}{message.file.ext or '.mp4'}"
            )
            parsed = await asyncio.to_thread(parse_filename, filename, message.raw_text or "")
            if not parsed or not matches_target(
                parsed, imdb_id, target_title, target_year, media_type, season, episode
            ):
                continue
            if await self.index_message(chat_id, message, imdb_hint=(imdb_id, target_meta)):
                indexed += 1
        return indexed

    async def _run_live_search(
        self, media_type: str, imdb_id: str, season: int | None = None, episode: int | None = None
    ) -> list[dict]:
        target_chats = self.streamable_entities
        if not target_chats:
            return []
        target_title, target_year, target_meta = await self.metadata.lookup_target(
            imdb_id, media_type
        )
        queries = self._build_search_queries(media_type, imdb_id, target_title, season, episode)
        semaphore = asyncio.Semaphore(4)
        matched_count = 0
        had_failure = False
        seen_ids: set[tuple[int, int]] = set()
        try:
            async with asyncio.timeout(self.settings.live_search_timeout):
                for query in queries:
                    if matched_count > 0:
                        break
                    batches = await asyncio.gather(
                        *self._search_calls(query, semaphore), return_exceptions=True
                    )
                    for batch in batches:
                        if isinstance(batch, errors.FloodWaitError):
                            self._flood_until = time.monotonic() + batch.seconds
                            log.warning(
                                "Telegram rate limited live search for %s seconds", batch.seconds
                            )
                            had_failure = True
                            continue
                        if isinstance(batch, BaseException):
                            if isinstance(batch, asyncio.CancelledError):
                                raise batch
                            log.warning("Live Telegram search error: %s", batch)
                            had_failure = True
                            continue
                        matched_count += await self._index_search_batch(
                            batch, target_chats, seen_ids, imdb_id, target_title,
                            target_year, target_meta, media_type, season, episode,
                        )
        except TimeoutError:
            log.warning("Live Telegram search timed out for %s", imdb_id)
            had_failure = True

        records = await self.db.by_imdb(
            imdb_id, list(target_chats), media_type, season, episode
        )
        if not records and not had_failure and self.settings.live_search_negative_ttl > 0:
            self._negative_cache[(media_type, imdb_id, season, episode)] = (
                time.monotonic() + self.settings.live_search_negative_ttl
            )
        return records

    async def sync(self, full: bool = False):
        if (
            self.settings.folders
            or self.settings.telegram_saved_messages
            or self.settings.telegram_search_all_chats
        ):
            await self.refresh_sources()
        async with self.index_lock:
            for chat_id, entity in self.entities.items():
                last_id = await self.db.cursor(chat_id)
                if full or last_id is None:
                    highest = 0
                    limit = (
                        None if full or self.settings.history_limit == 0
                        else self.settings.history_limit
                    )
                    async for message in self.client.iter_messages(entity, limit=limit):
                        await self.index_message(chat_id, message)
                        highest = max(highest, message.id)
                    # Checkpoint only after the initial window was successfully indexed.
                    await self.db.checkpoint(chat_id, highest)
                else:
                    async for message in self.client.iter_messages(
                        entity, min_id=last_id, reverse=True, limit=None
                    ):
                        await self.index_message(chat_id, message)
                        await self.db.checkpoint(chat_id, message.id)
                # Reconcile the latest window to catch edits/deletes missed while offline.
                rows = await self.db.execute(
                    "SELECT message_id FROM files WHERE chat_id=? "
                    "ORDER BY message_id DESC LIMIT 100",
                    (chat_id,),
                )
                if rows:
                    messages = await self.client.get_messages(
                        entity, ids=[row["message_id"] for row in rows]
                    )
                    for row, message in zip(rows, messages, strict=True):
                        if message is None or not getattr(message, "document", None):
                            await self.db.delete(chat_id, row["message_id"])
                        else:
                            await self.index_message(chat_id, message)
            self.last_sync = datetime.now(UTC).isoformat()
            self.sync_error = None

    async def sync_loop(self):
        while True:
            try:
                await self.sync()
            except errors.FloodWaitError as exc:
                self.sync_error = f"Telegram rate limited indexing for {exc.seconds} seconds"
                log.warning("%s", self.sync_error)
                await asyncio.sleep(exc.seconds)
            except Exception:
                self.sync_error = "Indexing failed; see server logs"
                log.exception("Telegram indexing failed")
            await asyncio.sleep(self.settings.sync_interval)

    async def get_message(self, chat_id: int, message_id: int):
        entities = self.streamable_entities
        if chat_id not in entities:
            raise HTTPException(404, "Chat is not configured")
        try:
            async with asyncio.timeout(self.settings.telegram_timeout):
                message = await self.client.get_messages(entities[chat_id], ids=message_id)
        except errors.FloodWaitError as exc:
            raise HTTPException(
                429, "Telegram rate limit", headers={"Retry-After": str(exc.seconds)}
            ) from exc
        except (errors.ChannelPrivateError, errors.ChatAdminRequiredError) as exc:
            raise HTTPException(404, "Telegram message is inaccessible") from exc
        except (errors.RPCError, OSError, TimeoutError) as exc:
            raise HTTPException(502, "Telegram is unavailable") from exc
        if message is None or not message.document:
            await self.db.delete(chat_id, message_id)
            raise HTTPException(404, "Telegram video no longer exists")
        return message

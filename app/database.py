import asyncio
import json
import time
from pathlib import Path

import aiosqlite

from app.media import episode_number, series_key

SCHEMA = """
CREATE TABLE IF NOT EXISTS files (
    chat_id INTEGER NOT NULL,
    message_id INTEGER NOT NULL,
    document_id INTEGER NOT NULL,
    filename TEXT NOT NULL,
    size INTEGER NOT NULL,
    mime_type TEXT NOT NULL,
    title TEXT NOT NULL,
    year INTEGER,
    quality TEXT NOT NULL,
    caption TEXT NOT NULL,
    imdb_id TEXT,
    metadata TEXT NOT NULL DEFAULT '{}',
    posted_at TEXT NOT NULL,
    media_type TEXT NOT NULL DEFAULT 'movie',
    season INTEGER,
    episode INTEGER,
    series_key TEXT,
    released TEXT,
    PRIMARY KEY (chat_id, message_id)
);
CREATE INDEX IF NOT EXISTS files_imdb ON files(imdb_id);
CREATE INDEX IF NOT EXISTS files_date ON files(posted_at DESC);
CREATE TABLE IF NOT EXISTS catalogs (
    media_type TEXT NOT NULL DEFAULT 'movie',
    id TEXT NOT NULL,
    name TEXT NOT NULL,
    keywords TEXT NOT NULL DEFAULT '',
    chat_ids TEXT NOT NULL DEFAULT '',
    sort_by TEXT NOT NULL DEFAULT 'posted_at',
    use_imdb_id INTEGER NOT NULL DEFAULT 1,
    enabled INTEGER NOT NULL DEFAULT 1,
    position INTEGER NOT NULL DEFAULT 0,
    source TEXT NOT NULL DEFAULT 'telegram',
    PRIMARY KEY (media_type, id)
);
CREATE TABLE IF NOT EXISTS sync_state (
    chat_id INTEGER PRIMARY KEY,
    last_message_id INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS overrides (
    chat_id INTEGER NOT NULL,
    message_id INTEGER NOT NULL,
    imdb_id TEXT NOT NULL,
    PRIMARY KEY (chat_id, message_id)
);
CREATE TABLE IF NOT EXISTS metadata_cache (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    expires_at REAL NOT NULL
);
"""


class Database:
    def __init__(self, path: Path):
        self.path = path
        self.lock = asyncio.Lock()

    async def open(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.connection = await aiosqlite.connect(self.path)
        self.connection.row_factory = aiosqlite.Row
        await self.connection.execute("PRAGMA journal_mode=WAL")
        await self.connection.execute("PRAGMA busy_timeout=5000")
        await self.connection.executescript(SCHEMA)
        await self.migrate()
        await self.connection.commit()

    async def migrate(self):
        async with self.connection.execute("PRAGMA table_info(files)") as cursor:
            columns = {row["name"] for row in await cursor.fetchall()}
        for name, definition in {
            "media_type": "TEXT NOT NULL DEFAULT 'movie'", "season": "INTEGER",
            "episode": "INTEGER", "series_key": "TEXT", "released": "TEXT",
        }.items():
            if name not in columns:
                await self.connection.execute(f"ALTER TABLE files ADD COLUMN {name} {definition}")
        async with self.connection.execute("PRAGMA user_version") as cursor:
            version = (await cursor.fetchone())[0]
        if version < 2:
            # Preserve episode metadata written by the earlier partial series
            # implementation, without needing SQLite's optional JSON extension.
            async with self.connection.execute(
                "SELECT chat_id,message_id,title,year,imdb_id,metadata FROM files"
            ) as cursor:
                async for row in cursor:
                    try:
                        meta = json.loads(row["metadata"])
                    except (ValueError, TypeError):
                        continue
                    if not isinstance(meta, dict) or meta.get("type") != "series":
                        continue
                    season = meta.get("season", 1)
                    episode = meta.get("episode")
                    valid = episode_number(season) and episode_number(episode)
                    await self.connection.execute(
                        "UPDATE files SET media_type='series',season=?,episode=?,series_key=? "
                        "WHERE chat_id=? AND message_id=?",
                        (season if valid else None, episode if valid else None,
                         series_key(row["title"], row["year"], row["imdb_id"]),
                         row["chat_id"], row["message_id"]),
                    )
            await self.connection.execute("PRAGMA user_version=2")
        if version < 3:
            async with self.connection.execute(
                "SELECT chat_id,message_id,metadata FROM files WHERE released IS NULL"
            ) as cursor:
                async for row in cursor:
                    try:
                        meta = json.loads(row["metadata"])
                    except (ValueError, TypeError):
                        continue
                    released = meta.get("released") if isinstance(meta, dict) else None
                    if isinstance(released, str) and released.strip():
                        await self.connection.execute(
                            "UPDATE files SET released=? WHERE chat_id=? AND message_id=?",
                            (released.strip()[:10], row["chat_id"], row["message_id"]),
                        )
            async with self.connection.execute("SELECT COUNT(*) FROM catalogs") as cursor:
                if (await cursor.fetchone())[0] == 0:
                    defaults = [
                        ("movie", "telegram", "Telegram Movies", "", "", "posted_at", 0, 1, 0),
                        ("series", "telegram", "Telegram Series", "", "", "posted_at", 0, 1, 1),
                        (
                            "movie", "malayalam", "Malayalam Movies",
                            "malayalam,mal", "", "release_desc", 1, 1, 2,
                        ),
                        (
                            "movie", "tamil", "Tamil Movies",
                            "tamil,tam", "", "release_desc", 1, 1, 3,
                        ),
                        (
                            "movie", "latest-ott", "Latest OTT Movies",
                            "web-dl,webrip,ott,amzn,nf,netflix,prime,"
                            "dsnp,hotstar,jhs,sony,zee5,aha,sunnxt,manoramamax",
                            "", "release_desc", 1, 1, 4,
                        ),
                    ]
                    await self.connection.executemany(
                        "INSERT INTO catalogs (media_type,id,name,keywords,chat_ids,sort_by,"
                        "use_imdb_id,enabled,position) VALUES (?,?,?,?,?,?,?,?,?)",
                        defaults,
                    )
            await self.connection.execute("PRAGMA user_version=3")
        if version < 4:
            trending = [
                ("movie", "trending", "Trending Movies", "", "", "release_desc", 1, 1, 2),
                ("series", "trending", "Trending Series", "", "", "release_desc", 1, 1, 3),
            ]
            await self.connection.executemany(
                "INSERT OR IGNORE INTO catalogs (media_type,id,name,keywords,chat_ids,sort_by,"
                "use_imdb_id,enabled,position) VALUES (?,?,?,?,?,?,?,?,?)",
                trending,
            )
            await self.connection.execute("PRAGMA user_version=4")
        async with self.connection.execute("PRAGMA table_info(catalogs)") as cursor:
            cat_columns = {row["name"] for row in await cursor.fetchall()}
        if "source" not in cat_columns:
            await self.connection.execute(
                "ALTER TABLE catalogs ADD COLUMN source TEXT NOT NULL DEFAULT 'telegram'"
            )
        if version < 5:
            await self.connection.execute(
                "UPDATE catalogs SET source='both' "
                "WHERE id IN ('trending', 'latest-ott', 'malayalam', 'tamil')"
            )
            await self.connection.execute("PRAGMA user_version=5")
        await self.connection.execute(
            "CREATE INDEX IF NOT EXISTS files_series ON files(series_key,season,episode)"
        )

    async def close(self):
        await self.connection.close()

    async def execute(self, sql: str, params=()):
        async with self.lock:
            async with self.connection.execute(sql, params) as cursor:
                rows = await cursor.fetchall()
            await self.connection.commit()
            return [dict(row) for row in rows]

    async def upsert(self, record: dict):
        record = dict(record)
        record.setdefault("media_type", "movie")
        record.setdefault("season", None)
        record.setdefault("episode", None)
        if "released" not in record:
            released = None
            raw_meta = record.get("metadata")
            if isinstance(raw_meta, str):
                try:
                    meta = json.loads(raw_meta)
                except (ValueError, TypeError):
                    meta = {}
                if isinstance(meta, dict) and isinstance(meta.get("released"), str):
                    released = meta["released"].strip()[:10] or None
            record["released"] = released
        record["series_key"] = (
            series_key(record["title"], record["year"], record["imdb_id"])
            if record["media_type"] == "series" else None
        )
        # The caller owns the column names, while all message content is parameterized.
        columns = list(record)
        updates = ", ".join(f"{key}=excluded.{key}" for key in columns)
        await self.execute(
            f"INSERT INTO files ({', '.join(columns)}) "
            f"VALUES ({', '.join('?' for _ in columns)}) "
            f"ON CONFLICT(chat_id,message_id) DO UPDATE SET {updates}",
            tuple(record.values()),
        )

    async def get_file(self, chat_id: int, message_id: int) -> dict | None:
        rows = await self.execute(
            "SELECT * FROM files WHERE chat_id=? AND message_id=?", (chat_id, message_id)
        )
        return rows[0] if rows else None

    async def delete(self, chat_id: int, message_id: int):
        await self.execute(
            "DELETE FROM files WHERE chat_id=? AND message_id=?", (chat_id, message_id)
        )

    async def cursor(self, chat_id: int) -> int | None:
        rows = await self.execute("SELECT * FROM sync_state WHERE chat_id=?", (chat_id,))
        return rows[0]["last_message_id"] if rows else None

    async def checkpoint(self, chat_id: int, message_id: int):
        await self.execute(
            "INSERT INTO sync_state VALUES (?, ?) ON CONFLICT(chat_id) DO UPDATE SET "
            "last_message_id=MAX(last_message_id, excluded.last_message_id)",
            (chat_id, message_id),
        )

    async def override(self, chat_id: int, message_id: int) -> str | None:
        rows = await self.execute(
            "SELECT imdb_id FROM overrides WHERE chat_id=? AND message_id=?",
            (chat_id, message_id),
        )
        return rows[0]["imdb_id"] if rows else None

    async def set_override(self, chat_id: int, message_id: int, imdb_id: str, meta: dict):
        await self.execute(
            "INSERT INTO overrides VALUES (?, ?, ?) ON CONFLICT(chat_id,message_id) "
            "DO UPDATE SET imdb_id=excluded.imdb_id", (chat_id, message_id, imdb_id)
        )
        await self.execute(
            "UPDATE files SET imdb_id=?, metadata=? WHERE chat_id=? AND message_id=?",
            (imdb_id, json.dumps(meta), chat_id, message_id),
        )
        await self.execute(
            "UPDATE files SET series_key=? WHERE chat_id=? AND message_id=? "
            "AND media_type='series'",
            (imdb_id, chat_id, message_id),
        )

    async def cache_get(self, key: str) -> dict | None:
        rows = await self.execute(
            "SELECT value FROM metadata_cache WHERE key=? AND expires_at>?", (key, time.time())
        )
        return json.loads(rows[0]["value"]) if rows else None

    async def cache_set(self, key: str, value: dict, ttl: int = 86400):
        await self.execute(
            "INSERT INTO metadata_cache VALUES (?, ?, ?) ON CONFLICT(key) DO UPDATE SET "
            "value=excluded.value, expires_at=excluded.expires_at",
            (key, json.dumps(value), time.time() + ttl),
        )

    async def list_catalogs(self, enabled_only: bool = False) -> list[dict]:
        sql = "SELECT * FROM catalogs"
        if enabled_only:
            sql += " WHERE enabled=1"
        sql += " ORDER BY position ASC, media_type ASC, id ASC"
        return await self.execute(sql)

    async def get_catalog(self, media_type: str, catalog_id: str) -> dict | None:
        rows = await self.execute(
            "SELECT * FROM catalogs WHERE media_type=? AND id=?", (media_type, catalog_id)
        )
        return rows[0] if rows else None

    async def upsert_catalog(self, data: dict):
        await self.execute(
            "INSERT INTO catalogs (media_type,id,name,keywords,chat_ids,sort_by,"
            "use_imdb_id,enabled,position,source) VALUES (?,?,?,?,?,?,?,?,?,?) "
            "ON CONFLICT(media_type,id) DO UPDATE SET "
            "name=excluded.name, keywords=excluded.keywords, chat_ids=excluded.chat_ids, "
            "sort_by=excluded.sort_by, use_imdb_id=excluded.use_imdb_id, "
            "enabled=excluded.enabled, position=excluded.position, source=excluded.source",
            (
                data["media_type"], data["id"], data["name"],
                data.get("keywords", ""), data.get("chat_ids", ""),
                data.get("sort_by", "posted_at"), int(bool(data.get("use_imdb_id", True))),
                int(bool(data.get("enabled", True))), int(data.get("position", 0)),
                data.get("source", "telegram"),
            ),
        )

    async def delete_catalog(self, media_type: str, catalog_id: str):
        await self.execute(
            "DELETE FROM catalogs WHERE media_type=? AND id=?", (media_type, catalog_id)
        )

    async def reorder_catalogs(self, items: list[tuple[str, str]]):
        async with self.lock:
            for pos, (media_type, catalog_id) in enumerate(items):
                await self.connection.execute(
                    "UPDATE catalogs SET position=? WHERE media_type=? AND id=?",
                    (pos, media_type, catalog_id),
                )
            await self.connection.commit()

    @staticmethod
    def _like_pattern(term: str) -> str:
        escaped = term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        return f"%{escaped}%"

    async def catalog(
        self,
        allowed: list[int],
        search: str,
        skip: int,
        media_type: str = "movie",
        keywords: str = "",
        chat_ids: str = "",
        sort_by: str = "posted_at",
        dedupe_imdb: bool = False,
        limit: int = 100,
    ) -> list[dict]:
        if chat_ids.strip():
            wanted_chats = set()
            for part in chat_ids.split(","):
                part = part.strip()
                if part and (part.lstrip("-").isdigit()):
                    wanted_chats.add(int(part))
            target_chats = [cid for cid in allowed if cid in wanted_chats]
        else:
            target_chats = list(allowed)
        if not target_chats:
            return []

        pattern = self._like_pattern(search)
        params: list = [*target_chats, media_type, pattern, pattern]
        query = (
            f"SELECT * FROM files WHERE chat_id IN ({','.join('?' for _ in target_chats)}) "
            "AND media_type=? "
            "AND (title LIKE ? ESCAPE '\\' OR filename LIKE ? ESCAPE '\\') "
        )
        terms = [t.strip() for t in keywords.split(",") if t.strip()]
        if terms:
            clauses = []
            for term in terms:
                kw = self._like_pattern(term)
                clauses.append(
                    "(title LIKE ? ESCAPE '\\' OR filename LIKE ? ESCAPE '\\' "
                    "OR caption LIKE ? ESCAPE '\\' OR quality LIKE ? ESCAPE '\\' "
                    "OR metadata LIKE ? ESCAPE '\\')"
                )
                params.extend((kw, kw, kw, kw, kw))
            query += "AND (" + " OR ".join(clauses) + ") "

        order_clause = (
            "COALESCE(NULLIF(released, ''), CASE WHEN year IS NOT NULL "
            "THEN printf('%04d-00-00', year) ELSE '' END) DESC, "
            "posted_at DESC, chat_id, message_id DESC"
            if sort_by == "release_desc"
            else "posted_at DESC, chat_id, message_id DESC"
        )
        if media_type == "series":
            query = (
                "SELECT * FROM (SELECT *, ROW_NUMBER() OVER (PARTITION BY series_key "
                f"ORDER BY {order_clause}) AS group_rank FROM ("
                + query + " AND season IS NOT NULL AND episode IS NOT NULL)) WHERE group_rank=1 "
            )
        elif dedupe_imdb:
            query = (
                "SELECT * FROM (SELECT *, ROW_NUMBER() OVER ("
                "PARTITION BY COALESCE(imdb_id, chat_id || ':' || message_id) "
                f"ORDER BY {order_clause}) AS group_rank FROM ("
                + query + ")) WHERE group_rank=1 "
            )
        query += f"ORDER BY {order_clause} LIMIT ? OFFSET ?"
        params.extend((limit, skip))
        return await self.execute(query, tuple(params))

    async def by_imdb(
        self, imdb_id: str, allowed: list[int], media_type: str = "movie",
        season: int | None = None, episode: int | None = None,
    ) -> list[dict]:
        if not allowed:
            return []
        query = (
            f"SELECT * FROM files WHERE imdb_id=? AND media_type=? AND chat_id IN "
            f"({','.join('?' for _ in allowed)})"
        )
        params = (imdb_id, media_type, *allowed)
        if season is not None and episode is not None:
            query += " AND season=? AND episode=?"
            params += (season, episode)
        return await self.execute(query + " ORDER BY size DESC", params)

    async def series_files(
        self, key: str, allowed: list[int],
        season: int | None = None, episode: int | None = None,
    ) -> list[dict]:
        if not allowed:
            return []
        query = (
            "SELECT * FROM files WHERE series_key=? AND media_type='series' "
            f"AND chat_id IN ({','.join('?' for _ in allowed)}) "
            "AND season IS NOT NULL AND episode IS NOT NULL"
        )
        params = (key, *allowed)
        if season is not None and episode is not None:
            query += " AND season=? AND episode=?"
            params += (season, episode)
        return await self.execute(
            query + " ORDER BY season,episode,size DESC,posted_at DESC", params
        )

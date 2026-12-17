import logging
import re
from urllib.parse import quote

import httpx
from guessit import guessit

from app.database import Database
from app.media import episode_number, normalize

log = logging.getLogger(__name__)
IMDB = re.compile(r"\btt\d{7,10}\b")
META_FIELDS = (
    "name", "poster", "background", "description", "releaseInfo", "released",
    "genres", "imdbRating",
)


def extract_year(meta: dict) -> int | None:
    raw = str(meta.get("releaseInfo") or meta.get("year") or "")
    match = re.match(r"(\d{4})", raw.strip())
    return int(match[1]) if match else None


def matches_target(
    parsed: dict,
    target_imdb: str,
    target_title: str | None,
    target_year: int | None,
    media_type: str,
    season: int | None = None,
    episode: int | None = None,
) -> bool:
    if parsed.get("type") != media_type:
        return False
    if media_type == "series" and (
        parsed.get("season"), parsed.get("episode")
    ) != (season, episode):
        return False
    parsed_imdb = parsed.get("imdb_id")
    if parsed_imdb:
        return parsed_imdb == target_imdb
    if not target_title or normalize(parsed.get("title", "")) != normalize(target_title):
        return False
    parsed_year = parsed.get("year")
    if target_year and parsed_year and parsed_year != target_year:
        return False
    return True


def parse_filename(filename: str, caption: str) -> dict | None:
    parsed = guessit(filename)
    is_series = parsed.get("type") == "episode" or parsed.get("episode") is not None
    season = parsed.get("season", 1) if is_series else None
    episode = parsed.get("episode") if is_series else None
    # A season pack or combined-episode file cannot be mapped unambiguously to
    # one Stremio episode. Avoid indexing lists as SQLite integers or movie files.
    if is_series and not (episode_number(season) and episode_number(episode)):
        return None
    title = parsed.get("title")
    if not title:
        title = next((line.strip() for line in caption.splitlines() if line.strip()), filename)
    qualities = [parsed.get(key) for key in ("screen_size", "video_codec", "source")]
    quality = " • ".join(str(item) for item in qualities if item)
    ids = set(IMDB.findall(filename + " " + caption))
    return {
        "title": str(title), "year": parsed.get("year"), "quality": quality,
        "imdb_id": next(iter(ids)) if len(ids) == 1 else None,
        "type": "series" if is_series else "movie",
        "season": season,
        "episode": episode,
    }


class Metadata:
    def __init__(self, db: Database, enabled: bool):
        self.db = db
        self.enabled = enabled
        self.http = httpx.AsyncClient(timeout=10, follow_redirects=True)

    async def close(self):
        await self.http.aclose()

    async def request(self, path: str) -> dict:
        cached = await self.db.cache_get(path)
        if cached is not None:
            return cached
        try:
            response = await self.http.get(f"https://v3-cinemeta.strem.io/{path}")
            response.raise_for_status()
            value = response.json()
            if not isinstance(value, dict):
                return {}
        except (httpx.HTTPError, ValueError):
            log.warning("Cinemeta lookup unavailable; keeping Telegram metadata")
            return {}
        await self.db.cache_set(path, value)
        return value

    async def get(self, imdb_id: str, media_type: str = "movie") -> dict:
        _, _, clean = await self.lookup_target(imdb_id, media_type)
        return clean

    async def lookup_target(
        self, imdb_id: str, media_type: str = "movie"
    ) -> tuple[str | None, int | None, dict]:
        if not self.enabled:
            return None, None, {}
        value = await self.request(f"meta/{media_type}/{imdb_id}.json")
        raw_meta = value.get("meta") or {}
        clean = {key: raw_meta[key] for key in META_FIELDS if key in raw_meta}
        title = raw_meta.get("name")
        return (str(title) if title else None), extract_year(raw_meta), clean

    async def match(self, parsed: dict) -> tuple[str | None, dict]:
        imdb_id = parsed["imdb_id"]
        media_type = parsed.get("type", "movie")
        if imdb_id:
            return imdb_id, await self.get(imdb_id, media_type)
        if not self.enabled:
            return None, {}
        result = await self.request(
            f"catalog/{media_type}/top/search={quote(parsed['title'], safe='')}.json"
        )
        matches = {}
        for candidate in result.get("metas", []):
            candidate_id = candidate.get("id", "")
            if not IMDB.fullmatch(candidate_id):
                continue
            if normalize(candidate.get("name", "")) != normalize(parsed["title"]):
                continue
            year = str(candidate.get("releaseInfo", candidate.get("year", "")))[:4]
            if parsed["year"] and year != str(parsed["year"]):
                continue
            matches[candidate_id] = candidate
        # Never select the first fuzzy search result or silently choose between remakes.
        if len(matches) == 1:
            imdb_id = next(iter(matches))
            return imdb_id, await self.get(imdb_id, media_type)
        return None, {}

import asyncio
import logging
import re
from datetime import date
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
LANGUAGE_CODES = {
    "malayalam": "ml", "mal": "ml", "tamil": "ta", "tam": "ta",
    "hindi": "hi", "hin": "hi", "telugu": "te", "tel": "te",
    "kannada": "kn", "kan": "kn", "korean": "ko", "japanese": "ja",
    "spanish": "es", "french": "fr", "english": "en",
}
OTT_KEYWORDS = {
    "ott", "web-dl", "webrip", "amzn", "nf", "netflix", "prime", "dsnp",
    "hotstar", "jhs", "jiocinema", "sonyliv", "sony", "zee5", "aha",
    "sunnxt", "manoramamax", "hoichoi", "etvwin",
}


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

    async def request(self, path: str, ttl: int = 86400) -> dict:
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
        await self.db.cache_set(path, value, ttl=ttl)
        return value

    async def _tmdb_get(
        self, path: str, api_key: str, params: dict | None = None, ttl: int = 1800,
    ) -> dict:
        query = "&".join(f"{k}={quote(str(v), safe='')}" for k, v in sorted((params or {}).items()))
        cache_key = f"tmdb:{path}?{query}"
        cached = await self.db.cache_get(cache_key)
        if cached is not None:
            return cached
        try:
            headers = {}
            req_params = dict(params or {})
            if api_key.startswith("eyJ") or len(api_key) > 48:
                headers["Authorization"] = f"Bearer {api_key}"
            else:
                req_params["api_key"] = api_key
            response = await self.http.get(
                f"https://api.themoviedb.org/3/{path}",
                params=req_params,
                headers=headers,
            )
            response.raise_for_status()
            value = response.json()
            if not isinstance(value, dict):
                return {}
        except (httpx.HTTPError, ValueError):
            log.warning("TMDB lookup unavailable")
            return {}
        await self.db.cache_set(cache_key, value, ttl=ttl)
        return value

    async def _tmdb_catalog(
        self, media_type: str, sort_by: str, keywords: str, skip: int, api_key: str,
    ) -> tuple[list[dict], bool]:
        terms = [t.strip().lower() for t in keywords.split(",") if t.strip()]
        lang = next((LANGUAGE_CODES[t] for t in terms if t in LANGUAGE_CODES), None)
        is_ott = any(t in OTT_KEYWORDS for t in terms)
        if not lang and not is_ott:
            return [], False
        tmdb_type = "tv" if media_type == "series" else "movie"
        page = skip // 20 + 1
        today = date.today().isoformat()
        date_field = "first_air_date" if tmdb_type == "tv" else "primary_release_date"
        if is_ott and tmdb_type == "movie":
            params = {
                "page": page,
                "with_release_type": "4",
                "release_date.lte": today,
                "sort_by": "release_date.desc" if sort_by == "release_desc" else "popularity.desc",
            }
        else:
            params = {
                "page": page,
                f"{date_field}.lte": today,
                "sort_by": (
                    f"{date_field}.desc" if sort_by == "release_desc" else "popularity.desc"
                ),
            }
        if lang:
            params["with_original_language"] = lang
        data = await self._tmdb_get(f"discover/{tmdb_type}", api_key, params, ttl=1800)
        results = data.get("results") or []
        if not results:
            return [], False

        async def to_meta(item: dict) -> dict | None:
            ext = await self._tmdb_get(
                f"{tmdb_type}/{item['id']}/external_ids", api_key, ttl=604800
            )
            imdb_id = ext.get("imdb_id")
            if not imdb_id or not IMDB.fullmatch(imdb_id):
                return None
            rel = item.get("release_date") or item.get("first_air_date") or ""
            meta = {
                "id": imdb_id,
                "type": media_type,
                "name": item.get("title") or item.get("name") or "",
                "description": item.get("overview") or "",
                "behaviorHints": {},
            }
            if item.get("poster_path"):
                meta["poster"] = f"https://image.tmdb.org/t/p/w500{item['poster_path']}"
            if item.get("backdrop_path"):
                meta["background"] = f"https://image.tmdb.org/t/p/w780{item['backdrop_path']}"
            if rel:
                meta["releaseInfo"] = rel[:4]
                meta["released"] = rel
            if item.get("vote_average"):
                meta["imdbRating"] = str(round(float(item["vote_average"]), 1))
            return meta

        items = await asyncio.gather(*(to_meta(item) for item in results))
        metas = [m for m in items if m is not None]
        has_more = page < int(data.get("total_pages") or 1)
        return metas, has_more

    async def catalog(
        self,
        media_type: str,
        catalog_id: str,
        sort_by: str,
        keywords: str,
        search: str,
        skip: int,
        tmdb_api_key: str = "",
    ) -> tuple[list[dict], bool]:
        if not self.enabled:
            return [], False
        if search:
            if skip > 0:
                return [], False
            data = await self.request(
                f"catalog/{media_type}/top/search={quote(search, safe='')}.json", ttl=1800
            )
            raw_metas = data.get("metas") or []
            has_more = False
        elif keywords.strip():
            if not tmdb_api_key:
                return [], False
            return await self._tmdb_catalog(
                media_type, sort_by, keywords, skip, tmdb_api_key
            )
        else:
            cinemeta_id = (
                "year" if sort_by == "release_desc" and catalog_id != "trending" else "top"
            )
            path = (
                f"catalog/{media_type}/{cinemeta_id}/skip={skip}.json"
                if skip > 0 else f"catalog/{media_type}/{cinemeta_id}.json"
            )
            data = await self.request(path, ttl=1800)
            raw_metas = data.get("metas") or []
            has_more = len(raw_metas) >= 50
        metas = []
        for item in raw_metas:
            item_id = item.get("id", "")
            if not IMDB.fullmatch(item_id):
                continue
            clean = {key: item[key] for key in META_FIELDS if key in item}
            clean["id"] = item_id
            clean["type"] = media_type
            clean["behaviorHints"] = {}
            metas.append(clean)
        return metas, has_more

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

import json
import re
from urllib.parse import parse_qsl

from fastapi import APIRouter, Depends, HTTPException, Request, Response

from app.metadata import IMDB


async def fresh_addon_response(response: Response):
    # Catalogs can be requested before the background scan finds any videos.
    # Never let that initial empty response become a cached catalog or stream list.
    response.headers["Cache-Control"] = "no-store, max-age=0"
    response.headers["Pragma"] = "no-cache"


router = APIRouter(dependencies=[Depends(fresh_addon_response)])
LOCAL_ID = re.compile(r"tg:(-?\d+):(\d+)")
SERIES_KEY_PATTERN = r"(?:tt\d{7,10}|[a-f0-9]{32})"
LOCAL_SERIES_ID = re.compile(rf"tgseries:({SERIES_KEY_PATTERN})")
LOCAL_EPISODE_ID = re.compile(rf"tgseries:({SERIES_KEY_PATTERN}):([0-9]{{1,4}}):([0-9]{{1,4}})")
IMDB_EPISODE_ID = re.compile(r"(tt\d{7,10}):([0-9]{1,4}):([0-9]{1,4})")


def local_id(record: dict) -> str:
    if record.get("media_type") == "series":
        return f"tgseries:{record['series_key']}"
    return f"tg:{record['chat_id']}:{record['message_id']}"


def meta_for(record: dict, use_imdb_id: bool = False) -> dict:
    meta = json.loads(record["metadata"])
    media_type = record.get("media_type", "movie")
    imdb_id = record.get("imdb_id")
    item_id = imdb_id if (use_imdb_id and imdb_id) else local_id(record)
    meta.update({"id": item_id, "type": media_type})
    meta.pop("season", None)
    meta.pop("episode", None)
    if not meta.get("name"):
        meta["name"] = record["title"]
    if not meta.get("description"):
        meta["description"] = record["caption"] or record["filename"]
    if not meta.get("releaseInfo") and record["year"]:
        meta["releaseInfo"] = str(record["year"])
    # Never inherit Cinemeta's default IMDb video ID for our custom catalog items.
    if use_imdb_id and imdb_id:
        meta["behaviorHints"] = {}
    else:
        meta["behaviorHints"] = {"defaultVideoId": item_id} if media_type == "movie" else {}
    return meta


@router.get("/manifest.json")
async def manifest(request: Request):
    catalogs = await request.app.state.db.list_catalogs(enabled_only=True)
    return {
        "id": "org.telegram.movies", "version": "1.1.0",
        "name": request.app.state.settings.addon_name,
        "description": "Play movies and TV episodes from your selected Telegram channels/groups.",
        "types": ["movie", "series"],
        "resources": [
            "catalog", {"name": "meta", "types": ["movie", "series"],
                        "idPrefixes": ["tg:", "tgseries:"]},
            {"name": "stream", "types": ["movie", "series"],
             "idPrefixes": ["tg:", "tgseries:", "tt"]},
        ],
        "catalogs": [
            {
                "type": cat["media_type"], "id": cat["id"], "name": cat["name"],
                "extra": [
                    {"name": "search", "isRequired": False},
                    {"name": "skip", "isRequired": False},
                ],
                "extraSupported": ["search", "skip"],
            }
            for cat in catalogs
        ],
    }


@router.get("/catalog/{media_type}/{catalog_id}.json")
@router.get("/catalog/{media_type}/{catalog_id}/{extra:path}.json")
async def catalog(request: Request, media_type: str, catalog_id: str, extra: str = ""):
    if media_type not in {"movie", "series"}:
        return {"metas": []}
    cat = await request.app.state.db.get_catalog(media_type, catalog_id)
    if cat is None or not cat["enabled"]:
        return {"metas": []}
    # Parse the encoded path so escaped '&', '=', '+', '%' and '/' in titles
    # remain values rather than becoming separators after ASGI path decoding.
    # Also accept standard query-string ?skip=... / ?search=... used by some clients.
    raw_path = request.scope.get("raw_path", b"").decode("ascii")
    raw_extra = raw_path.rsplit("/", 1)[-1][:-5] if extra else ""
    params = dict(request.query_params)
    if raw_extra:
        params.update(dict(parse_qsl(raw_extra, keep_blank_values=True)))
    try:
        skip = int(params.get("skip", "0"))
        if skip < 0:
            raise ValueError
    except ValueError as exc:
        raise HTTPException(400, "skip must be a non-negative integer") from exc
    search = params.get("search", "")
    source = cat.get("source", "telegram")
    use_imdb = bool(cat["use_imdb_id"])

    local_metas = []
    if source in {"telegram", "both"}:
        records = await request.app.state.db.catalog(
            request.app.state.telegram.allowed_chats,
            search,
            skip,
            media_type,
            keywords=cat["keywords"],
            chat_ids=cat["chat_ids"],
            sort_by=cat["sort_by"],
            dedupe_imdb=use_imdb,
        )
        local_metas = [meta_for(record, use_imdb_id=use_imdb) for record in records]

    ext_metas, ext_has_more = [], False
    metadata = getattr(request.app.state, "metadata", None)
    if source in {"imdb", "both"} and metadata is not None:
        tmdb_key = request.app.state.settings.tmdb_api_key.get_secret_value()
        ext_metas, ext_has_more = await metadata.catalog(
            media_type, catalog_id, cat["sort_by"], cat["keywords"], search, skip,
            tmdb_api_key=tmdb_key,
        )

    seen = {item["id"] for item in local_metas}
    metas = list(local_metas) + [item for item in ext_metas if item["id"] not in seen]
    result = {"metas": metas}
    if len(local_metas) == 100 or ext_has_more:
        result["hasMore"] = True
    return result


async def lookup_local(request: Request, item_id: str, media_type: str = "movie"):
    match = LOCAL_ID.fullmatch(item_id)
    if not match:
        return None
    chat_id, message_id = map(int, match.groups())
    if chat_id not in request.app.state.telegram.allowed_chats:
        return None
    record = await request.app.state.db.get_file(chat_id, message_id)
    return record if record and record["media_type"] == media_type else None


@router.get("/meta/{media_type}/{item_id}.json")
async def meta(request: Request, media_type: str, item_id: str):
    if media_type == "series":
        match = LOCAL_SERIES_ID.fullmatch(item_id)
        records = await request.app.state.db.series_files(
            match[1], request.app.state.telegram.allowed_chats
        ) if match else []
        if not records:
            raise HTTPException(404, "Series not found")
        result = meta_for(records[0])
        videos = {}
        for record in records:
            season, episode = record["season"], record["episode"]
            videos.setdefault((season, episode), {
                "id": f"{item_id}:{season}:{episode}", "title": f"S{season:02d}E{episode:02d}",
                "season": season, "episode": episode, "released": record["posted_at"],
                "available": True,
            })
        result["videos"] = list(videos.values())
        return {"meta": result}
    record = await lookup_local(request, item_id) if media_type == "movie" else None
    if record is None:
        raise HTTPException(404, "Movie not found")
    return {"meta": meta_for(record)}


async def stream_records(request: Request, media_type: str, item_id: str) -> list[dict]:
    db = request.app.state.db
    telegram = request.app.state.telegram
    allowed = telegram.allowed_chats
    streamable = getattr(telegram, "streamable_chats", allowed)
    live_enabled = (
        request.app.state.settings.telegram_live_search and hasattr(telegram, "live_search")
    )
    if media_type == "movie":
        if IMDB.fullmatch(item_id):
            records = await db.by_imdb(item_id, streamable)
            if not records and live_enabled:
                records = await telegram.live_search("movie", item_id)
            return records
        record = await lookup_local(request, item_id)
        if not record:
            return []
        return await db.by_imdb(record["imdb_id"], streamable) if record["imdb_id"] else [record]
    if media_type == "series":
        match = IMDB_EPISODE_ID.fullmatch(item_id)
        if match:
            imdb_id, season, episode = match[1], int(match[2]), int(match[3])
            records = await db.by_imdb(imdb_id, streamable, "series", season, episode)
            if not records and live_enabled:
                records = await telegram.live_search("series", imdb_id, season, episode)
            return records
        match = LOCAL_EPISODE_ID.fullmatch(item_id)
        if match:
            return await db.series_files(match[1], allowed, int(match[2]), int(match[3]))
        # Message-specific IDs remain usable for diagnostics and older clients.
        record = await lookup_local(request, item_id, "series")
        if record and record["season"] is not None and record["episode"] is not None:
            return await db.series_files(
                record["series_key"], allowed, record["season"], record["episode"]
            )
    return []


@router.get("/stream/{media_type}/{item_id}.json")
async def stream(request: Request, media_type: str, item_id: str):
    records = await stream_records(request, media_type, item_id)
    settings = request.app.state.settings
    streams = []
    # Prefer the highest labeled resolution; file size breaks ties only.
    def rank(record):
        resolution = re.search(r"(\d{3,4})[pi]", record["quality"])
        return (int(resolution[1]) if resolution else 0, record["size"])

    for record in sorted(records, key=rank, reverse=True):
        description = (
            f"{record['filename']}\n{record['quality']} • {record['size'] / 1024**3:.2f} GiB"
        )
        # Stremio treats title as an alias for description. Sending both causes
        # a duplicate-field parse error, even when their values are identical.
        streams.append({
            "name": "Telegram", "title": description,
            "url": f"{settings.public_base_url}{settings.route_prefix}/video/"
                   f"{record['chat_id']}/{record['message_id']}",
            "behaviorHints": {
                "notWebReady": True, "filename": record["filename"], "videoSize": record["size"],
            },
        })
        if media_type == "series":
            streams[-1]["behaviorHints"]["bingeGroup"] = f"telegram-{record['quality']}"
    return {"streams": streams}

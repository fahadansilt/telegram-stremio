"""Bounded-memory random access to Telegram documents (Telethon 1.45.0 adapter)."""

import asyncio
import hashlib
import hmac
import logging
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import suppress

from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from telethon import errors, functions, types
from telethon.client.downloads import _CdnRedirect

from app.cache import ChunkCache

log = logging.getLogger(__name__)
CHUNK_SIZE = 512 * 1024
PREFETCH_CHUNKS = 3
MAX_CHUNK_TIMEOUT = 8.0
MAX_FLOOD_SLEEP = 30
MAX_TRANSIENT_RETRIES = 3
_DONE = object()


async def timed(awaitable, timeout: float):
    async with asyncio.timeout(timeout):
        return await awaitable


async def cdn_chunks(
    client,
    sender,
    redirect,
    start: int,
    end: int,
    timeout: float,
    cache: ChunkCache | None = None,
    document_id: int | None = None,
    document_size: int | None = None,
):
    """Decrypt and authenticate complete hash blocks before exposing any CDN bytes.

    Hash/reupload requests go to the document's origin sender, not the account's DC.
    Telethon's public iter_download does not implement this redirect path. The small
    private-API surface here is why Telethon is pinned in requirements.txt.
    """
    cdn = await timed(client._get_cdn_client(redirect), timeout)
    hashes = {item.offset: item for item in redirect.file_hashes}
    position = start
    try:
        while position <= end:
            block = next((item for item in hashes.values()
                          if item.offset <= position < item.offset + item.limit), None)
            if block is None:
                items = await timed(client._call(sender, functions.upload.GetCdnFileHashesRequest(
                    redirect.file_token, position
                )), timeout)
                hashes = {item.offset: item for item in items}
                block = next((item for item in hashes.values()
                              if item.offset <= position < item.offset + item.limit), None)
            if block is None or not (0 < block.limit <= 1024 * 1024) or block.offset % 4096:
                raise OSError("Telegram CDN supplied an invalid or missing hash block")
            plaintext = bytearray()
            offset = block.offset
            while offset < block.offset + block.limit:
                # Respect Telegram's 1 MiB boundary, 4 KiB alignment and size constraints.
                request_size = CHUNK_SIZE
                while offset % request_size:
                    request_size //= 2
                request = functions.upload.GetCdnFileRequest(
                    redirect.file_token, offset, request_size
                )
                result = await timed(cdn._call(cdn._sender, request), timeout)
                if isinstance(result, types.upload.CdnFileReuploadNeeded):
                    request_reupload = functions.upload.ReuploadCdnFileRequest(
                        redirect.file_token, result.request_token
                    )
                    items = await timed(client._call(sender, request_reupload), timeout)
                    hashes.update({item.offset: item for item in items})
                    result = await timed(cdn._call(cdn._sender, request), timeout)
                if not isinstance(result, types.upload.CdnFile) or not result.bytes:
                    raise OSError("Telegram CDN returned no file data")
                iv = redirect.encryption_iv[:12] + (offset // 16).to_bytes(4, "big")
                cipher = Cipher(algorithms.AES(redirect.encryption_key), modes.CTR(iv))
                decryptor = cipher.decryptor()
                data = decryptor.update(result.bytes) + decryptor.finalize()
                needed = min(len(data), block.offset + block.limit - offset)
                plaintext.extend(data[:needed])
                offset += needed
                if offset % 4096 and offset < block.offset + block.limit:
                    raise OSError("Telegram CDN returned a truncated block")
            if not hmac.compare_digest(hashlib.sha256(plaintext).digest(), block.hash):
                raise OSError("Telegram CDN integrity check failed")
            if cache is not None and document_id is not None:
                _cache_verified_cdn_block(
                    cache, document_id, document_size, block.offset, plaintext
                )
            stop = min(block.offset + block.limit, end + 1)
            yield bytes(plaintext[position - block.offset:stop - block.offset])
            position = stop
            # Keep hash memory bounded during long downloads.
            hashes = {offset: item for offset, item in hashes.items() if offset >= position}
    finally:
        await cdn.disconnect()


def _cache_verified_cdn_block(
    cache: ChunkCache,
    document_id: int,
    document_size: int | None,
    block_offset: int,
    plaintext: bytearray,
) -> None:
    """Store CHUNK_SIZE-aligned slices from a SHA-256 verified CDN block."""
    block_end = block_offset + len(plaintext)
    chunk_offset = block_offset + (-block_offset % CHUNK_SIZE)
    while chunk_offset < block_end:
        start_in_block = chunk_offset - block_offset
        part = bytes(plaintext[start_in_block:start_in_block + CHUNK_SIZE])
        if len(part) == CHUNK_SIZE or (
            document_size is not None and chunk_offset + len(part) == document_size
        ):
            cache.put(document_id, chunk_offset, part)
        chunk_offset += CHUNK_SIZE


class _StreamError:
    def __init__(self, exc: BaseException):
        self.exc = exc


async def _produce_document_chunks(
    queue: asyncio.Queue,
    client,
    document,
    refresh: Callable[[], Awaitable],
    start: int,
    end: int,
    timeout: float,
    cache: ChunkCache | None = None,
) -> None:
    position = start
    recovery_attempts = 0
    transient_attempts = 0
    delivered_any = False

    async def emit(data: bytes) -> None:
        nonlocal delivered_any, transient_attempts
        await queue.put(data)
        delivered_any = True
        transient_attempts = 0

    try:
        while position <= end:
            while position <= end and cache is not None:
                aligned_cached = position - position % CHUNK_SIZE
                cached = cache.get(document.id, aligned_cached)
                if cached is None:
                    break
                skip = position - aligned_cached
                data = cached[skip:skip + end - position + 1]
                if not data:
                    break
                position += len(data)
                await emit(data)
            if position > end:
                break
            aligned = position - position % CHUNK_SIZE
            iterator = client.iter_download(
                document, offset=aligned, request_size=CHUNK_SIZE,
                chunk_size=CHUNK_SIZE, file_size=document.size,
            )
            # Telethon initializes this lazily. A timeout during sender creation must
            # still be safe to close, without masking the original failure.
            iterator._sender = None
            try:
                offset = aligned
                while position <= end:
                    if offset > aligned and cache is not None:
                        cached = cache.get(document.id, offset)
                        if cached is not None:
                            skip = max(0, position - offset)
                            data = cached[skip:skip + end - position + 1]
                            if data:
                                position += len(data)
                                await emit(data)
                                break
                    try:
                        chunk = await timed(anext(iterator), min(timeout, MAX_CHUNK_TIMEOUT))
                    except StopAsyncIteration as exc:
                        raise OSError("Telegram document ended before the requested range") from exc
                    if not chunk:
                        raise OSError("Telegram returned an empty chunk")
                    raw = bytes(chunk)
                    if cache is not None and offset % CHUNK_SIZE == 0:
                        cache.put(document.id, offset, raw)
                    skip = max(0, position - offset)
                    data = raw[skip:skip + end - position + 1]
                    offset += len(raw)
                    if data:
                        position += len(data)
                        await emit(data)
            except _CdnRedirect as exc:
                cdn_reader = cdn_chunks(
                    client, iterator._sender, exc.cdn_redirect, position, end, timeout,
                    cache=cache, document_id=document.id, document_size=document.size,
                )
                try:
                    async for chunk in cdn_reader:
                        position += len(chunk)
                        await emit(chunk)
                except errors.RPCError as rpc_exc:
                    # These CDN errors aren't named classes in Telethon's error table.
                    if rpc_exc.message not in {"FILE_TOKEN_INVALID", "REQUEST_TOKEN_INVALID"}:
                        raise
                    recovery_attempts += 1
                    if recovery_attempts > 3:
                        raise
                    # Re-enter getFile at the current offset to obtain a new redirect/token.
                finally:
                    await cdn_reader.aclose()
            except (errors.FileReferenceExpiredError, errors.FilerefUpgradeNeededError):
                recovery_attempts += 1
                if recovery_attempts > 3:
                    raise
                fresh = await refresh()
                if fresh.document.id != document.id or fresh.document.size != document.size:
                    raise OSError("Telegram document changed during playback") from None
                document = fresh.document
            except errors.FloodWaitError as exc:
                if not delivered_any or exc.seconds > MAX_FLOOD_SLEEP:
                    raise
                transient_attempts += 1
                if transient_attempts > MAX_TRANSIENT_RETRIES:
                    raise
                log.warning(
                    "Telegram rate limited download for %ss at offset %s; pausing before retry",
                    exc.seconds, position,
                )
                await asyncio.sleep(exc.seconds)
            except (TimeoutError, errors.TimedOutError, ConnectionError) as exc:
                if not delivered_any:
                    raise
                transient_attempts += 1
                if transient_attempts > MAX_TRANSIENT_RETRIES:
                    raise
                log.warning(
                    "Transient Telegram error (%s) at offset %s; retrying",
                    type(exc).__name__, position,
                )
                await asyncio.sleep(0.2)
            finally:
                await iterator.close()
        await queue.put(_DONE)
    except Exception as exc:
        await queue.put(_StreamError(exc))


async def read_document(
    client,
    document,
    refresh: Callable[[], Awaitable],
    start: int,
    end: int,
    timeout: float,
    cache: ChunkCache | None = None,
) -> AsyncIterator[bytes]:
    queue: asyncio.Queue = asyncio.Queue(maxsize=PREFETCH_CHUNKS)
    producer = asyncio.create_task(
        _produce_document_chunks(queue, client, document, refresh, start, end, timeout, cache),
        name="telegram-chunk-prefetch",
    )
    try:
        while True:
            item = await queue.get()
            if item is _DONE:
                break
            if isinstance(item, _StreamError):
                raise item.exc
            yield item
    finally:
        if not producer.done():
            producer.cancel()
        with suppress(asyncio.CancelledError):
            await producer

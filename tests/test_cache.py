from types import SimpleNamespace

import pytest

from app.cache import ChunkCache
from app.reader import CHUNK_SIZE, read_document
from tests.fakes import FakeClient, data_at
from tests.test_reader_cdn import RedirectClient


def test_chunk_cache_evicts_lru_and_tracks_bytes():
    cache = ChunkCache(max_bytes=10)
    cache.put(1, 0, b"aaaaa")
    cache.put(1, 512, b"bbbbb")
    assert cache.current_bytes == 10
    assert cache.get(1, 0) == b"aaaaa"  # Promote (1, 0) to MRU.
    cache.put(1, 1024, b"ccccc")  # Should evict (1, 512).
    assert cache.get(1, 512) is None
    assert cache.get(1, 0) == b"aaaaa"
    assert cache.get(1, 1024) == b"ccccc"
    cache.put(1, 2048, b"x" * 11)  # Oversized entry is ignored.
    assert cache.current_bytes == 10
    cache.invalidate(1)
    assert cache.current_bytes == 0
    assert cache.stats()["entries"] == 0


def test_disabled_chunk_cache_is_noop():
    cache = ChunkCache(max_bytes=0)
    cache.put(1, 0, b"abc")
    assert cache.get(1, 0) is None
    assert cache.stats()["bytes_used"] == 0


async def test_read_document_uses_chunk_cache_and_skips_duplicate_rpcs():
    client = FakeClient()
    document = SimpleNamespace(id=99, size=CHUNK_SIZE * 3)
    cache = ChunkCache(max_bytes=CHUNK_SIZE * 4)

    first = b"".join([
        chunk async for chunk in read_document(client, document, None, 10, 500, 10, cache=cache)
    ])
    assert first == data_at(10, 491)
    assert client.reads == [0]

    # Overlapping seek within the same 512 KiB chunk hits RAM directly.
    second = b"".join([
        chunk async for chunk in read_document(client, document, None, 1000, 2000, 10, cache=cache)
    ])
    assert second == data_at(1000, 1001)
    assert client.reads == [0]
    assert cache.hits == 1

    # Pre-seed the middle chunk and verify a span across chunks 0..2 fetches only chunk 2.
    cache.put(99, CHUNK_SIZE, data_at(CHUNK_SIZE, CHUNK_SIZE))
    start = CHUNK_SIZE - 20
    end = CHUNK_SIZE * 2 + 20
    span = b"".join([
        chunk async for chunk in read_document(client, document, None, start, end, 10, cache=cache)
    ])
    assert span == data_at(start, end - start + 1)
    assert client.reads == [0, CHUNK_SIZE * 2]


async def test_cdn_verified_chunks_are_cached_and_corrupt_chunks_are_never_cached():
    client = RedirectClient()
    document = SimpleNamespace(id=42, size=client.size)
    cache = ChunkCache(max_bytes=CHUNK_SIZE * 4)

    first = b"".join([
        chunk async for chunk in read_document(client, document, None, 5, 500, 10, cache=cache)
    ])
    assert first == data_at(5, 496)
    assert len(client.cdns) == 1

    second = b"".join([
        chunk async for chunk in read_document(client, document, None, 100, 900, 10, cache=cache)
    ])
    assert second == data_at(100, 801)
    assert len(client.cdns) == 1

    corrupt_client = RedirectClient(corrupt=True)
    bad_cache = ChunkCache(max_bytes=CHUNK_SIZE * 4)
    reader = read_document(
        corrupt_client, SimpleNamespace(id=77, size=corrupt_client.size),
        None, 0, 100, 10, cache=bad_cache,
    )
    with pytest.raises(OSError, match="integrity"):
        await anext(reader)
    assert bad_cache.stats()["entries"] == 0


async def test_http_range_probes_share_chunk_cache_and_report_health(service):
    path = "/video/-1001234567890/456"
    r1 = await service.http.get(path, headers={"Range": "bytes=0-99"})
    r2 = await service.http.get(path, headers={"Range": "bytes=100-199"})
    assert r1.status_code == 206 and r2.status_code == 206
    assert r1.content == data_at(0, 100)
    assert r2.content == data_at(100, 100)
    assert service.telegram.client.reads == [0]
    health = (await service.http.get("/health")).json()
    assert health["chunk_cache"]["hits"] >= 1
    assert health["chunk_cache"]["entries"] >= 1

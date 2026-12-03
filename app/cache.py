"""Bounded in-memory LRU cache for aligned Telegram document chunks."""

from collections import OrderedDict


class ChunkCache:
    """Keep recently read 512 KiB chunks in RAM within a strict byte budget."""

    def __init__(self, max_bytes: int):
        self.max_bytes = max(0, max_bytes)
        self._entries: OrderedDict[tuple[int, int], bytes] = OrderedDict()
        self.current_bytes = 0
        self.hits = 0
        self.misses = 0

    def get(self, document_id: int, offset: int) -> bytes | None:
        if self.max_bytes <= 0:
            return None
        key = (document_id, offset)
        data = self._entries.get(key)
        if data is None:
            self.misses += 1
            return None
        self._entries.move_to_end(key)
        self.hits += 1
        return data

    def put(self, document_id: int, offset: int, data: bytes) -> None:
        if self.max_bytes <= 0 or not data or len(data) > self.max_bytes:
            return
        key = (document_id, offset)
        existing = self._entries.pop(key, None)
        if existing is not None:
            self.current_bytes -= len(existing)
        while self.current_bytes + len(data) > self.max_bytes and self._entries:
            _, evicted = self._entries.popitem(last=False)
            self.current_bytes -= len(evicted)
        self._entries[key] = data
        self.current_bytes += len(data)

    def invalidate(self, document_id: int) -> None:
        keys = [key for key in self._entries if key[0] == document_id]
        for key in keys:
            evicted = self._entries.pop(key)
            self.current_bytes -= len(evicted)

    def stats(self) -> dict[str, int]:
        return {
            "entries": len(self._entries),
            "bytes_used": self.current_bytes,
            "max_bytes": self.max_bytes,
            "hits": self.hits,
            "misses": self.misses,
        }

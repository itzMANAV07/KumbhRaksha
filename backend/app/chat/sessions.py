"""In-memory chat session store with 2-hour TTL and bounded LRU eviction."""
from __future__ import annotations

from collections import OrderedDict
import time
from typing import Any, Callable, Iterator, MutableMapping, Optional

DEFAULT_TTL_SECONDS = 2 * 60 * 60  # 2 hours
DEFAULT_MAX_ENTRIES = 10_000


class SessionStore(MutableMapping[str, dict[str, Any]]):
    """TTL-expiring, max-capacity session store holding language, lite, and consent_pending."""

    def __init__(
        self,
        ttl_seconds: float = DEFAULT_TTL_SECONDS,
        max_entries: int = DEFAULT_MAX_ENTRIES,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.ttl_seconds = ttl_seconds
        self.max_entries = max_entries
        self._clock = clock
        self._data: OrderedDict[str, tuple[float, dict[str, Any]]] = OrderedDict()

    def _purge_expired(self, now: Optional[float] = None) -> None:
        current = self._clock() if now is None else now
        expired = [
            key
            for key, (ts, _) in self._data.items()
            if current - ts >= self.ttl_seconds
        ]
        for key in expired:
            del self._data[key]

    def get_or_create(self, chat_id: str) -> dict[str, Any]:
        now = self._clock()
        self._purge_expired(now)
        if chat_id in self._data:
            _, session = self._data[chat_id]
            self._data[chat_id] = (now, session)
            self._data.move_to_end(chat_id)
            return session
        while len(self._data) >= self.max_entries:
            self._data.popitem(last=False)
        session: dict[str, Any] = {
            "language": "en",
            "lite": False,
            "consent_pending": None,
        }
        self._data[chat_id] = (now, session)
        return session

    def __getitem__(self, chat_id: str) -> dict[str, Any]:
        now = self._clock()
        self._purge_expired(now)
        _, session = self._data[chat_id]
        self._data[chat_id] = (now, session)
        self._data.move_to_end(chat_id)
        return session

    def __setitem__(self, chat_id: str, value: dict[str, Any]) -> None:
        now = self._clock()
        self._purge_expired(now)
        normalized = {
            "language": value.get("language", "en"),
            "lite": bool(value.get("lite", False)),
            "consent_pending": value.get("consent_pending"),
        }
        if chat_id not in self._data:
            while len(self._data) >= self.max_entries:
                self._data.popitem(last=False)
        self._data[chat_id] = (now, normalized)
        self._data.move_to_end(chat_id)

    def __delitem__(self, chat_id: str) -> None:
        del self._data[chat_id]

    def __iter__(self) -> Iterator[str]:
        self._purge_expired()
        return iter(list(self._data.keys()))

    def __len__(self) -> int:
        self._purge_expired()
        return len(self._data)

    def clear(self) -> None:
        self._data.clear()


session_store = SessionStore()

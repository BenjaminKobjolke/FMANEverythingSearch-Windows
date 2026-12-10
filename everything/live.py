"""Item source for the Alt+E live picker.

fman++ calls the item source on the GUI thread on every keystroke, and an
Everything search can block for seconds (or, when Everything hangs, until the
10 s timeout). So the source never searches itself: it answers from a
per-query cache and runs the search on a debounced timer thread, then asks the
picker to refresh.
"""
import os
import threading
from typing import Callable, Dict, List, Optional

from fman import QuicksearchItem

from .core import (
    LOG_HINT,
    MAX_RESULTS,
    MIN_SEARCH_LENGTH,
    NO_MATCH_MSG,
    SEARCH_FAILED_MSG,
    SearchUnavailable,
)
from .settings import logger

DEBOUNCE_SECONDS = 0.15
TYPE_MORE_TEXT = f"Type at least {MIN_SEARCH_LENGTH} characters"
SEARCHING_TEXT = "Searching Everything..."
# Bounds memory over a long picker session; refilling the cache is cheap.
MAX_CACHED_QUERIES = 50


def _start_timer(delay: float, fn: Callable[[], None]) -> threading.Timer:
    timer = threading.Timer(delay, fn)
    timer.daemon = True
    timer.start()
    return timer


def _hit_row(result: dict) -> QuicksearchItem:
    path = result["path"]
    return QuicksearchItem(
        path, title=result["filename"], description=os.path.dirname(path)
    )


def _message_row(title: str, description: str = "") -> QuicksearchItem:
    return QuicksearchItem(None, title=title, description=description)


class LiveSearch:
    """Debounced, cached Everything search handed to show_quicksearch."""

    def __init__(
        self,
        search: Callable[[str], tuple],
        delay: float = DEBOUNCE_SECONDS,
        start_timer: Callable = _start_timer,
    ) -> None:
        self._search = search
        self._delay = delay
        self._start_timer = start_timer
        self._rows: Dict[str, List] = {}
        self._shown: list = [_message_row(SEARCHING_TEXT)]
        self._pending = None
        self._refresh: Optional[Callable[[], None]] = None
        self._lock = threading.Lock()

    def set_refresh(self, fn: Callable[[], None]) -> None:
        self._refresh = fn

    def __call__(self, query: str) -> list:
        if len(query) < MIN_SEARCH_LENGTH:
            return [_message_row(TYPE_MORE_TEXT)]
        with self._lock:
            cached = self._rows.get(query)
            if cached is not None:
                self._shown = cached
                return cached
            if self._pending is not None:
                self._pending.cancel()
            self._pending = self._start_timer(
                self._delay, lambda: self._lookup(query)
            )
            # Keep the last rows while typing so the list does not flicker.
            return self._shown

    def stop(self) -> None:
        with self._lock:
            if self._pending is not None:
                self._pending.cancel()
                self._pending = None

    def _lookup(self, query: str) -> None:
        rows = self._search_rows(query)
        with self._lock:
            if len(self._rows) >= MAX_CACHED_QUERIES:
                self._rows.clear()
            self._rows[query] = rows
        if self._refresh is not None:
            self._refresh()

    def _search_rows(self, query: str) -> list:
        try:
            count, results = self._search(query)
        except SearchUnavailable as error:
            return [_message_row(error.headline, error.cell_remedy)]
        except Exception:
            # A dying timer thread would leave the picker stuck on "Searching".
            logger.error(f"Live search failed for '{query}'", exc_info=True)
            return [_message_row(SEARCH_FAILED_MSG, LOG_HINT)]
        if not results:
            return [_message_row(NO_MATCH_MSG.format(query))]
        return [_hit_row(result) for result in results[:MAX_RESULTS]]

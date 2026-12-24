"""Item source for the Alt+E live picker.

fman++ calls the item source on the GUI thread on every keystroke, and an
Everything search can block for seconds (or, when Everything hangs, until the
30 s timeout). So the source never searches itself: it answers from a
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
RESTARTING_TEXT = "Restarting Everything..."
RESTARTING_HINT = "The search runs again when it is ready."
LOADING_HINT = "The search starts by itself."
RESTART_HINT = "Press Enter to restart Everything and search again."
RETRY_HINT = "Press Enter to try again."
# Value of a row whose Enter restarts Everything; hits have an absolute path.
RESTART = "restart-everything"
# Value of a status row that changes by itself; Enter on it does nothing.
BUSY = "everything-busy"
LOADING_POLL_SECONDS = 2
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


def _failure_row(error: SearchUnavailable) -> QuicksearchItem:
    if error.can_restart:
        return QuicksearchItem(
            RESTART, title=error.headline, description=RESTART_HINT
        )
    if error.is_loading:
        return QuicksearchItem(
            BUSY, title=error.headline,
            description=f"{error.cell_remedy} {LOADING_HINT}",
        )
    return _message_row(error.headline, error.cell_remedy)


class LiveSearch:
    """Debounced, cached Everything search handed to show_search_window."""

    def __init__(
        self,
        search: Callable[[str], tuple],
        restart: Callable[[], None],
        delay: float = DEBOUNCE_SECONDS,
        start_timer: Callable = _start_timer,
    ) -> None:
        self._search = search
        self._restart = restart
        self._restarting = False
        self._delay = delay
        self._start_timer = start_timer
        self._rows: Dict[str, List] = {}
        self._shown: list = [_message_row(SEARCHING_TEXT)]
        self._query: Optional[str] = None  # What the picker asked for last.
        self._pending = None
        self._refresh: Optional[Callable[[], None]] = None
        self._lock = threading.Lock()

    def set_refresh(self, fn: Callable[[], None]) -> None:
        self._refresh = fn

    def __call__(self, query: str) -> list:
        if self._restarting:
            return [QuicksearchItem(
                BUSY, title=RESTARTING_TEXT, description=RESTARTING_HINT
            )]
        if len(query) < MIN_SEARCH_LENGTH:
            return [_message_row(TYPE_MORE_TEXT)]
        with self._lock:
            self._query = query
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

    def restart(self, query: str) -> None:
        """Restart Everything in the background, then search `query` again."""
        with self._lock:
            if self._restarting:
                return
            self._restarting = True
        # Not kept in _pending: once begun it must finish even if the picker is
        # closed, or Everything could stay ended.
        self._start_timer(self._delay, lambda: self._run_restart(query))

    def _run_restart(self, query: str) -> None:
        failure = None
        try:
            self._restart()
        except SearchUnavailable as error:
            failure = QuicksearchItem(
                RESTART, title=error.headline,
                description=f"{error.cell_remedy} {RETRY_HINT}",
            )
        except Exception:
            logger.error("Restarting Everything failed", exc_info=True)
            failure = _message_row(SEARCH_FAILED_MSG, LOG_HINT)
        with self._lock:
            self._rows.clear()
            if failure is not None:
                self._rows[query] = [failure]
            self._shown = [_message_row(SEARCHING_TEXT)]
            self._restarting = False
        if self._refresh is not None:
            self._refresh()

    def stop(self) -> None:
        with self._lock:
            self._query = None
            if self._pending is not None:
                self._pending.cancel()
                self._pending = None

    def _lookup(self, query: str) -> None:
        rows = self._search_rows(query)
        with self._lock:
            if len(self._rows) >= MAX_CACHED_QUERIES:
                self._rows.clear()
            self._rows[query] = rows
            if query == self._query:
                # Also for what is typed next: a failure applies to every query.
                self._shown = rows
            if rows[0].value == BUSY:
                # Only the query on screen is asked again, so forget the others.
                self._rows = {query: rows} if query == self._query else {}
                if query == self._query:
                    self._pending = self._start_timer(
                        LOADING_POLL_SECONDS, lambda: self._lookup(query)
                    )
        if self._refresh is not None:
            self._refresh()

    def _search_rows(self, query: str) -> list:
        try:
            count, results = self._search(query)
        except SearchUnavailable as error:
            return [_failure_row(error)]
        except Exception:
            # A dying timer thread would leave the picker stuck on "Searching".
            logger.error(f"Live search failed for '{query}'", exc_info=True)
            return [_message_row(SEARCH_FAILED_MSG, LOG_HINT)]
        if not results:
            return [_message_row(NO_MATCH_MSG.format(query))]
        return [_hit_row(result) for result in results[:MAX_RESULTS]]

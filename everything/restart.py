"""Get a frozen or closed Everything running again.

Everything consists of a service, which reads the drives, and an app, which
owns the index and answers searches. Usually it is the app that freezes while
the service keeps running, so the app is what gets ended and started here. It
runs without administrator rights; only a stopped service needs the UAC prompt.
"""
import os
import time
from typing import Callable, Optional

from . import windows
from .core import (
    INDEXING_MSG, INDEXING_REMEDY, LOADING_MSG, SearchUnavailable, Timeout,
    _call_with_timeout,
)
from .settings import logger

# Only until it answers; loading the index can take minutes and is shown as status.
READY_SECONDS = 30
READY_POLL_SECONDS = 0.5
READY_CALL_SECONDS = 5

# (headline, remedy) pairs, short enough for one picker row.
NOT_FOUND = ("Everything.exe was not found.", "Start Everything yourself.")
ELEVATED = ("Everything runs as administrator.", "Restart it yourself.")
NOT_ENDED = ("Everything could not be closed.", "End it in Task Manager.")
NOT_STARTED = ("Everything could not be started.", "Start it yourself.")
SERVICE_NOT_STARTED = (
    "The Everything service was not started.", "Allow the administrator prompt."
)
NOT_READY = ("Everything does not answer yet.", "It was started, but is busy.")
FAILURES = (
    NOT_FOUND, ELEVATED, NOT_ENDED, NOT_STARTED, SERVICE_NOT_STARTED, NOT_READY
)


def find_app() -> str:
    """Path of Everything.exe: the running one, else the installed one."""
    pid = app_pid()
    exe = windows.process_exe(pid) if pid is not None else windows.installed_exe()
    if not exe:
        raise _failure(NOT_FOUND)
    return exe


def end_frozen_app(hung_pid: Optional[int], silent: bool) -> None:
    """
    End the app `hung_pid` and free the DLL call that is blocked on it.

    An app started since the hang is left alone, and so is one that answers
    again: it was only slow, and ending it costs minutes of loading the index.
    `silent` means it answered all along but never returned the search.
    """
    pid = app_pid()
    if pid is not None and pid == hung_pid \
            and (silent or not windows.app_answers()):
        logger.info(f"Ending frozen Everything app, pid {pid}")
        try:
            windows.terminate(pid)
        except PermissionError:
            raise _failure(ELEVATED)
        except OSError as e:
            logger.error(f"Could not end Everything: {e}")
            raise _failure(NOT_ENDED)
    windows.release_blocked_calls()


def start_app(exe: str) -> None:
    """Start what is not running: the service, then the app."""
    service_ok = not windows.service_stopped() or windows.start_service()
    if app_pid() is None:
        logger.info(f"Starting {exe}")
        try:
            windows.launch(exe)
        except OSError as e:
            logger.error(f"Could not start Everything: {e}")
            raise _failure(NOT_STARTED)
    if not service_ok:
        # Only now, so declining the prompt does not leave the app ended.
        raise _failure(SERVICE_NOT_STARTED)


def wait_until_ready(
    is_ready: Callable[[], bool], secs: float = READY_SECONDS,
    pause: float = READY_POLL_SECONDS,
) -> None:
    deadline = time.monotonic() + secs
    while time.monotonic() < deadline:
        try:
            if _call_with_timeout(is_ready, READY_CALL_SECONDS):
                return
        except Timeout:
            pass  # Not answering yet; keep waiting.
        time.sleep(pause)
    raise _failure(NOT_READY)


def index_problem() -> SearchUnavailable:
    """Why a running Everything has no index: still loading, or no service."""
    if windows.service_stopped():
        return _failure((INDEXING_MSG, INDEXING_REMEDY))
    status, seconds = windows.app_status()
    remedy = status or "Loading its index."
    if seconds:
        remedy += f"\nStarted {seconds // 60}:{seconds % 60:02} minutes ago."
    return SearchUnavailable(LOADING_MSG, remedy, is_loading=True)


def _failure(text: tuple) -> SearchUnavailable:
    return SearchUnavailable(*text, can_restart=True)


def app_pid() -> Optional[int]:
    """The process that answers searches, or None when there is none."""
    pid = windows.window_pid()
    if pid is None:
        return None
    name = os.path.basename(windows.process_exe(pid)).lower()
    # Any program can use this window class; end_frozen_app() must not end it.
    return pid if name.startswith('everything') else None

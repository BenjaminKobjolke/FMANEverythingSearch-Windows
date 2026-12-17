import os
import urllib.parse
from fman import DirectoryPaneCommand
from fman.url import as_url, dirname, splitscheme

from .core import (
    MIN_SEARCH_LENGTH, NO_MATCH_MSG, SearchUnavailable, StatusMessage,
)
from .filesystem import get_everything_fs
from .live import BUSY, RESTART, LiveSearch
from .search import scoped_query
from .settings import logger

# Last term the user confirmed in the prompt, kept so a failed search (Everything
# down, no results, too short) can be retried without retyping it. Preselected in
# the next prompt, so Enter repeats it and Del/typing replaces it.
# ponytail: process-local only; persist via save_json if it should survive restarts.
_last_search_term = ''

LIVE_TITLE = 'Everything (Shift+Enter: show all in the pane)'

def _set_everything_path(pane_command):
    """
    Prompts the user for a search term and sets the path for the Everything file system.

    Args:
        pane_command: The DirectoryPaneCommand object.
    """
    global _last_search_term
    from . import show_prompt

    # Show prompt to enter search term, prefilled with the previous one and fully
    # selected.
    search_term, ok = show_prompt(
        f"Enter search term (minimum {MIN_SEARCH_LENGTH} characters)",
        _last_search_term,
        0, len(_last_search_term)
    )

    # Check if user cancelled or entered a valid search term
    if not ok:
        logger.info("User cancelled search prompt")
        return  # User cancelled

    _last_search_term = search_term
    logger.info(f"User entered search term: '{search_term}'")
    return _search_and_show(pane_command.pane, search_term)

def _search_and_show(pane, search_term, scope_folder=None):
    """
    Searches Everything and shows the hits as the pane's result list; alerts
    instead when the term is too short, Everything fails or nothing matches.
    `scope_folder` limits the search to that local folder and its subfolders.
    """
    from . import show_alert

    if len(search_term) < MIN_SEARCH_LENGTH:
        logger.warning(f"Search term too short: '{search_term}'")
        show_alert(f"Please enter at least {MIN_SEARCH_LENGTH} characters.")
        return

    query = scoped_query(scope_folder, search_term) if scope_folder else search_term

    # Search here, before navigating. This runs on fman's command thread, where
    # blocking - and therefore a modal alert - is safe; iterdir() runs on the pane
    # model, where it is not. On success the results are cached, so the iterdir()
    # that follows set_path() is a pure cache read.
    try:
        with StatusMessage(f"Searching Everything for '{search_term}'..."):
            count, results = get_everything_fs().update_search(query)
    except SearchUnavailable as e:
        show_alert(e.alert_text)
        return
    if not results:
        show_alert(NO_MATCH_MSG.format(search_term))
        return

    # URL encode the query to handle special characters like colons
    encoded_search_term = urllib.parse.quote(query)
    logger.info(f"Encoded search term: '{encoded_search_term}'")

    # Set the path to our custom file system with the encoded search term as a parameter
    # Use a slash instead of a question mark
    pane.set_path(f"everything:///{encoded_search_term}")
    logger.info(f"Set path to everything:///{encoded_search_term}")
    return True

class Everything(DirectoryPaneCommand):
    def __call__(self):
        logger.info("Everything plugin started")

        _set_everything_path(self)

class EverythingLive(DirectoryPaneCommand):
    """
    Alt+E: a window that shows Everything's hits while typing. Enter opens a
    file's folder with the cursor on it, or a folder; Shift+Enter shows all hits
    in the pane list. Needs fman++ (set_refresh, alt_accept).
    """
    def __call__(self):
        _live_search(self.pane)

def _live_search(pane, scope_folder=None):
    """
    Runs the live search and opens what the user picked. Enter on a failure
    restarts Everything. There and on status rows the window is opened again,
    because fman closes it on every Enter.
    """
    global _last_search_term
    from . import restart_and_wait, search_everything, show_search_window

    search, title = search_everything, LIVE_TITLE
    if scope_folder:
        title = f"Everything in {scope_folder}"

        def search(query):
            return search_everything(scoped_query(scope_folder, query))

    live = LiveSearch(search, restart_and_wait)
    try:
        while True:
            result = show_search_window(
                live, query=_last_search_term, set_refresh=live.set_refresh,
                alt_accept=True, title=title,
            )
            if not result or result[1] not in (RESTART, BUSY):
                break
            _last_search_term = result[0]
            if result[1] == RESTART:
                live.restart(_last_search_term)
    finally:
        live.stop()
    if not result:
        return
    query, path, to_pane = result
    _last_search_term = query
    if path is None and not to_pane:
        return  # a message row (hint, no match, error)
    # The window stays open while the user works in the panes, so this pane may
    # have lost the focus or be closed by now.
    panes = pane.window.get_panes()
    if pane not in panes:
        pane = panes[0]
    pane.focus()
    if to_pane:
        _search_and_show(pane, query, scope_folder)
    elif os.path.isdir(path):
        pane.set_path(as_url(path))
    else:
        url = as_url(path)
        pane.set_path(dirname(url), callback=lambda: pane.place_cursor_at(url))

def _local_folder(pane):
    """The pane's folder as a native path, or None outside file:// folders."""
    scheme, path = splitscheme(pane.get_path())
    return os.path.normpath(path) if scheme == 'file://' else None

class EverythingInThisFolder(DirectoryPaneCommand):
    def is_visible(self):
        return _local_folder(self.pane) is not None

    def __call__(self):
        from . import show_alert
        folder = _local_folder(self.pane)
        if folder is None:
            show_alert("Everything in this folder works only in a folder on disk.")
            return
        _live_search(self.pane, folder)

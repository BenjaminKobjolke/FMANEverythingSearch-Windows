import os
import urllib.parse
from fman import DirectoryPaneCommand
from fman.url import as_url, dirname, splitscheme

from .core import (
    MIN_SEARCH_LENGTH, NO_MATCH_MSG, SearchUnavailable, StatusMessage,
)
from .filesystem import get_everything_fs
from .live import LiveSearch
from .search import scoped_query
from .settings import logger

# Last term the user confirmed in the prompt, kept so a failed search (Everything
# down, no results, too short) can be retried without retyping it. Preselected in
# the next prompt, so Enter repeats it and Del/typing replaces it.
# ponytail: process-local only; persist via save_json if it should survive restarts.
_last_search_term = ''

LIVE_TITLE = 'Everything (Shift+Enter: show all in the pane)'

def _set_everything_path(pane_command, scope_folder=None):
    """
    Prompts the user for a search term and sets the path for the Everything file system.

    Args:
        pane_command: The DirectoryPaneCommand object.
        scope_folder: Local folder to limit the search to (with subfolders), or
            None to search everywhere.
    """
    global _last_search_term
    from . import show_prompt

    # Show prompt to enter search term, prefilled with the previous one and fully
    # selected.
    minimum = f"(minimum {MIN_SEARCH_LENGTH} characters)"
    prompt = (f"Search in {scope_folder} {minimum}" if scope_folder
              else f"Enter search term {minimum}")
    search_term, ok = show_prompt(
        prompt, _last_search_term,
        0, len(_last_search_term)
    )

    # Check if user cancelled or entered a valid search term
    if not ok:
        logger.info("User cancelled search prompt")
        return  # User cancelled

    _last_search_term = search_term
    logger.info(f"User entered search term: '{search_term}'")
    return _search_and_show(pane_command, search_term, scope_folder)

def _search_and_show(pane_command, search_term, scope_folder=None):
    """
    Searches Everything and shows the hits as the pane's result list; alerts
    instead when the term is too short, Everything fails or nothing matches.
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
    pane_command.pane.set_path(f"everything:///{encoded_search_term}")
    logger.info(f"Set path to everything:///{encoded_search_term}")
    return True

class Everything(DirectoryPaneCommand):
    def __call__(self):
        logger.info("Everything plugin started")

        _set_everything_path(self)

class EverythingLive(DirectoryPaneCommand):
    """
    Alt+E: a picker that shows Everything's hits while typing. Enter opens a
    file's folder with the cursor on it, or a folder; Shift+Enter shows all hits
    in the pane list. Needs fman++ (set_refresh, alt_accept).
    """
    def __call__(self):
        global _last_search_term
        from . import search_everything, show_quicksearch

        live = LiveSearch(search_everything)
        try:
            result = show_quicksearch(
                live, query=_last_search_term, set_refresh=live.set_refresh,
                alt_accept=True, title=LIVE_TITLE,
            )
        finally:
            live.stop()
        if not result:
            return
        query, path, to_pane = result
        _last_search_term = query
        if to_pane:
            _search_and_show(self, query)
        elif path is None:
            return  # a message row (hint, no match, error)
        elif os.path.isdir(path):
            self.pane.set_path(as_url(path))
        else:
            url = as_url(path)
            self.pane.set_path(dirname(url),
                               callback=lambda: self.pane.place_cursor_at(url))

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
        _set_everything_path(self, scope_folder=folder)

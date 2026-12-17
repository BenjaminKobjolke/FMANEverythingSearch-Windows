import ctypes
import datetime
import os
import threading

from . import windows
from .api import api_listening, search_everything_api
from .core import (
    DLL_LOAD_ERROR, Error, HUNG_MSG, HUNG_REMEDY, MAX_RESULTS, NOT_RUNNING_MSG,
    NOT_RUNNING_REMEDY, Request, SEARCH_FAILED_MSG, SearchUnavailable, Timeout,
    _call_with_timeout, everything_dll,
)
from .restart import (
    app_pid, end_frozen_app, find_app, index_problem, start_app, wait_until_ready,
)
from .settings import SETTINGS, logger, log_file

# Once an IPC call has hung, the DLL stays wedged until restart_and_wait().
# Without this flag every later search leaks another permanently blocked thread
# and waits out the full timeout again.
_dll_hung = False
_hung_pid = None  # The app that call was waiting for.
_hung_silent = False  # It kept answering, but never returned the search.

# The Everything SDK keeps the query and its results in process globals, so two
# searches must never interleave; the live picker searches from timer threads.
_search_lock = threading.Lock()

def scoped_query(folder: str, term: str) -> str:
    """Everything query for `term` limited to `folder` and its subfolders."""
    # Trailing backslash so C:\proj does not also match C:\project.
    return f'"{os.path.join(folder, "")}" {term}'

def search_everything_dll(query):
    """
    Search Everything using the DLL API directly

    Args:
        query: The search query

    Returns:
        A tuple of (count, results) where results is a list of dictionaries
        with keys: filename, path, size, date_modified

    Raises:
        Exception: If the DLL search fails
    """
    try:
        # Log the original query
        logger.info(f"DLL search - Original query: '{query}'")

        # Check if the DLL is loaded
        if everything_dll is None:
            error_msg = "Everything DLL not loaded"
            logger.error(error_msg)
            raise Exception(error_msg)

        # Set the search query
        logger.info("Setting search query")
        # Call the DLL function directly
        everything_dll.Everything_SetSearchW(query)

        # Set request flags
        logger.info("Setting request flags")
        # Call the DLL function directly
        everything_dll.Everything_SetRequestFlags(
            Request.FullPathAndFileName | Request.DateModified | Request.Size
        )
        everything_dll.Everything_SetMax(MAX_RESULTS)

        # Execute the search
        logger.info("Executing search query")
        # Call the DLL function directly
        if not everything_dll.Everything_QueryW(True):
            error_code = everything_dll.Everything_GetLastError()
            error_msg = (
                f"Everything DLL search error: {Error.get_error_message(error_code)}"
            )
            logger.error(error_msg)
            raise Exception(error_msg)

        # Get the number of results
        count = everything_dll.Everything_GetNumResults()
        logger.info(f"DLL returned {count} results")

        # Process the results
        results = []
        for i in range(min(count, MAX_RESULTS)):
            # Get the full path and filename
            filename_buffer = ctypes.create_unicode_buffer(32767)  # MAX_PATH
            if everything_dll.Everything_GetResultFullPathNameW(
                i, filename_buffer, 32767
            ):
                filename = filename_buffer.value

                # Get the file size
                size = 0
                size_value = ctypes.c_ulonglong(0)
                if everything_dll.Everything_GetResultSize(i, ctypes.byref(size_value)):
                    size = size_value.value

                # Get the date modified
                date_modified = None
                date_value = ctypes.c_ulonglong(0)
                if everything_dll.Everything_GetResultDateModified(
                    i, ctypes.byref(date_value)
                ):
                    # Convert Windows file time to datetime
                    winticks = date_value.value
                    if winticks > 0:
                        try:
                            timestamp = (winticks - 116444736000000000) / 10000000
                            date_modified = datetime.datetime.fromtimestamp(timestamp)
                            date_modified = date_modified.isoformat()
                        except Exception as e:
                            logger.error(f"Error converting date: {str(e)}")

                # Add the result to the list
                if filename:
                    results.append({
                        'filename': os.path.basename(filename),
                        'path': filename,
                        'size': size,
                        'date_modified': date_modified
                    })

        logger.info(f"Processed {len(results)} results")
        return count, results
    except Exception as e:
        error_msg = f"Error searching Everything DLL: {str(e)}"
        logger.error(error_msg, exc_info=True)
        raise Exception(error_msg)

def _dll_probe_and_search(query):
    """
    Preflight then search, on the caller's thread. Runs inside _call_with_timeout,
    so all three IPC calls share one timeout instead of needing three.

    Raises:
        SearchUnavailable: if Everything is not running or is still indexing
    """
    if not everything_dll.Everything_GetMajorVersion():
        raise SearchUnavailable(NOT_RUNNING_MSG, NOT_RUNNING_REMEDY, can_restart=True)
    if not everything_dll.Everything_IsDBLoaded():
        raise index_problem()
    return search_everything_dll(query)

def _dll_ready():
    return bool(everything_dll.Everything_GetMajorVersion())

def restart_and_wait():
    """
    Restart Everything and block until it answers; its index may still be loading
    then. Raises SearchUnavailable with the reason if that fails.
    """
    global _dll_hung

    with _search_lock:
        exe = find_app()
        if _dll_hung:
            end_frozen_app(_hung_pid, _hung_silent)
            # Now, so a retry cannot end an app that is only loading its index.
            _dll_hung = False
        start_app(exe)
        wait_until_ready(_dll_ready)

def search_everything(query):
    """
    Search Everything using either the HTTP API or DLL API based on settings

    Args:
        query: The search query

    Returns:
        A tuple of (count, results) where results is a list of dictionaries
        with keys: filename, path, size, date_modified

    Raises:
        Exception: If the search fails
    """
    global _dll_hung, _hung_pid, _hung_silent

    with _search_lock:
        if SETTINGS['mode'] != 'dll':
            try:
                return search_everything_api(query)
            except Exception as e:
                raise SearchUnavailable(
                    "Everything API server unreachable.",
                    f"{SETTINGS['api_endpoint']} - {e}"
                )

        # Work out why the DLL path is unusable, if it is. None means "it worked".
        dll_problem = None
        if DLL_LOAD_ERROR:
            dll_problem = SearchUnavailable(*DLL_LOAD_ERROR)
        elif everything_dll is None:
            dll_problem = SearchUnavailable(
                "Everything DLL was not loaded.", f"See {log_file}"
            )
        elif _dll_hung:
            dll_problem = SearchUnavailable(HUNG_MSG, HUNG_REMEDY, can_restart=True)
        else:
            try:
                return _call_with_timeout(
                    lambda: _dll_probe_and_search(query), 10, windows.app_answers
                )
            except Timeout as e:
                _dll_hung, _hung_pid = True, app_pid()
                _hung_silent = not e.frozen
                logger.error("Everything DLL call timed out; disabling DLL mode")
                dll_problem = SearchUnavailable(
                    HUNG_MSG, HUNG_REMEDY, can_restart=True
                )
            except SearchUnavailable as e:
                dll_problem = e
            except Exception as e:
                dll_problem = SearchUnavailable(SEARCH_FAILED_MSG, str(e))

        # The DLL is out. Fall back to the API - but say so, rather than reporting a
        # localhost connection error for a problem that has nothing to do with it.
        if not api_listening(SETTINGS['api_endpoint']):
            logger.error(f"DLL search unavailable ({dll_problem.headline}), no API")
            raise dll_problem
        logger.error(
            f"DLL search unavailable ({dll_problem.headline}), falling back to API"
        )
        try:
            return search_everything_api(query)
        except Exception as api_error:
            # Full API error goes to the log only. Appending it to the dialog turns a
            # readable message into a wall of text about a subsystem the user is
            # probably not even using.
            logger.error(f"API fallback also failed: {api_error}")
            # The API fallback's own error stays in the log. Appending it to the dialog
            # doubles the message length to describe a subsystem the user is usually
            # not running, and pushes the actionable part off the screen.
            raise dll_problem

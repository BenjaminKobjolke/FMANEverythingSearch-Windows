"""
Checks the live search item source behind the Alt+E picker: short-query hint,
debounced search on a timer, per-query cache, and message rows for failures and
zero hits; and the EverythingLive command that accepts a picked row. Called from
check_everything.main() after the fman stubs are in place.
"""
import os
import shutil
import tempfile


class _Timers:
    """Fake start_timer: records each callback instead of running it later."""

    def __init__(self):
        self.started = []

    def __call__(self, delay, fn):
        handle = _Handle(fn)
        self.started.append(handle)
        return handle


class _Handle:
    def __init__(self, fn):
        self.fn = fn
        self.cancelled = False

    def cancel(self):
        self.cancelled = True


def _live(e, search):
    timers = _Timers()
    refreshed = []
    live = e.LiveSearch(search, start_timer=timers)
    live.set_refresh(lambda: refreshed.append(True))
    return live, timers, refreshed


def _check_short_query(e):
    queries = []
    live, timers, _ = _live(e, lambda q: queries.append(q))
    rows = live('ab')
    assert len(rows) == 1 and rows[0].value is None, rows
    assert '3 characters' in rows[0].title, rows[0].title
    assert queries == [] and timers.started == [], (queries, timers.started)


def _check_search_and_cache(e):
    path = 'C:/proj/abc.txt'
    queries = []

    def search(q):
        queries.append(q)
        return 1, [{'filename': 'abc.txt', 'path': path, 'size': 0,
                    'date_modified': ''}]

    live, timers, refreshed = _live(e, search)
    rows = live('abc')
    assert len(timers.started) == 1, timers.started
    assert len(rows) == 1 and rows[0].value is None, rows
    assert 'Searching' in rows[0].title, rows[0].title

    timers.started[0].fn()
    assert queries == ['abc'] and refreshed == [True], (queries, refreshed)

    rows = live('abc')
    assert [(r.value, r.title, r.description) for r in rows] == \
        [(path, 'abc.txt', os.path.dirname(path))], rows
    assert len(timers.started) == 1, 'cached query started a new timer'


def _check_debounce(e):
    live, timers, _ = _live(e, lambda q: (0, []))
    live('abcd')
    live('abcde')
    assert len(timers.started) == 2 and timers.started[0].cancelled
    assert not timers.started[1].cancelled


def _message_after_search(e, search, query='abc'):
    live, timers, _ = _live(e, search)
    live(query)
    timers.started[-1].fn()
    rows = live(query)
    assert len(rows) == 1 and rows[0].value is None, rows
    return rows[0]


def _check_failure_rows(e):
    def hung(q):
        raise e.SearchUnavailable(e.HUNG_MSG, e.HUNG_REMEDY)
    row = _message_after_search(e, hung)
    assert row.title == e.HUNG_MSG, row.title
    assert row.description == e.SearchUnavailable('', e.HUNG_REMEDY).cell_remedy
    assert '\n' not in row.description, row.description

    row = _message_after_search(e, lambda q: (0, []))
    assert 'No files matching' in row.title, row.title


def _check_stop(e):
    live, timers, _ = _live(e, lambda q: (0, []))
    live('abc')
    live.stop()
    assert timers.started[0].cancelled


class _Pane:
    """Records navigation; runs nothing, so the callback can be checked."""

    def __init__(self):
        self.paths = []
        self.cursor = []

    def set_path(self, url, callback=None):
        self.paths.append((url, callback))

    def place_cursor_at(self, url):
        self.cursor.append(url)


def _accept(e, result):
    """Runs EverythingLive with the picker answering `result`; returns the pane."""
    pane = _Pane()
    cmd = object.__new__(e.EverythingLive)
    cmd.pane = pane
    e.show_quicksearch = lambda *a, **kw: result
    cmd()
    return pane


def _check_command(e):
    folder = tempfile.mkdtemp().replace('\\', '/')
    file_path = folder + '/hit.txt'
    open(file_path, 'w').close()
    original_quicksearch = e.show_quicksearch
    original_search = e.search_everything
    try:
        pane = _accept(e, ('hit', file_path, False))
        assert len(pane.paths) == 1 and pane.paths[0][0] == folder, pane.paths
        pane.paths[0][1]()
        assert pane.cursor == [file_path], pane.cursor
        assert e.commands._last_search_term == 'hit', e.commands._last_search_term

        pane = _accept(e, ('fold', folder, False))
        assert pane.paths == [(folder, None)], pane.paths

        e.search_everything = lambda q: (1, [{'filename': 'a', 'path': 'p',
                                              'size': 0, 'date_modified': ''}])
        pane = _accept(e, ('abc', None, True))
        assert pane.paths == [('everything:///abc', None)], pane.paths
        assert e.commands._last_search_term == 'abc'

        pane = _accept(e, ('msg', None, False))
        assert pane.paths == [], 'a message row navigated'

        pane = _accept(e, None)
        assert pane.paths == [], 'a cancelled picker navigated'
        assert e.commands._last_search_term == 'msg'
    finally:
        e.show_quicksearch = original_quicksearch
        e.search_everything = original_search
        e.EverythingFS._results_cache.clear()
        e.EverythingFS._last_error = None
        shutil.rmtree(folder, ignore_errors=True)


def check(e):
    _check_short_query(e)
    _check_search_and_cache(e)
    _check_debounce(e)
    _check_failure_rows(e)
    _check_stop(e)
    _check_command(e)

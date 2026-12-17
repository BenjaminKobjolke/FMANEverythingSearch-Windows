"""
Checks the live search item source behind the Alt+E picker: short-query hint,
debounced search on a timer, per-query cache, and message rows for failures and
zero hits; and the EverythingLive command that accepts a picked row. Called from
check_everything.main() after the fman stubs are in place.
"""
import os
import shutil
import tempfile
import types
import urllib.parse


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


def _live(e, search, restart=lambda: None):
    timers = _Timers()
    refreshed = []
    live = e.LiveSearch(search, restart, start_timer=timers)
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


def _check_restart(e):
    hung = e.SearchUnavailable(e.HUNG_MSG, e.HUNG_REMEDY, can_restart=True)
    declined = e.SearchUnavailable('declined', 'why', can_restart=True)
    state = {'hung': True, 'restart_error': declined}

    def search(q):
        if state['hung']:
            raise hung
        return 1, [{'filename': 'a', 'path': 'C:/a', 'size': 0,
                    'date_modified': ''}]

    def restart():
        if state['restart_error']:
            raise state['restart_error']
        state['hung'] = False

    live, timers, refreshed = _live(e, search, restart)
    live('abc')
    timers.started[-1].fn()
    row, = live('abc')
    assert (row.value, row.title) == (e.live.RESTART, e.HUNG_MSG), row.title
    assert 'Enter' in row.description, row.description

    # While restarting, every query says so, and a second request is ignored.
    live.restart('abc')
    live.restart('abc')
    assert len(timers.started) == 2, 'a second restart was queued'
    for query in ('abc', 'other', 'a'):
        row, = live(query)
        assert row.value == e.live.BUSY and 'Restarting' in row.title, row.title
    live.stop()
    assert not timers.started[-1].cancelled, 'closing the picker stopped a restart'

    # A failed restart says why and can be tried again.
    refreshed.clear()
    timers.started[-1].fn()
    assert refreshed == [True], refreshed
    row, = live('abc')
    assert (row.value, row.title) == (e.live.RESTART, 'declined'), row.title
    assert 'why' in row.description, row.description

    # A successful one forgets the old failures and searches again.
    state['restart_error'] = None
    live.restart('abc')
    timers.started[-1].fn()
    row, = live('abc')
    assert 'Searching' in row.title, row.title
    timers.started[-1].fn()
    assert [r.value for r in live('abc')] == ['C:/a']


def _check_loading(e):
    """While the index loads, the status stays current and hits come by themselves."""
    state = {'status': 'Updating 1'}

    def search(q):
        if state['status']:
            raise e.SearchUnavailable('loading', state['status'], is_loading=True)
        return 1, [{'filename': 'a', 'path': 'C:/a', 'size': 0,
                    'date_modified': ''}]

    live, timers, _ = _live(e, search)
    live('abc')
    for status in ('Updating 1', 'Updating 2'):
        state['status'] = status
        timers.started[-1].fn()
        row, = live('abc')
        assert row.value == e.live.BUSY and status in row.description, row.description
    # A newly typed query keeps showing the status instead of "Searching".
    assert live('abcd')[0].value == e.live.BUSY
    state['status'] = None
    timers.started[-1].fn()
    assert [r.value for r in live('abcd')] == ['C:/a']

    # A lookup that ends after the picker closed must not keep polling.
    state['status'] = 'Updating 3'
    live('abcde')
    live.stop()
    count = len(timers.started)
    timers.started[-1].fn()
    assert len(timers.started) == count, 'polls on after the picker closed'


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
        self.focused = False
        self.window = types.SimpleNamespace(get_panes=lambda: [self])

    def focus(self):
        self.focused = True

    def get_path(self):
        return 'file://C:/proj'

    def set_path(self, url, callback=None):
        self.paths.append((url, callback))

    def place_cursor_at(self, url):
        self.cursor.append(url)


def _accept(e, result, pane=None):
    """Runs EverythingLive with the picker answering `result`; returns the pane."""
    pane = pane or _Pane()
    cmd = object.__new__(e.EverythingLive)
    cmd.pane = pane
    e.show_search_window = lambda *a, **kw: result
    cmd()
    return pane


def _check_older_fman(e):
    """Without fman's tool window the live search opens as a popup."""
    import fman
    assert not hasattr(fman, 'show_quicksearch_window')
    assert e.show_search_window is fman.show_quicksearch


def _check_folder_command(e):
    """Alt+Shift+E is the live search, limited to the pane's folder."""
    folder = os.path.normpath('C:/proj')
    queries, titles = [], []
    original = e.show_search_window, e.search_everything

    def show_search_window(live, title, **kw):
        titles.append(title)
        live._search('abc')
        return 'abc', None, True
    try:
        e.show_search_window = show_search_window
        e.search_everything = lambda q: (queries.append(q), (1, [
            {'filename': 'a', 'path': 'p', 'size': 0, 'date_modified': ''}]))[1]
        cmd = object.__new__(e.EverythingInThisFolder)
        cmd.pane = _Pane()
        cmd()
    finally:
        e.show_search_window, e.search_everything = original
        e.EverythingFS._results_cache.clear()
    scoped = e.scoped_query(folder, 'abc')
    assert titles == [f'Everything in {folder}'], titles
    assert queries == [scoped, scoped], queries
    assert cmd.pane.paths == [
        ('everything:///' + urllib.parse.quote(scoped), None)], cmd.pane.paths


def _check_restart_command(e):
    """Enter on the restart row restarts and reopens the picker, same query."""
    pane = _Pane()
    cmd = object.__new__(e.EverythingLive)
    cmd.pane = pane
    # Shift+Enter on a status row must not search the pane (and alert) either.
    answers = [('clear tmp', e.live.RESTART, False),
               ('clear tmp', e.live.BUSY, True), None]
    opened, restarted = [], []
    originals = e.show_search_window, e.LiveSearch.restart

    def show_search_window(live, query, **kw):
        opened.append((live, query))
        return answers.pop(0)
    try:
        e.show_search_window = show_search_window
        e.LiveSearch.restart = lambda self, query: restarted.append(query)
        cmd()
    finally:
        e.show_search_window, e.LiveSearch.restart = originals
    assert restarted == ['clear tmp'], restarted
    assert len(opened) == 3 and opened[2] == (opened[0][0], 'clear tmp'), opened
    assert pane.paths == [], 'the restart row navigated'


def _check_command(e):
    folder = tempfile.mkdtemp().replace('\\', '/')
    file_path = folder + '/hit.txt'
    open(file_path, 'w').close()
    original_window = e.show_search_window
    original_search = e.search_everything
    try:
        pane = _accept(e, ('hit', file_path, False))
        assert len(pane.paths) == 1 and pane.paths[0][0] == folder, pane.paths
        pane.paths[0][1]()
        assert pane.cursor == [file_path], pane.cursor
        assert pane.focused, 'the focus stayed where the user had moved it'
        assert e.commands._last_search_term == 'hit', e.commands._last_search_term

        pane = _accept(e, ('fold', folder, False))
        assert pane.paths == [(folder, None)], pane.paths

        e.search_everything = lambda q: (1, [{'filename': 'a', 'path': 'p',
                                              'size': 0, 'date_modified': ''}])
        pane = _accept(e, ('abc', None, True))
        assert pane.paths == [('everything:///abc', None)], pane.paths
        assert e.commands._last_search_term == 'abc'

        # The pane the search was started from may be gone by now.
        closed, first = _Pane(), _Pane()
        closed.window = first.window
        _accept(e, ('fold', folder, False), closed)
        assert closed.paths == [] and first.paths == [(folder, None)], first.paths

        pane = _accept(e, ('msg', None, False))
        assert pane.paths == [], 'a message row navigated'

        pane = _accept(e, None)
        assert pane.paths == [], 'a cancelled picker navigated'
        assert e.commands._last_search_term == 'msg'
    finally:
        e.show_search_window = original_window
        e.search_everything = original_search
        e.EverythingFS._results_cache.clear()
        e.EverythingFS._last_error = None
        shutil.rmtree(folder, ignore_errors=True)


def check(e):
    _check_short_query(e)
    _check_search_and_cache(e)
    _check_debounce(e)
    _check_failure_rows(e)
    _check_restart(e)
    _check_loading(e)
    _check_stop(e)
    _check_older_fman(e)
    _check_restart_command(e)
    _check_folder_command(e)
    _check_command(e)

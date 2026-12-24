"""
Checks the Everything restart behind the picker's "Press Enter to restart" row:
what is ended, what is started and which reason the user gets. The small Windows
helpers in everything/windows.py are replaced by fakes, so no real process or
service is touched. Called from check_everything.main().
"""
import socket
import threading
import time

APP_EXE = 'C:\\Everything\\Everything.exe'
HELPERS = (
    'window_pid', 'process_exe', 'installed_exe', 'terminate',
    'release_blocked_calls', 'service_stopped', 'start_service', 'launch',
)


class _Windows:
    """Fake Windows state; records what the restart did to it."""

    def __init__(self, pid=7, exe=APP_EXE, installed=APP_EXE, stopped=False,
                 allow_service=True, access_denied=False):
        self.pid, self.exe, self.installed = pid, exe, installed
        self.stopped, self.allow_service = stopped, allow_service
        self.access_denied = access_denied
        self.done = []

    def window_pid(self):
        return self.pid

    def process_exe(self, pid):
        return self.exe

    def installed_exe(self):
        return self.installed

    def terminate(self, pid):
        if self.access_denied:
            raise PermissionError()
        self.done.append(('end', pid))
        self.pid = None

    def release_blocked_calls(self):
        self.done.append('release')

    def service_stopped(self):
        return self.stopped

    def start_service(self):
        self.done.append('service')
        return self.allow_service

    def launch(self, exe):
        self.done.append(('start', exe))


class _Dll:
    def Everything_GetMajorVersion(self):
        return 1

    def Everything_IsDBLoaded(self):
        return True


def _use(e, windows):
    for name in HELPERS:
        setattr(e.windows, name, getattr(windows, name))


def _restart(e, windows, hung):
    """Runs restart_and_wait() against `windows`; returns the error, if any."""
    _use(e, windows)
    answer = threading.Event()
    e.search._hung_call = None
    if hung:
        e.search._hung_call = threading.Thread(target=answer.wait, daemon=True)
        e.search._hung_call.start()
    e.search._hung_pid = 7
    try:
        e.restart_and_wait()
    except e.SearchUnavailable as error:
        return error
    finally:
        answer.set()
    return None


def _check_what_is_restarted(e):
    frozen = _Windows()
    assert _restart(e, frozen, hung=True) is None
    assert frozen.done == [('end', 7), 'release', ('start', APP_EXE)], frozen.done
    assert e.search._hung_call is None, 'the DLL stayed disabled after a restart'

    healthy = _Windows()
    assert _restart(e, healthy, hung=False) is None
    assert healthy.done == [], f'touched a healthy Everything: {healthy.done}'

    # The user already restarted Everything by hand: only the DLL needs freeing.
    replaced = _Windows(pid=8)
    assert _restart(e, replaced, hung=True) is None
    assert replaced.done == ['release'], replaced.done

    closed = _Windows(pid=None)
    assert _restart(e, closed, hung=False) is None
    assert closed.done == [('start', APP_EXE)], closed.done

    service_down = _Windows(stopped=True)
    assert _restart(e, service_down, hung=False) is None
    assert service_down.done == ['service'], service_down.done


def _check_failures(e):
    # A window of that class may belong to another program: never end it.
    foreign = _Windows(exe='C:\\other\\app.exe')
    _restart(e, foreign, hung=True)
    assert ('end', 7) not in foreign.done, foreign.done

    missing = _Windows(exe='', installed=None)
    error = _restart(e, missing, hung=True)
    assert error.headline == e.restart.NOT_FOUND[0], error.headline
    assert missing.done == [], f'ended an app it cannot start: {missing.done}'

    elevated = _Windows(access_denied=True)
    error = _restart(e, elevated, hung=True)
    assert error.headline == e.restart.ELEVATED[0], error.headline
    assert elevated.done == [] and e.search._hung_call is not None, elevated.done

    # Declining the administrator prompt must not leave the app ended. The DLL is
    # usable again, so a retry must not end the app that was just started.
    declined = _Windows(stopped=True, allow_service=False)
    error = _restart(e, declined, hung=True)
    assert error.headline == e.restart.SERVICE_NOT_STARTED[0], error.headline
    assert declined.done == \
        [('end', 7), 'release', 'service', ('start', APP_EXE)], declined.done
    assert e.search._hung_call is None


def _check_wait(e):
    answers = iter([False, True])
    e.restart.wait_until_ready(lambda: next(answers), secs=5, pause=0)
    try:
        e.restart.wait_until_ready(lambda: False, secs=0.05, pause=0.01)
    except e.SearchUnavailable as error:
        assert error.can_restart and error.headline == e.restart.NOT_READY[0]
    else:
        raise AssertionError('an Everything that never gets ready was accepted')


def _check_index_problem(e):
    """No index: say what Everything is doing, offer a restart only if it helps."""
    originals = e.windows.service_stopped, e.windows.app_status
    try:
        e.windows.app_status = lambda: ('Updating database...', 162)
        e.windows.service_stopped = lambda: False
        error = e.restart.index_problem()
        assert error.is_loading and not error.can_restart, error.headline
        assert error.cell_remedy == 'Updating database... Started 2:42 minutes ago.', \
            error.cell_remedy

        e.windows.service_stopped = lambda: True
        error = e.restart.index_problem()
        assert error.can_restart and not error.is_loading, error.headline
        assert 'service' in error.cell_remedy, error.cell_remedy
    finally:
        e.windows.service_stopped, e.windows.app_status = originals


def _search(e):
    """Runs search_everything(); returns the hits, or the headline of the failure."""
    try:
        return e.search.search_everything('abc')
    except e.SearchUnavailable as error:
        return error.headline


def _check_late_answer(e):
    """A search that is only slow must not keep the DLL disabled, or cost the app."""
    windows = _Windows()
    _use(e, windows)
    answer = threading.Event()
    calls = []

    def probe(query):
        calls.append(query)
        answer.wait()
        return 'hits'
    e.search._hung_call = None
    e.search._dll_probe_and_search = probe
    e.search.SEARCH_SECONDS = 0.05
    assert _search(e) == e.HUNG_MSG
    assert _search(e) == e.HUNG_MSG and len(calls) == 1, 'searched a blocked DLL'

    answer.set()
    e.search._hung_call.join(5)
    e.restart_and_wait()
    assert windows.done == [], f'restarted an app that answered: {windows.done}'
    e.search.SEARCH_SECONDS = 5
    assert _search(e) == 'hits', 'the DLL stayed disabled after a late answer'


def _check_auto_start(e):
    """A closed app is started by the search itself, but not again and again."""
    def probe(query):
        if e.windows.window_pid() is None and ('start', APP_EXE) not in closed.done:
            raise AssertionError('searched before Everything was started')
        return 'hits'
    e.search._hung_call = None
    e.search._dll_probe_and_search = probe
    e.search._auto_started_at = None

    # Not the service: that would show an administrator prompt while typing.
    closed = _Windows(pid=None, stopped=True)
    _use(e, closed)
    assert _search(e) == 'hits'
    assert closed.done == [('start', APP_EXE)], closed.done

    # The fake app is still closed, as if it crashed while loading its index.
    _search(e)
    assert closed.done == [('start', APP_EXE)], f'crash loop: {closed.done}'
    e.search._auto_started_at -= e.search.AUTO_START_PAUSE_SECONDS
    _search(e)
    assert len(closed.done) == 2, 'not started again after the pause'

    # Whatever owns the window, for example an Everything we may not look into.
    e.search._auto_started_at = None
    unknown = _Windows(exe='')
    _use(e, unknown)
    _search(e)
    assert unknown.done == [], unknown.done

    missing = _Windows(pid=None, installed=None)
    _use(e, missing)
    assert _search(e) == e.restart.NOT_FOUND[0]


def _check_api_probe(e):
    """A closed API port must not delay the message by seconds."""
    with socket.socket() as unused:
        unused.bind(('127.0.0.1', 0))
        endpoint = f'http://localhost:{unused.getsockname()[1]}/search'
        start = time.monotonic()
        assert not e.api.api_listening(endpoint)
        assert time.monotonic() - start < 1.5
        unused.listen()
        assert e.api.api_listening(endpoint)


def check(e):
    originals = {name: getattr(e.windows, name) for name in HELPERS}
    search_names = (
        'everything_dll', 'DLL_LOAD_ERROR', 'SETTINGS', 'api_listening',
        '_dll_probe_and_search', 'SEARCH_SECONDS', '_hung_call', '_hung_pid',
        '_auto_started_at',
    )
    search_state = {name: getattr(e.search, name) for name in search_names}
    e.search.everything_dll, e.search.DLL_LOAD_ERROR = _Dll(), None
    e.search.SETTINGS = {'mode': 'dll', 'api_endpoint': ''}
    e.search.api_listening = lambda endpoint: False
    try:
        _check_what_is_restarted(e)
        _check_failures(e)
        _check_wait(e)
        _check_index_problem(e)
        _check_late_answer(e)
        _check_auto_start(e)
        _check_api_probe(e)
    finally:
        for name, helper in originals.items():
            setattr(e.windows, name, helper)
        for name, value in search_state.items():
            setattr(e.search, name, value)

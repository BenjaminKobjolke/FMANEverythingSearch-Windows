"""
Checks with the real Everything DLL that a blocked search can be recovered
without restarting the process: the app freezes, restart_and_wait() ends it,
frees the DLL and starts it again, and the next query reaches the new app.

Run:  python check_restart_integration.py     (Windows, needs pywin32)

Windows finds windows per desktop. Everything below runs on a private, invisible
one with a fake Everything app, so your real Everything is never searched, ended
or started. Not part of check_everything.py: it starts real processes.
"""
import ctypes
import os
import subprocess
import sys
import threading
import time
from ctypes import wintypes

DESKTOP = 'fman_everything_check'
TIMEOUT_SECONDS = 60
WM_COPYDATA, WM_USER = 0x004A, 0x0400


class _WndClass(ctypes.Structure):
    _fields_ = [
        ('style', wintypes.UINT), ('proc', ctypes.c_void_p),
        ('class_extra', ctypes.c_int), ('window_extra', ctypes.c_int),
        ('instance', wintypes.HINSTANCE), ('icon', wintypes.HANDLE),
        ('cursor', wintypes.HANDLE), ('background', wintypes.HANDLE),
        ('menu', wintypes.LPCWSTR), ('name', wintypes.LPCWSTR),
    ]


def _fake_app(mode):
    """
    Answers version and index queries like Everything, but no search: 'freeze'
    hangs while taking one, 'silent' takes it and never sends the results.
    """
    user32 = ctypes.WinDLL('user32', use_last_error=True)
    proc_type = ctypes.WINFUNCTYPE(
        ctypes.c_ssize_t, wintypes.HWND, wintypes.UINT, ctypes.c_size_t,
        ctypes.c_ssize_t
    )
    user32.DefWindowProcW.argtypes = proc_type._argtypes_
    user32.DefWindowProcW.restype = ctypes.c_ssize_t
    user32.CreateWindowExW.restype = wintypes.HWND

    def on_message(hwnd, message, wparam, lparam):
        if message == WM_USER:
            return 1
        if message == WM_COPYDATA:
            print('search', flush=True)
            if mode == 'freeze':
                time.sleep(TIMEOUT_SECONDS)
            return 1
        return user32.DefWindowProcW(hwnd, message, wparam, lparam)

    proc = proc_type(on_message)
    name = 'EVERYTHING_TASKBAR_NOTIFICATION'
    window_class = _WndClass(proc=ctypes.cast(proc, ctypes.c_void_p), name=name)
    assert user32.RegisterClassW(ctypes.byref(window_class))
    assert user32.CreateWindowExW(
        0, name, name, 0, 0, 0, 0, 0, None, None, None, None
    )
    print('ready', flush=True)
    message = wintypes.MSG()
    while user32.GetMessageW(ctypes.byref(message), None, 0, 0) > 0:
        user32.DispatchMessageW(ctypes.byref(message))


def _check_recovery(e, mode):
    apps = []

    def launch(_=None):
        app = subprocess.Popen(
            [sys.executable, __file__, 'app', mode], stdout=subprocess.PIPE,
            stdin=subprocess.DEVNULL, text=True
        )
        apps.append(app)
        assert app.stdout.readline().strip() == 'ready'

    def run_search():
        try:
            e.search._dll_probe_and_search('abc')
        except Exception as error:
            # A freed search has no answer to return; only that it ends matters.
            print(f'  freed: {error}', flush=True)

    def search():
        thread = threading.Thread(target=run_search, daemon=True)
        thread.start()
        assert apps[-1].stdout.readline().strip() == 'search'
        thread.join(0.5)
        assert thread.is_alive(), f'{mode}: the search was not blocked'
        return thread

    e.windows.launch = launch
    try:
        launch()
        blocked = search()
        # Not apps[-1].pid: a venv's python.exe only launches the real one.
        start = time.monotonic()
        frozen = not e.windows.app_answers()
        assert frozen == (mode == 'freeze'), f'{mode}: frozen={frozen}'
        assert time.monotonic() - start < 3, 'detecting the freeze took too long'
        e.search._dll_hung, e.search._hung_pid = True, e.restart.app_pid()
        e.search._hung_silent = not frozen
        e.restart_and_wait()
        assert len(apps) == 2 and apps[0].poll() is not None, 'app not restarted'
        blocked.join(2)
        assert not blocked.is_alive(), f'{mode}: the DLL call stayed blocked'

        # Reaches the new app only if the DLL dropped the lock of the first call.
        blocked = search()
        e.restart.end_frozen_app(e.restart.app_pid(), silent=True)
        blocked.join(2)
        assert not blocked.is_alive(), f'{mode}: second call stayed blocked'
    finally:
        pid = e.restart.app_pid()
        if pid is not None:
            e.windows.terminate(pid)
    print(f'{mode}: ok', flush=True)


def _run_checks():
    import check_everything
    check_everything._stub_fman()
    import everything as e
    assert e.windows.window_pid() is None, 'a real Everything window is visible'

    # The fake app is python.exe, which app_pid() rightly refuses to end.
    process_exe = e.windows.process_exe
    e.windows.process_exe = lambda pid: process_exe(pid) and 'Everything.exe'
    # The real service is none of this check's business.
    e.windows.service_stopped = lambda: False
    for mode in ('freeze', 'silent'):
        _check_recovery(e, mode)
    print('OK - blocked searches recover', flush=True)


def _run_on_private_desktop():
    import win32con
    import win32event
    import win32process
    import win32service

    # Must stay referenced: the desktop is gone once its last handle is closed.
    desktop = win32service.CreateDesktop(DESKTOP, 0, win32con.GENERIC_ALL, None)
    startup = win32process.STARTUPINFO()
    startup.lpDesktop = 'WinSta0\\' + DESKTOP
    process = win32process.CreateProcess(
        None, subprocess.list2cmdline([sys.executable, __file__, 'checks']),
        None, None, True, 0, None, None, startup
    )[0]
    done = win32event.WaitForSingleObject(process, TIMEOUT_SECONDS * 1000)
    if done != win32event.WAIT_OBJECT_0:
        win32process.TerminateProcess(process, 1)
        print('FAILED - the check itself hung')
        return 1
    desktop.CloseDesktop()
    return win32process.GetExitCodeProcess(process)


def main():
    if sys.argv[1:2] == ['app']:
        _fake_app(sys.argv[2])
    elif sys.argv[1:2] == ['checks']:
        try:
            _run_checks()
        except BaseException:
            import traceback
            traceback.print_exc()
            sys.stderr.flush()
            # A normal exit could wait for a DLL call that is still blocked.
            os._exit(1)
    else:
        return _run_on_private_desktop()
    return 0


if __name__ == '__main__':
    sys.exit(main())

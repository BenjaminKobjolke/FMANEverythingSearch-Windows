"""The Windows calls behind everything/restart.py: windows, processes, service."""
import ctypes
import os
import subprocess
import sys
import time
from ctypes import wintypes
from typing import Optional, Tuple

from .settings import logger

APP_WINDOW_CLASS = 'EVERYTHING_TASKBAR_NOTIFICATION'
MAIN_WINDOW_CLASS = 'EVERYTHING'
STATUS_BAR_CLASS = 'msctls_statusbar32'
DLL_WINDOW_CLASS = 'EVERYTHING_DLL'
SERVICE_NAME = 'Everything'
INSTALL_KEY = r'SOFTWARE\voidtools\Everything'

WM_NULL = 0x0000
WM_GETTEXT = 0x000D
WM_QUIT = 0x0012
SMTO_ABORTIFHUNG = 0x0002
# A healthy Everything answers in under a millisecond, even while it loads.
ANSWER_MILLISECONDS = 2000
STATUS_MILLISECONDS = 500
PROCESS_TERMINATE = 0x0001
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
SYNCHRONIZE = 0x00100000
ERROR_ACCESS_DENIED = 5
WAIT_OBJECT_0 = 0
END_SECONDS = 5
SERVICE_START_SECONDS = 10
SERVICE_POLL_SECONDS = 0.5
SW_HIDE = 0
# Seconds from the FILETIME epoch (1601) to the Unix epoch (1970).
FILETIME_EPOCH_SECONDS = 11644473600
# ShellExecute reports success with any value above this one.
SHELL_EXECUTE_FAILED = 32

if sys.platform == 'win32':
    # Own instances: ctypes.windll is shared with fman and other plugins, so
    # setting argtypes there would change their calls too.
    _user32 = ctypes.WinDLL('user32', use_last_error=True)
    _user32.FindWindowExW.argtypes = [
        wintypes.HWND, wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR
    ]
    _user32.FindWindowExW.restype = wintypes.HWND
    _user32.GetWindowThreadProcessId.argtypes = [
        wintypes.HWND, ctypes.POINTER(wintypes.DWORD)
    ]
    _user32.GetWindowThreadProcessId.restype = wintypes.DWORD
    _user32.PostThreadMessageW.argtypes = [
        wintypes.DWORD, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM
    ]
    _user32.SendMessageTimeoutW.argtypes = [
        wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM,
        wintypes.UINT, wintypes.UINT, ctypes.POINTER(ctypes.c_size_t)
    ]
    _user32.SendMessageTimeoutW.restype = ctypes.c_ssize_t
    _kernel32 = ctypes.WinDLL('kernel32', use_last_error=True)
    _kernel32.OpenProcess.argtypes = [
        wintypes.DWORD, wintypes.BOOL, wintypes.DWORD
    ]
    _kernel32.OpenProcess.restype = wintypes.HANDLE
    _kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    _kernel32.TerminateProcess.argtypes = [wintypes.HANDLE, wintypes.UINT]
    _kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    _kernel32.WaitForSingleObject.restype = wintypes.DWORD
    _kernel32.QueryFullProcessImageNameW.argtypes = [
        wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR,
        ctypes.POINTER(wintypes.DWORD)
    ]
    _kernel32.GetProcessTimes.argtypes = [
        wintypes.HANDLE, *[ctypes.POINTER(wintypes.FILETIME)] * 4
    ]
    _shell32 = ctypes.WinDLL('shell32', use_last_error=True)
    _shell32.ShellExecuteW.argtypes = [
        wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.LPCWSTR,
        wintypes.LPCWSTR, ctypes.c_int
    ]
    _shell32.ShellExecuteW.restype = ctypes.c_ssize_t


def window_pid() -> Optional[int]:
    hwnd = _user32.FindWindowExW(None, None, APP_WINDOW_CLASS, None)
    if not hwnd:
        return None
    pid = wintypes.DWORD()
    _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return pid.value or None


def app_answers() -> bool:
    """Whether the app's window reacts; a frozen app does not."""
    hwnd = _user32.FindWindowExW(None, None, APP_WINDOW_CLASS, None)
    return bool(hwnd) and _send(hwnd, WM_NULL, 0, 0, ANSWER_MILLISECONDS)


def app_status() -> Tuple[str, int]:
    """
    What the app's own status bar says, '' if it has none, and for how many
    seconds the app has been running. Everything does not report a percentage.
    """
    return _status_bar_text(), _running_seconds()


def _status_bar_text() -> str:
    # The search window exists only after it was opened once.
    main = _user32.FindWindowExW(None, None, MAIN_WINDOW_CLASS, None)
    bar = main and _user32.FindWindowExW(main, None, STATUS_BAR_CLASS, None)
    if not bar:
        return ''
    text = ctypes.create_unicode_buffer(256)
    _send(bar, WM_GETTEXT, len(text), ctypes.addressof(text), STATUS_MILLISECONDS)
    return text.value.strip()


def _running_seconds() -> int:
    process = _kernel32.OpenProcess(
        PROCESS_QUERY_LIMITED_INFORMATION, False, window_pid() or 0
    )
    if not process:
        return 0
    try:
        started, *others = (wintypes.FILETIME() for _ in range(4))
        if not _kernel32.GetProcessTimes(
            process, ctypes.byref(started), *map(ctypes.byref, others)
        ):
            return 0
    finally:
        _kernel32.CloseHandle(process)
    ticks = (started.dwHighDateTime << 32) + started.dwLowDateTime
    return max(0, int(time.time() + FILETIME_EPOCH_SECONDS - ticks / 10**7))


def _send(hwnd: int, message: int, wparam: int, lparam: int, millis: int) -> bool:
    result = ctypes.c_size_t()
    return bool(_user32.SendMessageTimeoutW(
        hwnd, message, wparam, lparam, SMTO_ABORTIFHUNG, millis,
        ctypes.byref(result)
    ))


def process_exe(pid: int) -> str:
    process = _kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not process:
        return ''
    try:
        size = wintypes.DWORD(32768)
        path = ctypes.create_unicode_buffer(size.value)
        ok = _kernel32.QueryFullProcessImageNameW(
            process, 0, path, ctypes.byref(size)
        )
        return path.value if ok else ''
    finally:
        _kernel32.CloseHandle(process)


def installed_exe() -> Optional[str]:
    import winreg
    for view in (winreg.KEY_WOW64_64KEY, winreg.KEY_WOW64_32KEY):
        try:
            with winreg.OpenKey(
                winreg.HKEY_LOCAL_MACHINE, INSTALL_KEY, 0, winreg.KEY_READ | view
            ) as key:
                folder = winreg.QueryValueEx(key, 'InstallLocation')[0]
        except OSError:
            continue
        exe = os.path.join(folder, 'Everything.exe')
        if os.path.isfile(exe):
            return exe
    return None


def terminate(pid: int) -> None:
    process = _kernel32.OpenProcess(PROCESS_TERMINATE | SYNCHRONIZE, False, pid)
    if not process:
        if ctypes.get_last_error() == ERROR_ACCESS_DENIED:
            raise PermissionError(f"no access to process {pid}")
        return  # It ended by itself in the meantime.
    try:
        if not _kernel32.TerminateProcess(process, 1):
            raise ctypes.WinError(ctypes.get_last_error())
        if _kernel32.WaitForSingleObject(process, END_SECONDS * 1000) \
                != WAIT_OBJECT_0:
            raise TimeoutError(f"process {pid} did not end")
    finally:
        _kernel32.CloseHandle(process)


def release_blocked_calls() -> None:
    """
    Make Everything_QueryW() return although its answer will never come.

    The DLL waits for the answer in a message loop on a thread of its own and
    holds its lock meanwhile, so every later search would block as well.
    WM_QUIT is how that loop ends normally.
    """
    hwnd = None
    while True:
        hwnd = _user32.FindWindowExW(None, hwnd, DLL_WINDOW_CLASS, None)
        if not hwnd:
            return
        pid = wintypes.DWORD()
        thread = _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if pid.value == os.getpid():
            _user32.PostThreadMessageW(thread, WM_QUIT, 0, 0)


def _sc_exe() -> str:
    # Full path: a bare name could pick up an sc.exe from the current folder,
    # and this one is started with administrator rights.
    return os.path.join(os.environ['SystemRoot'], 'System32', 'sc.exe')


def service_stopped() -> bool:
    """False as well when the service is not installed; it is optional."""
    try:
        result = subprocess.run(
            [_sc_exe(), 'query', SERVICE_NAME], stdin=subprocess.DEVNULL,
            capture_output=True, timeout=10,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
    except (OSError, subprocess.TimeoutExpired) as e:
        logger.error(f"Could not query the Everything service: {e}")
        return False
    return b'STOPPED' in result.stdout


def start_service() -> bool:
    """Start the service through the UAC prompt; False when that did not work."""
    result = _shell32.ShellExecuteW(
        None, 'runas', _sc_exe(), f'start {SERVICE_NAME}', None, SW_HIDE
    )
    if result <= SHELL_EXECUTE_FAILED:
        logger.error(f"Everything service not started, ShellExecute: {result}")
        return False
    deadline = time.monotonic() + SERVICE_START_SECONDS
    while service_stopped():
        if time.monotonic() > deadline:
            return False
        time.sleep(SERVICE_POLL_SECONDS)
    return True


def launch(exe: str) -> None:
    # -startup: run in the background, without opening the search window.
    subprocess.Popen([exe, '-startup'], cwd=os.path.dirname(exe))

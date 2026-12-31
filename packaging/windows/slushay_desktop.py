"""Windows desktop launcher & system tray host for Слушай (Slushay).

Runs the bundled FastAPI/Uvicorn backend on localhost with zero console window,
stores all user data under %LOCALAPPDATA%\\Slushay (preserving data across upgrades),
opens the browser automatically, and provides a 64-bit-safe native Win32 system tray icon.
"""

from __future__ import annotations

import argparse
import ctypes
from ctypes import wintypes
import hashlib
import json
import logging
from logging.handlers import RotatingFileHandler
import os
from pathlib import Path
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import webbrowser

DEFAULT_PORT = 8765
PORT_SCAN_LIMIT = 20
STARTUP_TIMEOUT_SEC = 60.0
RELAUNCH_PORT_TTL_SEC = 600.0
APP_TITLE = "Слушай (Slushay)"
STARTUP_MUTEX_NAME = "Local\\SlushayDesktopStartupLock"

# Win32 constants for Shell_NotifyIconW & popup menu
WM_NULL = 0x0000
WM_DESTROY = 0x0002
WM_CLOSE = 0x0010
WM_COMMAND = 0x0111
WM_USER = 0x0400
WM_TRAYICON = WM_USER + 20
WM_LBUTTONDBLCLK = 0x0203
WM_RBUTTONUP = 0x0205

NIM_ADD = 0x00000000
NIM_DELETE = 0x00000002
NIF_MESSAGE = 0x00000001
NIF_ICON = 0x00000002
NIF_TIP = 0x00000004

IMAGE_ICON = 1
LR_LOADFROMFILE = 0x00000010
LR_DEFAULTSIZE = 0x00000040
IDI_APPLICATION = 32512

MF_STRING = 0x00000000
MF_SEPARATOR = 0x00000800
TPM_RIGHTBUTTON = 0x0002

IDM_OPEN = 1001
IDM_DATA_DIR = 1002
IDM_LOG = 1003
IDM_QUIT = 1004


def ensure_stdio_streams() -> None:
    """Under pythonw.exe (windowless GUI subsystem), sys.stdout/sys.stderr are None.

    Redirect missing streams to UTF-8 devnull so uvicorn, yt-dlp, tqdm, and other
    third-party libraries never crash calling .isatty() or .write().
    """
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w", encoding="utf-8", errors="replace")
    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w", encoding="utf-8", errors="replace")


def get_install_dir() -> Path:
    return Path(__file__).resolve().parents[1]


def get_user_data_root() -> Path:
    override = os.environ.get("SLUSHAY_USER_DATA_DIR", "").strip()
    if override:
        return Path(override)
    local_app_data = os.environ.get("LOCALAPPDATA", "").strip()
    if local_app_data:
        return Path(local_app_data) / "Slushay"
    return Path.home() / ".slushay"


def setup_logging(log_dir: Path) -> Path:
    log_dir.mkdir(parents=True, exist_ok=True)
    log_path = log_dir / "slushay.log"
    handler = RotatingFileHandler(
        log_path, maxBytes=2 * 1024 * 1024, backupCount=3, encoding="utf-8"
    )
    formatter = logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s")
    handler.setFormatter(formatter)
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    root.handlers.clear()
    root.addHandler(handler)
    return log_path


def show_error_box(title: str, message: str) -> None:
    if sys.platform == "win32":
        user32 = ctypes.windll.user32
        user32.MessageBoxW.argtypes = [
            wintypes.HWND,
            wintypes.LPCWSTR,
            wintypes.LPCWSTR,
            wintypes.UINT,
        ]
        user32.MessageBoxW.restype = ctypes.c_int
        user32.MessageBoxW(None, message, title, 0x10)
    else:
        print(f"{title}: {message}", file=sys.stderr)


def acquire_startup_mutex(timeout_ms: int = 15000) -> int | None:
    """Serialize concurrent launches (e.g. rapid double-click on Desktop icon)."""
    if sys.platform != "win32":
        return None
    kernel32 = ctypes.windll.kernel32
    kernel32.CreateMutexW.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR]
    kernel32.CreateMutexW.restype = wintypes.HANDLE
    kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    kernel32.WaitForSingleObject.restype = wintypes.DWORD
    handle = kernel32.CreateMutexW(None, False, STARTUP_MUTEX_NAME)
    if handle:
        kernel32.WaitForSingleObject(handle, timeout_ms)
    return handle or None


def release_startup_mutex(handle: int | None) -> None:
    if not handle or sys.platform != "win32":
        return
    kernel32 = ctypes.windll.kernel32
    kernel32.ReleaseMutex.argtypes = [wintypes.HANDLE]
    kernel32.ReleaseMutex.restype = wintypes.BOOL
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.CloseHandle.restype = wintypes.BOOL
    try:
        kernel32.ReleaseMutex(handle)
    finally:
        kernel32.CloseHandle(handle)


def compute_instance_id(user_root: Path) -> str:
    """Stable non-sensitive ID matching backend/app/services/updater.get_instance_id()."""
    raw_db = os.environ.get("SLUSHAY_DB_PATH", "").strip()
    db_path = Path(raw_db) if raw_db else (user_root / "data" / "slushay.db")
    db_real = os.path.normcase(os.path.realpath(str(db_path)))
    return hashlib.sha256(db_real.encode("utf-8")).hexdigest()[:16]


def get_slushay_health(port: int, timeout: float = 1.2) -> dict | None:
    url = f"http://127.0.0.1:{port}/api/health"
    try:
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(url, timeout=timeout) as resp:
            if resp.status != 200:
                return None
            data = json.loads(resp.read().decode("utf-8", errors="ignore"))
            if isinstance(data, dict) and data.get("service") == "slushay":
                return data
            return None
    except Exception:
        return None


def is_slushay_healthy(port: int, timeout: float = 1.2) -> bool:
    return get_slushay_health(port, timeout=timeout) is not None


def is_same_slushay_instance(
    port: int,
    expected_instance_id: str,
    *,
    allow_legacy_unidentified: bool = False,
    timeout: float = 1.2,
) -> bool:
    health = get_slushay_health(port, timeout=timeout)
    if not health:
        return False
    remote_id = str(health.get("instance_id") or "").strip()
    if remote_id:
        return remote_id == expected_instance_id
    return allow_legacy_unidentified


def is_port_free(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        if sys.platform != "win32":
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            s.bind(("127.0.0.1", port))
            return True
        except OSError:
            return False


def pick_port(preferred: int) -> int:
    for offset in range(PORT_SCAN_LIMIT):
        candidate = preferred + offset
        if is_port_free(candidate):
            return candidate
    raise RuntimeError(
        f"No free localhost port found in range {preferred}-{preferred + PORT_SCAN_LIMIT - 1}."
    )


def ensure_port_allowed_in_cors(port: int) -> None:
    """Ensure dynamically chosen fallback ports (e.g. 8766) are allowed by CORS."""
    extra = [f"http://127.0.0.1:{port}", f"http://localhost:{port}"]
    existing = [
        item.strip()
        for item in os.environ.get("SLUSHAY_ALLOWED_ORIGINS", "").split(",")
        if item.strip()
    ]
    for origin in extra:
        if origin not in existing:
            existing.append(origin)
    os.environ["SLUSHAY_ALLOWED_ORIGINS"] = ",".join(existing)


def read_runtime_state(user_root: Path) -> dict | None:
    state_file = user_root / "runtime.json"
    if not state_file.exists():
        return None
    try:
        return json.loads(state_file.read_text(encoding="utf-8"))
    except Exception:
        return None


def write_runtime_state(user_root: Path, port: int, instance_id: str = "", tray_hwnd: int = 0) -> Path:
    state_file = user_root / "runtime.json"
    payload = {
        "pid": os.getpid(),
        "port": port,
        "url": f"http://127.0.0.1:{port}/",
        "instance_id": instance_id,
    }
    if tray_hwnd:
        payload["tray_hwnd"] = int(tray_hwnd)
    state_file.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return state_file


def _relaunch_port_file(user_root: Path) -> Path:
    return user_root / "relaunch_port.json"


def write_relaunch_port(user_root: Path, port: int) -> None:
    if not (1024 <= port <= 65535):
        return
    try:
        _relaunch_port_file(user_root).write_text(
            json.dumps({"port": port, "saved_at": time.time()}),
            encoding="utf-8",
        )
    except Exception:
        pass


def clear_relaunch_port(user_root: Path) -> None:
    try:
        _relaunch_port_file(user_root).unlink(missing_ok=True)
    except Exception:
        pass


def consume_relaunch_port(user_root: Path) -> int | None:
    path = _relaunch_port_file(user_root)
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        port = data.get("port")
        saved_at = float(data.get("saved_at") or 0.0)
    except Exception:
        port = None
        saved_at = 0.0
    finally:
        clear_relaunch_port(user_root)
    if (
        isinstance(port, int)
        and 1024 <= port <= 65535
        and (time.time() - saved_at) <= RELAUNCH_PORT_TTL_SEC
    ):
        return port
    return None


def _win32_kernel32():
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.QueryFullProcessImageNameW.argtypes = [
        wintypes.HANDLE,
        wintypes.DWORD,
        wintypes.LPWSTR,
        ctypes.POINTER(wintypes.DWORD),
    ]
    kernel.QueryFullProcessImageNameW.restype = wintypes.BOOL
    kernel.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
    kernel.GetExitCodeProcess.restype = wintypes.BOOL
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel.CloseHandle.restype = wintypes.BOOL
    return kernel


def _get_process_image_path(pid: int) -> Path | None:
    if sys.platform != "win32" or pid <= 0:
        return None
    kernel = _win32_kernel32()
    handle = kernel.OpenProcess(0x1000, False, pid)
    if not handle:
        return None
    try:
        buf = ctypes.create_unicode_buffer(32768)
        size = wintypes.DWORD(len(buf))
        if not kernel.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
            return None
        return Path(buf.value)
    finally:
        kernel.CloseHandle(handle)


def _is_process_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if sys.platform != "win32":
        try:
            os.kill(pid, 0)
            return True
        except OSError:
            return False
    kernel = _win32_kernel32()
    handle = kernel.OpenProcess(0x1000, False, pid)
    if not handle:
        return False
    try:
        code = wintypes.DWORD(0)
        if not kernel.GetExitCodeProcess(handle, ctypes.byref(code)):
            return False
        return code.value == 259  # STILL_ACTIVE
    finally:
        kernel.CloseHandle(handle)


def _is_same_install_python(exe_path: Path | None) -> bool:
    if exe_path is None:
        return False
    try:
        target_dir = os.path.normcase(os.path.realpath(str(exe_path.parent)))
        my_dir = os.path.normcase(os.path.realpath(str(Path(sys.executable).parent)))
        return target_dir == my_dir and exe_path.name.lower() in ("pythonw.exe", "python.exe")
    except Exception:
        return False


def remove_runtime_state(user_root: Path) -> None:
    state_file = user_root / "runtime.json"
    try:
        if state_file.exists():
            data = json.loads(state_file.read_text(encoding="utf-8"))
            if data.get("pid") == os.getpid():
                state_file.unlink(missing_ok=True)
    except Exception:
        pass


def stop_running_instance(user_root: Path, *, preserve_port: bool = False) -> int:
    state = read_runtime_state(user_root)
    if not state:
        if not preserve_port:
            clear_relaunch_port(user_root)
        return 0
    pid = state.get("pid")
    port = state.get("port")
    tray_hwnd = state.get("tray_hwnd")
    if preserve_port and isinstance(port, int) and 1024 <= port <= 65535:
        write_relaunch_port(user_root, port)
    elif not preserve_port:
        clear_relaunch_port(user_root)

    if isinstance(pid, int) and pid > 0 and pid != os.getpid():
        if sys.platform == "win32":
            # Only stop this installation's launcher. The updater is its child, so never use /T.
            if not _is_process_alive(pid):
                pass
            else:
                image_path = _get_process_image_path(pid)
                if image_path is not None and _is_same_install_python(image_path):
                    # Try graceful tray close first so FastAPI lifespan flushes SQLite WAL cleanly
                    if isinstance(tray_hwnd, int) and tray_hwnd > 0:
                        try:
                            user32 = ctypes.windll.user32
                            user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
                            user32.PostMessageW.restype = wintypes.BOOL
                            user32.PostMessageW(tray_hwnd, WM_CLOSE, 0, 0)
                            grace_deadline = time.monotonic() + 4.0
                            while time.monotonic() < grace_deadline and _is_process_alive(pid):
                                time.sleep(0.15)
                        except Exception:
                            pass
                    if _is_process_alive(pid):
                        result = subprocess.run(
                            ["taskkill", "/PID", str(pid), "/F"],
                            stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL,
                            check=False,
                        )
                        if result.returncode and _is_process_alive(pid):
                            return 1
                        deadline = time.monotonic() + 5.0
                        while time.monotonic() < deadline and _is_process_alive(pid):
                            time.sleep(0.15)
                        if _is_process_alive(pid):
                            return 1
    # Wait until the port actually stops responding and is released so upgrades never hit locked files or ports
    if isinstance(port, int) and port > 0:
        for _ in range(30):
            if is_port_free(port):
                break
            time.sleep(0.1)
        else:
            return 1
    try:
        (user_root / "runtime.json").unlink(missing_ok=True)
    except Exception:
        pass
    return 0


def open_path_in_explorer(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True)
    if sys.platform == "win32":
        os.startfile(str(path))  # type: ignore[attr-defined]


def run_tray_loop(
    url: str,
    icon_path: Path,
    data_dir: Path,
    log_path: Path,
    on_quit,
    logger: logging.Logger,
    on_hwnd=None,
) -> bool:
    """Run native 64-bit-safe Win32 system tray icon loop.

    Returns True if tray exited cleanly via Quit/WM_DESTROY, or False if tray setup
    could not initialize (caller should keep Uvicorn running gracefully).
    """
    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32
    shell32 = ctypes.windll.shell32

    LRESULT = ctypes.c_ssize_t
    WNDPROC = ctypes.WINFUNCTYPE(
        LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM
    )

    class WNDCLASSW(ctypes.Structure):
        _fields_ = [
            ("style", wintypes.UINT),
            ("lpfnWndProc", WNDPROC),
            ("cbClsExtra", ctypes.c_int),
            ("cbWndExtra", ctypes.c_int),
            ("hInstance", wintypes.HINSTANCE),
            ("hIcon", wintypes.HICON),
            ("hCursor", wintypes.HANDLE),
            ("hbrBackground", wintypes.HBRUSH),
            ("lpszMenuName", wintypes.LPCWSTR),
            ("lpszClassName", wintypes.LPCWSTR),
        ]

    class NOTIFYICONDATAW(ctypes.Structure):
        _fields_ = [
            ("cbSize", wintypes.DWORD),
            ("hWnd", wintypes.HWND),
            ("uID", wintypes.UINT),
            ("uFlags", wintypes.UINT),
            ("uCallbackMessage", wintypes.UINT),
            ("hIcon", wintypes.HICON),
            ("szTip", wintypes.WCHAR * 128),
        ]

    # Explicit 64-bit-safe argtypes & restype for EVERY Win32 API call!
    kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
    kernel32.GetModuleHandleW.restype = wintypes.HMODULE

    user32.DefWindowProcW.argtypes = [
        wintypes.HWND,
        wintypes.UINT,
        wintypes.WPARAM,
        wintypes.LPARAM,
    ]
    user32.DefWindowProcW.restype = LRESULT

    user32.RegisterClassW.argtypes = [ctypes.POINTER(WNDCLASSW)]
    user32.RegisterClassW.restype = wintypes.ATOM

    user32.CreateWindowExW.argtypes = [
        wintypes.DWORD,
        wintypes.LPCWSTR,
        wintypes.LPCWSTR,
        wintypes.DWORD,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        wintypes.HWND,
        wintypes.HMENU,
        wintypes.HINSTANCE,
        wintypes.LPVOID,
    ]
    user32.CreateWindowExW.restype = wintypes.HWND

    user32.LoadImageW.argtypes = [
        wintypes.HINSTANCE,
        wintypes.LPCWSTR,
        wintypes.UINT,
        ctypes.c_int,
        ctypes.c_int,
        wintypes.UINT,
    ]
    user32.LoadImageW.restype = wintypes.HANDLE

    user32.LoadIconW.argtypes = [wintypes.HINSTANCE, ctypes.c_void_p]
    user32.LoadIconW.restype = wintypes.HICON

    user32.CreatePopupMenu.argtypes = []
    user32.CreatePopupMenu.restype = wintypes.HMENU

    user32.AppendMenuW.argtypes = [
        wintypes.HMENU,
        wintypes.UINT,
        ctypes.c_size_t,
        wintypes.LPCWSTR,
    ]
    user32.AppendMenuW.restype = wintypes.BOOL

    user32.GetCursorPos.argtypes = [ctypes.POINTER(wintypes.POINT)]
    user32.GetCursorPos.restype = wintypes.BOOL

    user32.SetForegroundWindow.argtypes = [wintypes.HWND]
    user32.SetForegroundWindow.restype = wintypes.BOOL

    user32.TrackPopupMenu.argtypes = [
        wintypes.HMENU,
        wintypes.UINT,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        wintypes.HWND,
        wintypes.LPVOID,
    ]
    user32.TrackPopupMenu.restype = wintypes.BOOL

    user32.PostMessageW.argtypes = [
        wintypes.HWND,
        wintypes.UINT,
        wintypes.WPARAM,
        wintypes.LPARAM,
    ]
    user32.PostMessageW.restype = wintypes.BOOL

    user32.DestroyMenu.argtypes = [wintypes.HMENU]
    user32.DestroyMenu.restype = wintypes.BOOL

    user32.DestroyWindow.argtypes = [wintypes.HWND]
    user32.DestroyWindow.restype = wintypes.BOOL

    user32.PostQuitMessage.argtypes = [ctypes.c_int]
    user32.PostQuitMessage.restype = None

    user32.GetMessageW.argtypes = [
        ctypes.POINTER(wintypes.MSG),
        wintypes.HWND,
        wintypes.UINT,
        wintypes.UINT,
    ]
    user32.GetMessageW.restype = wintypes.BOOL

    user32.TranslateMessage.argtypes = [ctypes.POINTER(wintypes.MSG)]
    user32.TranslateMessage.restype = wintypes.BOOL

    user32.DispatchMessageW.argtypes = [ctypes.POINTER(wintypes.MSG)]
    user32.DispatchMessageW.restype = LRESULT

    shell32.Shell_NotifyIconW.argtypes = [
        wintypes.DWORD,
        ctypes.POINTER(NOTIFYICONDATAW),
    ]
    shell32.Shell_NotifyIconW.restype = wintypes.BOOL

    hinstance = kernel32.GetModuleHandleW(None)
    class_name = f"SlushayTrayWindowClass_{os.getpid()}"
    nid_ref: list[NOTIFYICONDATAW] = []

    def show_context_menu(hwnd: int) -> None:
        menu = user32.CreatePopupMenu()
        if not menu:
            return
        user32.AppendMenuW(menu, MF_STRING, IDM_OPEN, "打开 Слушай (浏览器) / Open")
        user32.AppendMenuW(menu, MF_STRING, IDM_DATA_DIR, "打开数据目录 / Open Data Folder")
        user32.AppendMenuW(menu, MF_STRING, IDM_LOG, "查看运行日志 / View Log")
        user32.AppendMenuW(menu, MF_SEPARATOR, 0, None)
        user32.AppendMenuW(menu, MF_STRING, IDM_QUIT, "退出 Слушай / Quit")
        pt = wintypes.POINT()
        user32.GetCursorPos(ctypes.byref(pt))
        user32.SetForegroundWindow(hwnd)
        user32.TrackPopupMenu(menu, TPM_RIGHTBUTTON, pt.x, pt.y, 0, hwnd, None)
        user32.PostMessageW(hwnd, WM_NULL, 0, 0)
        user32.DestroyMenu(menu)

    def wnd_proc(hwnd, msg, wparam, lparam):
        if msg == WM_TRAYICON:
            if lparam == WM_LBUTTONDBLCLK:
                webbrowser.open(url)
                return 0
            if lparam == WM_RBUTTONUP:
                show_context_menu(hwnd)
                return 0
        elif msg == WM_COMMAND:
            cmd = wparam & 0xFFFF
            if cmd == IDM_OPEN:
                webbrowser.open(url)
                return 0
            if cmd == IDM_DATA_DIR:
                open_path_in_explorer(data_dir)
                return 0
            if cmd == IDM_LOG:
                if log_path.exists():
                    os.startfile(str(log_path))  # type: ignore[attr-defined]
                return 0
            if cmd == IDM_QUIT:
                user32.DestroyWindow(hwnd)
                return 0
        elif msg == WM_CLOSE:
            user32.DestroyWindow(hwnd)
            return 0
        elif msg == WM_DESTROY:
            if nid_ref:
                shell32.Shell_NotifyIconW(NIM_DELETE, ctypes.byref(nid_ref[0]))
            on_quit()
            user32.PostQuitMessage(0)
            return 0
        return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

    wnd_proc_cb = WNDPROC(wnd_proc)
    wc = WNDCLASSW()
    wc.lpfnWndProc = wnd_proc_cb
    wc.hInstance = hinstance
    wc.lpszClassName = class_name
    atom = user32.RegisterClassW(ctypes.byref(wc))
    if not atom:
        logger.warning("RegisterClassW failed; falling back to tray-less background mode.")
        return False

    hwnd = user32.CreateWindowExW(
        0, class_name, APP_TITLE, 0, 0, 0, 0, 0, None, None, hinstance, None
    )
    if not hwnd:
        logger.warning("CreateWindowExW failed; falling back to tray-less background mode.")
        return False

    hicon = None
    if icon_path.exists():
        hicon = user32.LoadImageW(
            None, str(icon_path), IMAGE_ICON, 0, 0, LR_LOADFROMFILE | LR_DEFAULTSIZE
        )
    if not hicon:
        hicon = user32.LoadIconW(None, ctypes.c_void_p(IDI_APPLICATION))

    nid = NOTIFYICONDATAW()
    nid.cbSize = ctypes.sizeof(NOTIFYICONDATAW)
    nid.hWnd = hwnd
    nid.uID = 1
    nid.uFlags = NIF_MESSAGE | NIF_ICON | NIF_TIP
    nid.uCallbackMessage = WM_TRAYICON
    nid.hIcon = hicon
    nid.szTip = f"{APP_TITLE} — {url}"[:127]
    nid_ref.append(nid)

    if not shell32.Shell_NotifyIconW(NIM_ADD, ctypes.byref(nid)):
        logger.warning("Shell_NotifyIconW(NIM_ADD) failed (no desktop shell?); keeping server alive.")
        return False

    logger.info("System tray icon initialized cleanly (hwnd=%#x).", hwnd)
    if on_hwnd is not None:
        try:
            on_hwnd(int(hwnd))
        except Exception:
            pass
    msg = wintypes.MSG()
    while True:
        res = user32.GetMessageW(ctypes.byref(msg), None, 0, 0)
        if res <= 0:
            break
        user32.TranslateMessage(ctypes.byref(msg))
        user32.DispatchMessageW(ctypes.byref(msg))
    return True


def _resolve_launch_port(user_root: Path) -> int:
    raw = (os.environ.get("SLUSHAY_RELAUNCH_PORT") or "").strip()
    saved_port = consume_relaunch_port(user_root)
    if raw.isdigit():
        val = int(raw)
        if 1024 <= val <= 65535:
            return val
    if saved_port is not None:
        return saved_port
    return DEFAULT_PORT


def main() -> int:
    ensure_stdio_streams()
    parser = argparse.ArgumentParser(description="Slushay Windows Desktop Launcher")
    parser.add_argument("--port", type=int, default=None)
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument("--no-tray", action="store_true")
    parser.add_argument("--stop", action="store_true")
    parser.add_argument("--preserve-port", action="store_true")
    args = parser.parse_args()

    install_dir = get_install_dir()
    user_root = get_user_data_root()
    data_dir = user_root / "data"
    data_dir.mkdir(parents=True, exist_ok=True)

    if args.stop:
        return stop_running_instance(user_root, preserve_port=args.preserve_port)

    log_path = setup_logging(user_root / "logs")
    logger = logging.getLogger("slushay.desktop")

    # Configure writable user database & read-only install layout
    os.environ.setdefault("SLUSHAY_DB_PATH", str(data_dir / "slushay.db"))
    os.environ.setdefault("SLUSHAY_AUTH_MODE", "local")
    os.environ.setdefault("PYTHONUTF8", "1")
    bundled_dicts = install_dir / "data" / "dicts"
    if bundled_dicts.is_dir():
        os.environ.setdefault("SLUSHAY_BUNDLED_DICTS_DIR", str(bundled_dicts))
    if (install_dir / "lite.marker").exists():
        os.environ.setdefault("SLUSHAY_DISABLE_ASR", "1")

    preferred_port = args.port if args.port is not None else _resolve_launch_port(user_root)
    instance_id = compute_instance_id(user_root)

    mutex_handle = acquire_startup_mutex()
    try:
        # If this installation is already running, open its browser URL and exit cleanly.
        # Never exit early for a different Slushay instance (e.g. a dev server on 8765).
        existing = read_runtime_state(user_root)
        if existing and isinstance(existing.get("port"), int):
            existing_pid = existing.get("pid")
            allow_legacy = (
                sys.platform != "win32"
                or (
                    isinstance(existing_pid, int)
                    and _is_same_install_python(_get_process_image_path(existing_pid))
                )
            )
            if is_same_slushay_instance(
                existing["port"],
                instance_id,
                allow_legacy_unidentified=allow_legacy,
            ):
                live_url = f"http://127.0.0.1:{existing['port']}/"
                logger.info("Slushay already running at %s; opening browser.", live_url)
                if not args.no_browser:
                    webbrowser.open(live_url)
                return 0
        if not is_port_free(preferred_port) and is_same_slushay_instance(
            preferred_port,
            instance_id,
            allow_legacy_unidentified=False,
        ):
            live_url = f"http://127.0.0.1:{preferred_port}/"
            logger.info("Slushay already running on preferred port %s; opening browser.", live_url)
            if not args.no_browser:
                webbrowser.open(live_url)
            return 0

        port = pick_port(preferred_port)
        os.environ["SLUSHAY_RELAUNCH_PORT"] = str(port)
        ensure_port_allowed_in_cors(port)
        url = f"http://127.0.0.1:{port}/"
        backend_dir = install_dir / "backend"
        if str(backend_dir) not in sys.path:
            sys.path.insert(0, str(backend_dir))
        os.chdir(backend_dir)

        import uvicorn
        from app.main import app as fastapi_app

        config = uvicorn.Config(
            fastapi_app,
            host="127.0.0.1",
            port=port,
            log_level="info",
            log_config=None,
            access_log=False,
        )
        server = uvicorn.Server(config)
        # Do not install signal handlers when running inside a background thread
        server.install_signal_handlers = lambda: None  # type: ignore[method-assign]

        server_error: list[BaseException] = []

        def _serve() -> None:
            try:
                server.run()
            except BaseException as exc:  # pragma: no cover
                server_error.append(exc)
                logger.exception("Uvicorn server crashed")

        write_runtime_state(user_root, port, instance_id=instance_id)
        thread = threading.Thread(target=_serve, name="slushay-uvicorn", daemon=True)
        thread.start()

        ready = False
        deadline = time.monotonic() + STARTUP_TIMEOUT_SEC
        while time.monotonic() < deadline:
            if server_error:
                raise server_error[0]
            if is_slushay_healthy(port, timeout=0.6):
                ready = True
                break
            time.sleep(0.25)

        if not ready:
            raise TimeoutError(
                f"Backend did not respond on {url} within {int(STARTUP_TIMEOUT_SEC)} seconds."
            )

        logger.info("Slushay desktop server started cleanly on %s", url)
    except Exception as exc:
        logger.exception("Slushay desktop startup failed")
        if not args.no_tray:
            show_error_box(
                f"{APP_TITLE} 启动失败",
                f"启动本地服务失败：{exc}\n\n请查看日志：{log_path}",
            )
        remove_runtime_state(user_root)
        return 1
    finally:
        release_startup_mutex(mutex_handle)

    if not args.no_browser:
        webbrowser.open(url)

    try:
        tray_ran = False
        if not args.no_tray and sys.platform == "win32":
            def _shutdown() -> None:
                logger.info("Quit requested from tray icon; shutting down Uvicorn...")
                try:
                    from app.services import youtube_panel
                    youtube_panel.close_guest()
                except Exception:
                    pass
                server.should_exit = True

            try:
                tray_ran = run_tray_loop(
                    url=url,
                    icon_path=install_dir / "slushay.ico",
                    data_dir=data_dir,
                    log_path=log_path,
                    on_quit=_shutdown,
                    logger=logger,
                    on_hwnd=lambda h: write_runtime_state(user_root, port, instance_id=instance_id, tray_hwnd=h),
                )
            except Exception:
                logger.exception("Tray loop raised an unexpected error; keeping server alive.")
                tray_ran = False

        if tray_ran:
            thread.join(timeout=5.0)
        else:
            try:
                while thread.is_alive():
                    thread.join(timeout=0.5)
            except KeyboardInterrupt:
                server.should_exit = True
                thread.join(timeout=5.0)
        return 0
    finally:
        remove_runtime_state(user_root)


if __name__ == "__main__":
    raise SystemExit(main())

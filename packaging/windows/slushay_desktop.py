"""Windows desktop launcher & system tray host for Слушай (Slushay).

Runs the bundled FastAPI/Uvicorn backend on localhost with zero console window,
stores all user data under %LOCALAPPDATA%\\Slushay (preserving data across upgrades),
opens the browser automatically, and provides a native Win32 system tray icon.
"""

from __future__ import annotations

import argparse
import ctypes
from ctypes import wintypes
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
APP_TITLE = "Слушай (Slushay)"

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
        ctypes.windll.user32.MessageBoxW(None, message, title, 0x10)
    else:
        print(f"{title}: {message}", file=sys.stderr)


def is_slushay_healthy(port: int, timeout: float = 1.2) -> bool:
    url = f"http://127.0.0.1:{port}/api/health"
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:
            if resp.status != 200:
                return False
            data = json.loads(resp.read().decode("utf-8", errors="ignore"))
            return data.get("service") == "slushay"
    except Exception:
        return False


def is_port_free(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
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


def read_runtime_state(user_root: Path) -> dict | None:
    state_file = user_root / "runtime.json"
    if not state_file.exists():
        return None
    try:
        return json.loads(state_file.read_text(encoding="utf-8"))
    except Exception:
        return None


def write_runtime_state(user_root: Path, port: int) -> Path:
    state_file = user_root / "runtime.json"
    payload = {
        "pid": os.getpid(),
        "port": port,
        "url": f"http://127.0.0.1:{port}/",
    }
    state_file.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return state_file


def remove_runtime_state(user_root: Path) -> None:
    state_file = user_root / "runtime.json"
    try:
        if state_file.exists():
            data = json.loads(state_file.read_text(encoding="utf-8"))
            if data.get("pid") == os.getpid():
                state_file.unlink(missing_ok=True)
    except Exception:
        pass


def stop_running_instance(user_root: Path) -> int:
    state = read_runtime_state(user_root)
    if not state:
        return 0
    pid = state.get("pid")
    if isinstance(pid, int) and pid > 0 and pid != os.getpid():
        if sys.platform == "win32":
            subprocess.run(
                ["taskkill", "/PID", str(pid), "/T", "/F"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=False,
            )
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
) -> None:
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

    user32.DefWindowProcW.argtypes = [
        wintypes.HWND,
        wintypes.UINT,
        wintypes.WPARAM,
        wintypes.LPARAM,
    ]
    user32.DefWindowProcW.restype = LRESULT

    hinstance = kernel32.GetModuleHandleW(None)
    class_name = "SlushayTrayWindowClass"
    nid_ref: list[NOTIFYICONDATAW] = []

    def show_context_menu(hwnd: int) -> None:
        menu = user32.CreatePopupMenu()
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
    user32.RegisterClassW(ctypes.byref(wc))

    hwnd = user32.CreateWindowExW(
        0, class_name, APP_TITLE, 0, 0, 0, 0, 0, None, None, hinstance, None
    )

    hicon = None
    if icon_path.exists():
        hicon = user32.LoadImageW(
            None, str(icon_path), IMAGE_ICON, 0, 0, LR_LOADFROMFILE | LR_DEFAULTSIZE
        )
    if not hicon:
        hicon = user32.LoadIconW(None, IDI_APPLICATION)

    nid = NOTIFYICONDATAW()
    nid.cbSize = ctypes.sizeof(NOTIFYICONDATAW)
    nid.hWnd = hwnd
    nid.uID = 1
    nid.uFlags = NIF_MESSAGE | NIF_ICON | NIF_TIP
    nid.uCallbackMessage = WM_TRAYICON
    nid.hIcon = hicon
    nid.szTip = f"{APP_TITLE} — {url}"[:127]
    nid_ref.append(nid)
    shell32.Shell_NotifyIconW(NIM_ADD, ctypes.byref(nid))

    msg = wintypes.MSG()
    while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
        user32.TranslateMessage(ctypes.byref(msg))
        user32.DispatchMessageW(ctypes.byref(msg))


def ensure_stdio_streams() -> None:
    """Under pythonw.exe (windowless GUI subsystem), sys.stdout/sys.stderr are None.

    Redirect missing streams to UTF-8 devnull so uvicorn, yt-dlp, tqdm, and other
    third-party libraries never crash calling .isatty() or .write().
    """
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w", encoding="utf-8", errors="replace")
    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w", encoding="utf-8", errors="replace")


def main() -> int:
    ensure_stdio_streams()
    parser = argparse.ArgumentParser(description="Slushay Windows Desktop Launcher")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument("--no-tray", action="store_true")
    parser.add_argument("--stop", action="store_true")
    args = parser.parse_args()

    install_dir = get_install_dir()
    user_root = get_user_data_root()
    data_dir = user_root / "data"
    data_dir.mkdir(parents=True, exist_ok=True)

    if args.stop:
        return stop_running_instance(user_root)

    log_path = setup_logging(user_root / "logs")
    logger = logging.getLogger("slushay.desktop")

    # Configure writable user database & read-only install layout
    os.environ.setdefault("SLUSHAY_DB_PATH", str(data_dir / "slushay.db"))
    os.environ.setdefault("SLUSHAY_AUTH_MODE", "local")
    if (install_dir / "lite.marker").exists():
        os.environ.setdefault("SLUSHAY_DISABLE_ASR", "1")

    # If already running, simply open the existing browser URL and exit
    existing = read_runtime_state(user_root)
    if existing and isinstance(existing.get("port"), int):
        if is_slushay_healthy(existing["port"]):
            live_url = f"http://127.0.0.1:{existing['port']}/"
            logger.info("Slushay already running at %s; opening browser.", live_url)
            if not args.no_browser:
                webbrowser.open(live_url)
            return 0
    if is_slushay_healthy(args.port):
        live_url = f"http://127.0.0.1:{args.port}/"
        logger.info("Slushay already running on default port %s; opening browser.", live_url)
        if not args.no_browser:
            webbrowser.open(live_url)
        return 0

    try:
        port = pick_port(args.port)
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

        write_runtime_state(user_root, port)
        thread = threading.Thread(target=_serve, name="slushay-uvicorn", daemon=True)
        thread.start()

        ready = False
        for _ in range(100):
            if server_error:
                raise server_error[0]
            if is_slushay_healthy(port, timeout=0.6):
                ready = True
                break
            time.sleep(0.25)

        if not ready:
            raise TimeoutError(
                f"Backend did not respond on {url} within 25 seconds."
            )

        logger.info("Slushay desktop server started cleanly on %s", url)
        if not args.no_browser:
            webbrowser.open(url)

        if args.no_tray or sys.platform != "win32":
            try:
                while thread.is_alive():
                    thread.join(timeout=0.5)
            except KeyboardInterrupt:
                server.should_exit = True
                thread.join(timeout=5.0)
        else:
            def _shutdown() -> None:
                logger.info("Quit requested from tray icon; shutting down Uvicorn...")
                server.should_exit = True

            run_tray_loop(
                url=url,
                icon_path=install_dir / "slushay.ico",
                data_dir=data_dir,
                log_path=log_path,
                on_quit=_shutdown,
            )
            thread.join(timeout=5.0)
        return 0
    except Exception as exc:
        logger.exception("Slushay desktop startup failed")
        if not args.no_tray:
            show_error_box(
                f"{APP_TITLE} 启动失败",
                f"启动本地服务失败：{exc}\n\n请查看日志：{log_path}",
            )
        return 1
    finally:
        remove_runtime_state(user_root)


if __name__ == "__main__":
    raise SystemExit(main())

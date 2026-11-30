from __future__ import annotations

import ctypes
import os
import subprocess
import sys
import time
from ctypes import wintypes
from pathlib import Path

from .inject import InjectError, _log

IS_WINDOWS = sys.platform == "win32"
OFFSCREEN = (-4000, -4000)
WINDOW_SIZE = (1018, 635)

ROOT = Path(__file__).resolve().parents[3]
FRONTEND = ROOT / "re/vendors/rosemary_auto/Rosemary.exe"
INVOKE_PS1 = ROOT / "tools/ui_invoke_inject.ps1"

SWP_NOZORDER = 0x0004
SWP_NOACTIVATE = 0x0010

user32 = ctypes.WinDLL("user32", use_last_error=True) if IS_WINDOWS else None


def frontend_path() -> Path:
    override = os.environ.get("OPENSPLOIT_FRONTEND")
    if override and Path(override).is_file():
        return Path(override)
    if FRONTEND.is_file():
        return FRONTEND
    raise InjectError("The attach helper is missing. Update the engine, then retry.")


SM_XVIRTUALSCREEN, SM_YVIRTUALSCREEN = 76, 77
SM_CXVIRTUALSCREEN, SM_CYVIRTUALSCREEN = 78, 79


def offscreen_point() -> tuple[int, int]:
    try:
        user32.GetSystemMetrics.restype = ctypes.c_int
        user32.GetSystemMetrics.argtypes = [ctypes.c_int]
        left = user32.GetSystemMetrics(SM_XVIRTUALSCREEN)
        top = user32.GetSystemMetrics(SM_YVIRTUALSCREEN)
        width = user32.GetSystemMetrics(SM_CXVIRTUALSCREEN)
        height = user32.GetSystemMetrics(SM_CYVIRTUALSCREEN)
        if width > 0 and height > 0:
            return left + width + 80, top
    except Exception:
        pass
    return OFFSCREEN


def _windows_of(pid: int) -> list[int]:
    found: list[int] = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def visit(hwnd, _param):
        owner = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
        if owner.value == pid and user32.IsWindowVisible(hwnd):
            found.append(int(hwnd))
        return True

    user32.EnumWindows(ctypes.cast(visit, ctypes.c_void_p), 0)
    return found


def _invoke(script: Path, timeout: float = 30.0, hwnd: int | None = None) -> tuple[bool, str]:
    command = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script)]
    if hwnd:
        command += ["-Hwnd", str(hwnd)]
    try:
        done = subprocess.run(command, capture_output=True, text=True, timeout=timeout,
                              creationflags=0x08000000)
    except Exception as exc:
        return False, str(exc)
    return done.returncode == 0 and "invoked" in done.stdout, (done.stdout or "") + (done.stderr or "")


def attach(pid: int | None = None, timeout: float = 45.0) -> dict:
    from .rosemary import pipe_exists, roblox_pids

    if not IS_WINDOWS:
        raise InjectError("Attaching needs Windows with the game running.")
    running = roblox_pids()
    if pid is None:
        if not running:
            raise InjectError("No game client is running.")
        pid = running[-1]
    pid = int(pid)
    if pipe_exists(pid):
        return {"pid": pid, "strategy": "already attached"}

    exe = frontend_path()
    if not INVOKE_PS1.is_file():
        raise InjectError("The attach helper is missing. Update the engine, then retry.")

    process = subprocess.Popen([str(exe)], cwd=str(exe.parent),
                               stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL)
    _log(f"front-end started pid {process.pid}")
    try:
        moved = False
        deadline = time.time() + 30.0
        while time.time() < deadline:
            if process.poll() is not None:
                raise InjectError("The attach helper closed before it was ready.")
            windows = _windows_of(process.pid)
            if windows:
                if not moved:
                    spot = offscreen_point()
                    _log(f"placing front-end at {spot}")
                    user32.SetWindowPos(wintypes.HWND(windows[0]), None, spot[0],
                                        spot[1], WINDOW_SIZE[0], WINDOW_SIZE[1],
                                        SWP_NOZORDER | SWP_NOACTIVATE)
                    moved = True
                    time.sleep(1.2)
                break
            time.sleep(0.15)
        else:
            raise InjectError("The attach helper did not open in time.")

        ok = False
        output = ""
        for attempt in range(20):
            ok, output = _invoke(INVOKE_PS1, timeout=25.0, hwnd=windows[0])
            if ok:
                _log(f"uia invoke ok on attempt {attempt + 1}")
                break
            if process.poll() is not None:
                break
            time.sleep(0.8)
        if not ok:
            tail = " / ".join((output or "").strip().splitlines()[-3:])
            _log(f"uia invoke failed: {tail}")
            raise InjectError("The attach helper could not be driven. Try again.")

        deadline = time.time() + timeout
        while time.time() < deadline:
            if pipe_exists(pid):
                time.sleep(0.4)
                return {"pid": pid, "strategy": "front-end"}
            if process.poll() is not None:
                break
            time.sleep(0.25)
        raise InjectError("The client did not answer in time. Try again.")
    finally:
        try:
            process.kill()
        except Exception:
            pass
        _log("front-end closed")

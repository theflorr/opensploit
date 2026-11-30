from __future__ import annotations

import ctypes
import os
import subprocess
import sys
import time
from ctypes import wintypes
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from opensploit.core.rosemary import live_pids, pipe_exists, roblox_pids

ROBLOX_EXE = ROOT / "re/vendors/rosemary_auto/Rosemary.exe"
CAPTURE = Path(os.environ.get("TEMP", ".")) / "opensploit_capture"
INJECT_OFFSET = (927, 360)
OFFSCREEN = (-4000, -4000)

user32 = ctypes.WinDLL("user32", use_last_error=True)
gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)

user32.EnumWindows.argtypes = [ctypes.c_void_p, wintypes.LPARAM]
user32.EnumChildWindows.argtypes = [wintypes.HWND, ctypes.c_void_p, wintypes.LPARAM]
user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
user32.GetClientRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
user32.PrintWindow.argtypes = [wintypes.HWND, wintypes.HDC, wintypes.UINT]
user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int,
                                ctypes.c_int, ctypes.c_int, wintypes.UINT]

WM_LBUTTONDOWN, WM_LBUTTONUP, WM_MOUSEMOVE = 0x0201, 0x0202, 0x0200
SWP_NOZORDER, SWP_NOACTIVATE = 0x0004, 0x0010


def windows_of(pid: int) -> list[int]:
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


def children(hwnd: int) -> list[int]:
    found: list[int] = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def visit(child, _param):
        found.append(int(child))
        return True

    user32.EnumChildWindows(wintypes.HWND(hwnd), ctypes.cast(visit, ctypes.c_void_p), 0)
    return found


def capture(hwnd: int, name: str) -> Path | None:
    rect = wintypes.RECT()
    if not user32.GetClientRect(wintypes.HWND(hwnd), ctypes.byref(rect)):
        return None
    width, height = rect.right - rect.left, rect.bottom - rect.top
    if width <= 0 or height <= 0:
        return None
    try:
        from PIL import Image
    except Exception:
        return None
    hdc = user32.GetDC(wintypes.HWND(hwnd))
    memory = gdi32.CreateCompatibleDC(hdc)
    bitmap = gdi32.CreateCompatibleBitmap(hdc, width, height)
    previous = gdi32.SelectObject(memory, bitmap)
    user32.PrintWindow(wintypes.HWND(hwnd), memory, 0)
    buffer = ctypes.create_string_buffer(width * height * 4)
    class BITMAPINFOHEADER(ctypes.Structure):
        _fields_ = [("biSize", wintypes.DWORD), ("biWidth", ctypes.c_long),
                    ("biHeight", ctypes.c_long), ("biPlanes", wintypes.WORD),
                    ("biBitCount", wintypes.WORD), ("biCompression", wintypes.DWORD),
                    ("biSizeImage", wintypes.DWORD), ("biXPelsPerMeter", ctypes.c_long),
                    ("biYPelsPerMeter", ctypes.c_long), ("biClrUsed", wintypes.DWORD),
                    ("biClrImportant", wintypes.DWORD)]
    header = BITMAPINFOHEADER()
    header.biSize = ctypes.sizeof(BITMAPINFOHEADER)
    header.biWidth = width
    header.biHeight = -height
    header.biPlanes = 1
    header.biBitCount = 32
    gdi32.GetDIBits(memory, bitmap, 0, height, buffer, ctypes.byref(header), 0)
    gdi32.SelectObject(memory, previous)
    gdi32.DeleteObject(bitmap)
    gdi32.DeleteDC(memory)
    user32.ReleaseDC(wintypes.HWND(hwnd), hdc)
    CAPTURE.mkdir(parents=True, exist_ok=True)
    path = CAPTURE / name
    Image.frombuffer("RGBA", (width, height), buffer.raw, "raw", "BGRA", 0, 1).save(path)
    return path


def click(hwnd: int, x: int, y: int) -> None:
    point = (y << 16) | (x & 0xFFFF)
    user32.PostMessageW(wintypes.HWND(hwnd), WM_MOUSEMOVE, 0, point)
    time.sleep(0.05)
    user32.PostMessageW(wintypes.HWND(hwnd), WM_LBUTTONDOWN, 1, point)
    time.sleep(0.05)
    user32.PostMessageW(wintypes.HWND(hwnd), WM_LBUTTONUP, 0, point)


def main(argv: list[str]) -> int:
    from opensploit.core import official

    if "--dry-run" in argv:
        exe = official.frontend_path()
        print("front-end:", exe)
        print("invoke script:", official.INVOKE_PS1, official.INVOKE_PS1.is_file())
        return 0
    try:
        result = official.attach()
    except Exception as exc:
        print("attach failed:", exc)
        return 1
    print("attached:", result)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))

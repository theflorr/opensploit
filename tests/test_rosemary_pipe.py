from __future__ import annotations

import ctypes
import struct
import sys
import threading
import time
from ctypes import wintypes
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from opensploit.core.inject import find_pipe_guard
from opensploit.core.rosemary import RosemaryClient

k32 = ctypes.windll.kernel32
PID = 999999
NAME = f"\\\\.\\pipe\\rosemary-{PID}"
received: list[bytes] = []


def server():
    k32.CreateNamedPipeW.restype = wintypes.HANDLE
    h = k32.CreateNamedPipeW(NAME, 3, 0, 1, 4096, 4096, 0, None)
    if not h or h == wintypes.HANDLE(-1).value:
        raise SystemExit(f"CreateNamedPipe failed: {k32.GetLastError()}")
    try:
        k32.ConnectNamedPipe(h, None)
        hdr = b""
        while len(hdr) < 8:
            buf = ctypes.create_string_buffer(8 - len(hdr))
            n = wintypes.DWORD()
            if not k32.ReadFile(h, buf, len(buf), ctypes.byref(n), None) or not n.value:
                return
            hdr += buf.raw[:n.value]
        magic, length = hdr[:4], struct.unpack("<I", hdr[4:])[0]
        body = b""
        while len(body) < length:
            buf = ctypes.create_string_buffer(length - len(body))
            n = wintypes.DWORD()
            if not k32.ReadFile(h, buf, len(buf), ctypes.byref(n), None) or not n.value:
                return
            body += buf.raw[:n.value]
        received.append((magic, length, body))
        k32.WriteFile(h, b"OK", 2, ctypes.byref(wintypes.DWORD()), None)
        time.sleep(0.3)
    finally:
        k32.DisconnectNamedPipe(h)
        k32.CloseHandle(h)


def main() -> int:
    t = threading.Thread(target=server, daemon=True)
    t.start()
    time.sleep(0.3)

    script = 'print("pipe test")'
    client = RosemaryClient(PID, timeout=3).connect()
    answer = client.send(script.encode())
    client.close()
    t.join(timeout=2)

    checks = [
        ("answered OK", answer == b"OK", repr(answer)),
        ("server got a frame", len(received) == 1, str(len(received))),
        ("magic is YMSR", received and received[0][0] == b"YMSR",
         repr(received[0][0]) if received else "-"),
        ("length matches", received and received[0][1] == len(script),
         str(received[0][1]) if received else "-"),
        ("payload is the script", received and received[0][2] == script.encode(),
         repr(received[0][2]) if received else "-"),
        ("pipe guard found", find_pipe_guard(
            b"abc\x84\xdb\x0f\x84\x11\x22\x33\x44\x49\x8b\xce\xe8\x55\x66\x77\x88") == 5,
         str(find_pipe_guard(
             b"abc\x84\xdb\x0f\x84\x11\x22\x33\x44\x49\x8b\xce\xe8\x55\x66\x77\x88"))),
        ("pipe guard absent", find_pipe_guard(b"no guard here") is None,
         str(find_pipe_guard(b"no guard here"))),
    ]
    bad = 0
    for label, ok, detail in checks:
        print(f"{'PASS' if ok else 'FAIL'}  {label}  ({detail})")
        bad += 0 if ok else 1
    print()
    print("all checks passed" if not bad else f"{bad} failed")
    return 0 if not bad else 1


if __name__ == "__main__":
    raise SystemExit(main())

from __future__ import annotations

import argparse
import base64
import hashlib
import os
import socket
import struct
import sys
import threading
import time

GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"


def handshake(conn):
    data = b""
    while b"\r\n\r\n" not in data:
        chunk = conn.recv(4096)
        if not chunk:
            return None
        data += chunk
    head = data.split(b"\r\n\r\n", 1)[0].decode("latin-1")
    key = None
    for line in head.split("\r\n"):
        if line.lower().startswith("sec-websocket-key:"):
            key = line.split(":", 1)[1].strip()
    if not key:
        return head
    accept = base64.b64encode(hashlib.sha1((key + GUID).encode()).digest()).decode()
    conn.sendall(("HTTP/1.1 101 Switching Protocols\r\n"
                  "Upgrade: websocket\r\nConnection: Upgrade\r\n"
                  f"Sec-WebSocket-Accept: {accept}\r\n\r\n").encode())
    return head


def recv_frame(conn):
    hdr = conn.recv(2)
    if len(hdr) < 2:
        return None
    b1, b2 = hdr
    opcode = b1 & 0x0F
    masked = b2 & 0x80
    ln = b2 & 0x7F
    if ln == 126:
        ln = struct.unpack(">H", conn.recv(2))[0]
    elif ln == 127:
        ln = struct.unpack(">Q", conn.recv(8))[0]
    mask = conn.recv(4) if masked else b"\x00" * 4
    payload = b""
    while len(payload) < ln:
        chunk = conn.recv(ln - len(payload))
        if not chunk:
            break
        payload += chunk
    if masked:
        payload = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
    return opcode, payload


def send_text(conn, text):
    data = text.encode("utf-8")
    header = bytearray([0x81])
    if len(data) < 126:
        header.append(len(data))
    elif len(data) < 65536:
        header.append(126)
        header += struct.pack(">H", len(data))
    else:
        header.append(127)
        header += struct.pack(">Q", len(data))
    conn.sendall(bytes(header) + data)


def log(out, msg):
    line = f"{time.strftime('%H:%M:%S')} {msg}"
    print(line, flush=True)
    with open(out, "a", encoding="utf-8") as f:
        f.write(line + "\n")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, required=True)
    ap.add_argument("--out", default=os.path.join(os.environ.get("TEMP", "."), "opencode", "ws_frames.log"))
    args = ap.parse_args()
    os.makedirs(os.path.dirname(args.out), exist_ok=True)
    send_path = args.out + ".send"
    if os.path.exists(send_path):
        os.remove(send_path)

    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind(("127.0.0.1", args.port))
    srv.listen(8)
    log(args.out, f"listening ws://127.0.0.1:{args.port}")

    while True:
        conn, addr = srv.accept()
        log(args.out, f"connection from {addr}")
        threading.Thread(target=serve, args=(conn, args.out, send_path), daemon=True).start()


def serve(conn, out, send_path):
    try:
        head = handshake(conn)
        log(out, f"handshake: {head.splitlines()[0] if head else 'none'}")
        last_size = 0
        while True:
            if os.path.exists(send_path):
                try:
                    text = open(send_path, encoding="utf-8").read()
                except OSError:
                    text = ""
                if text and len(text) != last_size:
                    for line in text.splitlines():
                        if line.strip():
                            send_text(conn, line)
                            log(out, f">>> {line[:300]}")
                    last_size = len(text)
            frame = recv_frame(conn)
            if frame is None:
                log(out, "connection closed")
                return
            op, payload = frame
            if op == 0x8:
                log(out, "close frame")
                return
            if op == 0x9:
                conn.sendall(bytes([0x8A, len(payload)]) + payload)
                continue
            try:
                as_text = payload.decode("utf-8")
                shown = as_text if as_text.isprintable() else as_text[:400]
                log(out, f"<<< op={op} len={len(payload)} {shown[:600]}")
            except UnicodeDecodeError:
                log(out, f"<<< op={op} len={len(payload)} hex={payload[:80].hex()}")
    except Exception as exc:
        log(out, f"error: {exc!r}")
    finally:
        try:
            conn.close()
        except Exception:
            pass


if __name__ == "__main__":
    sys.exit(main())

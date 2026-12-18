#!/usr/bin/env python3
from __future__ import annotations

import argparse
import ctypes
import hashlib
import io
import json
import os
import pprint
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import traceback
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
sys.path.insert(0, str(SRC))

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/126.0 Safari/537.36")

OFFICIAL_HOSTS = ("pixeldrain.com", "storage.to", "gofile.io")
SITE = "https://rosemary.wtf"
ENDPOINT = SITE + "/endpoint.json"
GOFILE_API = "https://api.gofile.io"
GOFILE_WT_JS = "https://gofile.io/js/wt.obf.js"
GOFILE_LANG = "en-US"

VENDOR_DIR = ROOT / "re" / "vendors" / "rosemary_auto"
PROFILE_PY = SRC / "opensploit" / "core" / "rosemary_profile.py"
PYPROJECT = ROOT / "pyproject.toml"
VERSION_PY = SRC / "opensploit" / "__init__.py"

KNOWN_MAGIC = b"YMSR"
KNOWN_MMAX = 0x800000
PIPE_PREFIX = "rosemary-"
PIPE_GUARD_PATTERN = re.compile(
    rb"\x84\xdb\x0f\x84.{4}\x49\x8b\xce\xe8", re.S)


LOG_FILE = VENDOR_DIR / "update.log"


def detail(msg: str) -> None:
    try:
        LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
        with LOG_FILE.open("a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())}  {msg}\n")
    except Exception:
        pass


def log(msg: str) -> None:
    print(f"[*] {msg}", flush=True)


def warn(msg: str) -> None:
    print(f"[!] {msg}", flush=True)


def notify(text: str, title: str = "OpenSploit", warning: bool = True) -> None:
    print(f"[!] {text}", flush=True)
    if os.environ.get("OPENSPLOIT_NO_DIALOG"):
        return
    try:
        flags = 0x30 if warning else 0x40
        ctypes.windll.user32.MessageBoxW(None, text, title, flags)
    except Exception:
        pass


class FetchError(RuntimeError):
    pass


_DOWNLOAD_HEADERS: dict = {}


def download_headers() -> dict:
    return dict(_DOWNLOAD_HEADERS)


def http_get(url: str, timeout: int = 300, attempts: int = 3,
             headers: dict | None = None, method: str = "GET",
             data: bytes | None = None) -> bytes:
    last: Exception | None = None
    merged = {"User-Agent": UA}
    merged.update(headers or {})
    for i in range(attempts):
        try:
            req = urllib.request.Request(url, data=data, headers=merged, method=method)
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read()
        except Exception as exc:
            last = exc
            detail(f"http attempt {i + 1}/{attempts} failed: {exc}")
            if i + 1 < attempts:
                time.sleep(1.5 * (i + 1))
    raise FetchError(f"network request failed: {last}") from last


def sha256(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def pe_timestamp(data: bytes) -> int:
    try:
        e = struct.unpack_from("<I", data, 0x3C)[0]
        return struct.unpack_from("<I", data, e + 8)[0]
    except Exception:
        return 0


def rosemary_endpoint() -> dict:
    try:
        raw = http_get(ENDPOINT, timeout=30)
        data = json.loads(raw)
        if isinstance(data, dict):
            return data
    except Exception as exc:
        warn(f"endpoint.json: {exc}")
    return {}


def download_link() -> str:
    html = http_get(SITE + "/", timeout=30).decode("latin-1", "replace")
    for tag in re.findall(r"<a\b[^>]*>", html, re.I):
        if "download" in tag.lower():
            m = re.search(r'href="([^"]+)"', tag, re.I)
            if m and m.group(1).startswith("http"):
                return m.group(1)
    for href in re.findall(r'href="([^"]+)"', html, re.I):
        low = href.lower()
        if any(k in low for k in ("pixeldrain.com/u/", ".zip", ".exe", ".7z",
                                  "gofile.io/d/", "github.com/", "dropbox.com/",
                                  "mega.nz/")):
            return href
    raise SystemExit("No Rosemary download was available. Try again later.")


def official_host(link: str) -> bool:
    host = (urllib.parse.urlparse(link).hostname or "").lower()
    return any(host == name or host.endswith("." + name) for name in OFFICIAL_HOSTS)


def storage_file_id(link: str) -> str | None:
    parts = urllib.parse.urlparse(link)
    host = (parts.hostname or "").lower()
    if host != "storage.to" and not host.endswith(".storage.to"):
        return None
    segments = [seg for seg in parts.path.split("/") if seg]
    if not segments or segments[0] == "c":
        return None
    candidate = segments[0]
    return candidate if re.fullmatch(r"[A-Za-z0-9_-]{6,40}", candidate) else None


def mint_proof(html: str) -> str:
    # React Router serializes the loader payload with escaped JSON strings.
    for pattern in (r'\\"mint_proof\\",\\"([^"\\]+)\\"',
                    r'"mint_proof"\s*:\s*"([^"]+)"',
                    r'"mint_proof"\s*,\s*"([^"\\]+)"'):
        found = re.search(pattern, html)
        if found:
            return found.group(1)
    return ""


def resolve_storage(link: str) -> str:
    fid = storage_file_id(link)
    if not fid:
        raise FetchError(f"not a storage.to file link: {link}")
    page = f"https://storage.to/{fid}"
    html = http_get(page, timeout=45, attempts=3).decode("utf-8", "replace")
    proof = mint_proof(html)
    if not proof:
        raise FetchError("storage.to page did not contain a download proof")
    try:
        raw = http_get(page + "/download", timeout=45, attempts=1, headers={
            "Accept": "application/json",
            "x-mint-proof": proof,
            # The browser sends a Turnstile token here; when the widget is
            # unavailable it falls back to this header. No browser needed.
            "x-challenge-fallback": "1",
        })
        payload = json.loads(raw)
    except (FetchError, ValueError) as exc:
        raise FetchError("storage.to verification failed; retry the update") from exc
    url = payload.get("url") if isinstance(payload, dict) else None
    if not url:
        code = (payload.get("error") or {}).get("code") if isinstance(payload, dict) else None
        raise FetchError(f"storage.to did not return a download url ({code or 'no url'})")
    detail(f"storage.to proof accepted: {page} -> {urlparse_host(url)}")
    return url


def urlparse_host(url: str) -> str:
    return urllib.parse.urlparse(url).hostname or "?"


def gofile_file_id(link: str) -> str | None:
    parts = urllib.parse.urlparse(link)
    host = (parts.hostname or "").lower()
    if host != "gofile.io" and not host.endswith(".gofile.io"):
        return None
    segments = [seg for seg in parts.path.split("/") if seg]
    code = ""
    if len(segments) >= 2 and segments[0] == "d":
        code = segments[1]
    elif segments and re.fullmatch(r"[A-Za-z0-9_-]{6,40}", segments[0]):
        code = segments[0]
    if not code:
        query = urllib.parse.parse_qs(parts.query)
        code = (query.get("c") or [""])[0]
    return code if re.fullmatch(r"[A-Za-z0-9_-]{6,40}", code) else None


_OBF_B64 = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789+/="


def _obf_unescape(lit: str) -> str:
    return re.sub(r"\\x([0-9a-fA-F]{2})", lambda m: chr(int(m.group(1), 16)), lit)


def _obf_b64(text: str) -> str:
    out = bytearray()
    bc = 0
    bs = 0
    for ch in text:
        idx = _OBF_B64.find(ch)
        if idx < 0:
            continue
        if bc % 4:
            bs = bs * 64 + idx
        else:
            bs = idx
        old = bc
        bc += 1
        if old % 4:
            out.append((bs >> (-2 * bc & 6)) & 0xFF)
    try:
        return out.decode("utf-8")
    except UnicodeDecodeError:
        return out.decode("latin-1")


def _obf_rc4(data: str, key: str) -> str:
    s = list(range(256))
    j = 0
    klen = len(key)
    for i in range(256):
        j = (j + s[i] + ord(key[i % klen])) % 256
        s[i], s[j] = s[j], s[i]
    i = j = 0
    out = []
    for ch in data:
        i = (i + 1) % 256
        j = (j + s[i]) % 256
        s[i], s[j] = s[j], s[i]
        out.append(chr(ord(ch) ^ s[(s[i] + s[j]) % 256]))
    return "".join(out)


def extract_wt_secret(js: str) -> str:
    """Recover the rotating signing secret from gofile's wt.obf.js."""
    match = re.search(r"=\[(.*?)\];", js, re.S)
    if not match:
        return ""
    items = [_obf_unescape(x) for x in re.findall(
        r"'((?:\\x[0-9a-fA-F]{2})*)'", match.group(1))]
    keys = {_obf_unescape(x) for x in re.findall(
        r"'((?:\\x[0-9a-fA-F]{2}){2,8})'", js)}
    keys = [k for k in keys if 2 <= len(k) <= 8]
    decoded = [_obf_b64(item) for item in items]
    found: list[str] = []
    for data in decoded:
        for key in keys:
            candidate = _obf_rc4(data, key)
            if re.fullmatch(r"[0-9a-f]{12,64}", candidate) and len(candidate) % 2 == 0:
                if candidate not in found:
                    found.append(candidate)
    if not found:
        return ""
    found.sort(key=lambda s: (len(s) != 14, -len(s)))
    return found[0]


def gofile_website_token(token: str, secret: str) -> str:
    bucket = int(time.time() // 14400)
    message = f"{UA}::{GOFILE_LANG}::{token}::{bucket}::{secret}"
    return hashlib.sha256(message.encode("utf-8")).hexdigest()


def pick_gofile_package(node: dict) -> dict:
    if node.get("type") == "file":
        return node
    children = node.get("children") or {}
    if isinstance(children, dict):
        children = list(children.values())
    files = [c for c in children if isinstance(c, dict) and c.get("type") == "file"]
    for entry in files:
        if entry.get("link") and "rosemary" in str(entry.get("name", "")).lower():
            return entry
    for entry in files:
        name = str(entry.get("name", "")).lower()
        if entry.get("link") and name.endswith((".zip", ".exe", ".7z")):
            return entry
    raise FetchError("gofile link does not contain a Rosemary package")


def resolve_gofile(link: str) -> str:
    code = gofile_file_id(link)
    if not code:
        raise FetchError(f"not a gofile content link: {link}")
    base_headers = {"Origin": "https://gofile.io", "Referer": "https://gofile.io/"}
    try:
        raw = http_get(GOFILE_API + "/accounts", timeout=30, method="POST",
                       headers=base_headers)
        token = (json.loads(raw).get("data") or {}).get("token")
    except (FetchError, ValueError) as exc:
        raise FetchError("gofile guest session failed; retry the update") from exc
    if not token:
        raise FetchError("gofile did not issue a guest token")
    secret = extract_wt_secret(http_get(GOFILE_WT_JS, timeout=30).decode("utf-8", "replace"))
    if not secret:
        raise FetchError("gofile website token generator could not be read")
    query = urllib.parse.urlencode({
        "page": "1",
        "pageSize": "1000",
        "sortField": "name",
        "sortDirection": "1",
    })
    api_headers = dict(base_headers)
    api_headers.update({
        "Authorization": f"Bearer {token}",
        "X-Website-Token": gofile_website_token(token, secret),
        "X-BL": GOFILE_LANG,
    })
    try:
        payload = json.loads(http_get(
            f"{GOFILE_API}/contents/{urllib.parse.quote(code)}?{query}",
            timeout=45, headers=api_headers))
    except (FetchError, ValueError) as exc:
        raise FetchError("gofile content lookup failed; retry the update") from exc
    if not isinstance(payload, dict) or payload.get("status") != "ok":
        status = payload.get("status") if isinstance(payload, dict) else "bad response"
        raise FetchError(f"gofile content lookup rejected ({status})")
    data = payload.get("data") or {}
    if not data.get("canAccess"):
        raise FetchError("gofile link is not accessible")
    entry = pick_gofile_package(data)
    url = entry.get("link")
    if not url:
        raise FetchError("gofile did not return a download link")
    _DOWNLOAD_HEADERS.clear()
    _DOWNLOAD_HEADERS.update({
        "Cookie": f"accountToken={token}",
        "Referer": "https://gofile.io/",
    })
    detail(f"gofile link accepted: {link} -> {urlparse_host(url)}")
    return url


def resolve_download(link: str) -> str:
    _DOWNLOAD_HEADERS.clear()
    m = re.search(r"pixeldrain\.com/u/([\w-]+)", link)
    if m:
        return f"https://pixeldrain.com/api/file/{m.group(1)}"
    if "pixeldrain.com/api/file/" in link:
        return link
    if storage_file_id(link):
        return resolve_storage(link)
    if gofile_file_id(link):
        return resolve_gofile(link)
    return link


def extract_package(blob: bytes, work: Path, label: str) -> tuple[Path, bytes]:
    if blob[:2] == b"PK":
        with zipfile.ZipFile(io.BytesIO(blob)) as z:
            name = next((n for n in z.namelist()
                         if n.lower().endswith(".exe") and "rosemary" in n.lower()),
                        None)
            if name is None:
                raise SystemExit("The Rosemary download was incomplete. Try again.")
            data = z.read(name)
    elif blob[:2] == b"MZ":
        data = blob
    else:
        raise SystemExit("The Rosemary download was not usable. Try again.")
    path = work / "Rosemary.exe"
    path.write_bytes(data)
    return path, data


def fetch_package(work: Path, explicit: str | None) -> tuple[Path, bytes, str]:
    if explicit:
        if Path(explicit).exists():
            blob = Path(explicit).read_bytes()
            label = Path(explicit).name
        else:
            blob = http_get(explicit)
            label = explicit
        path, data = extract_package(blob, work, label)
        return path, data, label
    link = download_link()
    if not official_host(link):
        detail(f"unexpected distribution host: {link}")
        notify("A new Rosemary release channel was detected.\n\n"
               "Please update OpenSploit before continuing.")
        raise SystemExit(3)
    direct = resolve_download(link)
    detail(f"download link: {link} -> {direct}")
    blob = http_get(direct, headers=download_headers() or None)
    path, data = extract_package(blob, work, "rosemary.wtf")
    return path, data, "rosemary.wtf"


def module_url_from_exe(exe: bytes) -> str | None:
    text = exe.decode("latin-1", "ignore")
    m = re.search(r"https://github\.com/[\w./%+-]+/module\.dll", text)
    if m:
        return m.group(0)
    m = re.search(r"https://[\w./%+-]+/module\.dll", text)
    return m.group(0) if m else None


def profile_module(path: Path) -> dict:
    from opensploit.core.pe import PE

    data = path.read_bytes()
    pe = PE(path)
    text = next((s for s in pe.sections if s.name == ".text"), None)
    if text is None:
        raise SystemExit("module: no .text section")
    code = data[text.rawptr:text.rawptr + text.rawsize]
    magic_off = code.find(KNOWN_MAGIC)
    magic_found = magic_off >= 0
    max_payload = KNOWN_MMAX
    if magic_found:
        window = code[max(0, magic_off - 64):magic_off + 64]
        for cand in (0x800000, 0x400000, 0x1000000):
            if struct.pack("<I", cand - 1) in window:
                max_payload = cand
                break
    imports = {f for i in pe.imports() for f in i["functions"]}

    def has(name: str) -> bool:
        return any(f.endswith(name) for f in imports)

    guard = PIPE_GUARD_PATTERN.search(code)
    guard_off = guard.start() + 2 if guard else None

    return {
        "module_sha256": sha256(data),
        "module_size": len(data),
        "magic": KNOWN_MAGIC.decode(),
        "magic_hex": hex(struct.unpack("<I", KNOWN_MAGIC)[0]),
        "magic_offset": hex(text.vaddr + magic_off) if magic_found else None,
        "max_payload": max_payload,
        "pipe_prefix": PIPE_PREFIX,
        "pipe_guard_offset": hex(text.vaddr + guard_off) if guard_off is not None else None,
        "has_pipe_server": has("DisconnectNamedPipe"),
        "arch": "x64" if pe.machine == 0x8664 else hex(pe.machine),
        "image_base": hex(pe.image_base),
    }


def write_profile(profile: dict) -> None:
    body = pprint.pformat(profile, indent=2, sort_dicts=False, width=100)
    PROFILE_PY.write_text(
        '"""Auto-generated by tools/update_engine.py - do not edit by hand."""\n\n'
        f"PROFILE = {body}\n",
        encoding="utf-8",
    )
    detail(f"profile -> {PROFILE_PY}")


def bump_version() -> str:
    # src/opensploit/__init__.py is the version source (hatch reads it);
    # pyproject.toml only carries a static version on older installs.
    vt = VERSION_PY.read_text(encoding="utf-8")
    vm = re.search(r'(__version__\s*=\s*")(\d+)\.(\d+)\.(\d+)(")', vt)
    if not vm:
        raise SystemExit("__init__.py: version not found")
    major, minor, patch = (int(x) for x in vm.groups()[1:4])
    new = f"{major}.{minor}.{patch + 1}"
    VERSION_PY.write_text(vt[:vm.start(2)] + new + vt[vm.end(4):], encoding="utf-8")

    text = PYPROJECT.read_text(encoding="utf-8")
    pm = re.search(r'^version\s*=\s*"\d+\.\d+\.\d+"', text, re.M)
    if pm:
        PYPROJECT.write_text(
            text.replace(pm.group(0), f'version = "{new}"', 1), encoding="utf-8")
    log(f"opensploit version -> {new}")
    return new


def rebuild() -> bool:
    script = ROOT / "tools" / "build_pyapp.ps1"
    if not script.exists():
        warn("build_pyapp.ps1 missing")
        return False
    log("rebuilding exe (PyApp) ...")
    proc = subprocess.run(["powershell", "-ExecutionPolicy", "Bypass", "-File", str(script)],
                          cwd=str(ROOT))
    if proc.returncode != 0:
        warn(f"build exited with {proc.returncode}")
        return False
    exe = ROOT / "opensploit.exe"
    if exe.exists():
        log(f"built {exe.name} ({exe.stat().st_size / 1e6:.1f} MB)")
        return True
    return False


def main() -> int:
    ap = argparse.ArgumentParser(description="Update Rosemary internals + rebuild OpenSploit")
    ap.add_argument("--url", default=None, help="explicit package or direct URL (skips the site)")
    ap.add_argument("--module-url", default=None, help="override module.dll URL")
    ap.add_argument("--no-build", action="store_true", help="skip the exe rebuild")
    ap.add_argument("--force", action="store_true",
                    help="continue even if the magic cannot be found")
    args = ap.parse_args()

    VENDOR_DIR.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix="rosemary-"))

    meta = rosemary_endpoint()
    if meta:
        detail(f"site metadata: {meta}")
        log(f"rosemary {meta.get('RosemaryVersion') or '?'} detected")

    log("fetching package")
    exe, exe_bytes, label = fetch_package(work, args.url)
    built = time.strftime("%Y-%m-%d %H:%M", time.gmtime(pe_timestamp(exe_bytes))) \
        if pe_timestamp(exe_bytes) else "?"
    detail(f"package: {len(exe_bytes):,} bytes · build {built} · sha256 {sha256(exe_bytes)}")
    shutil.copy2(exe, VENDOR_DIR / "Rosemary.exe")

    module_url = args.module_url or module_url_from_exe(exe_bytes)
    if not module_url:
        raise SystemExit("This Rosemary release is newer than OpenSploit supports.")
    detail(f"module url: {module_url}")

    log("downloading module.dll")
    module = http_get(module_url)
    module_path = VENDOR_DIR / "module.dll"
    module_path.write_bytes(module)
    detail(f"module: {len(module):,} bytes")

    profile = profile_module(module_path)
    profile.update({
        "engine": "rosemary",
        "module_url": module_url,
        "package_source": label,
        "package_sha256": sha256(exe_bytes),
        "package_timestamp": pe_timestamp(exe_bytes),
        "rosemary_version": meta.get("RosemaryVersion"),
        "roblox_version": meta.get("roblox_version"),
        "luau_version": meta.get("luau"),
        "ui_version": meta.get("UIversion"),
        "generated_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    })

    if not profile["magic_offset"]:
        detail("protocol marker missing from the module")
        if not args.force:
            notify("This Rosemary release is newer than OpenSploit supports.\n\n"
                   "Please update OpenSploit before continuing.")
            return 2
    if not profile["has_pipe_server"]:
        detail("module does not expose the expected transport imports")

    write_profile(profile)
    (VENDOR_DIR / "profile.json").write_text(json.dumps(profile, indent=2), encoding="utf-8")

    version = bump_version()
    if not args.no_build and not rebuild():
        return 1

    print()
    detail(f"done · OpenSploit {version} · module {profile['module_sha256']}")
    log(f"OpenSploit {version} ready")
    return 0


if __name__ == "__main__":
    try:
        code = main()
    except SystemExit:
        raise
    except Exception:
        detail(traceback.format_exc())
        notify("The update could not be completed.\n\n"
               "Check your connection and try again.")
        code = 1
    raise SystemExit(code)

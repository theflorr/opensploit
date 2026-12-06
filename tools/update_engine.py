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

OFFICIAL_HOSTS = ("pixeldrain.com", "storage.to")
SITE = "https://rosemary.wtf"
ENDPOINT = SITE + "/endpoint.json"

VENDOR_DIR = ROOT / "re" / "vendors" / "rosemary_auto"
PROFILE_PY = SRC / "opensploit" / "core" / "rosemary_profile.py"
PYPROJECT = ROOT / "pyproject.toml"
VERSION_PY = SRC / "opensploit" / "__init__.py"

KNOWN_MAGIC = b"YMSR"
KNOWN_MMAX = 0x800000
PIPE_PREFIX = "rosemary-"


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


def http_get(url: str, timeout: int = 300, attempts: int = 3,
             headers: dict | None = None) -> bytes:
    last: Exception | None = None
    merged = {"User-Agent": UA}
    merged.update(headers or {})
    for i in range(attempts):
        try:
            req = urllib.request.Request(url, headers=merged)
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
                                  "github.com/", "dropbox.com/", "mega.nz/")):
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


def resolve_download(link: str) -> str:
    m = re.search(r"pixeldrain\.com/u/([\w-]+)", link)
    if m:
        return f"https://pixeldrain.com/api/file/{m.group(1)}"
    if "pixeldrain.com/api/file/" in link:
        return link
    if storage_file_id(link):
        return resolve_storage(link)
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
    blob = http_get(direct)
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

    return {
        "module_sha256": sha256(data),
        "module_size": len(data),
        "magic": KNOWN_MAGIC.decode(),
        "magic_hex": hex(struct.unpack("<I", KNOWN_MAGIC)[0]),
        "magic_offset": hex(text.vaddr + magic_off) if magic_found else None,
        "max_payload": max_payload,
        "pipe_prefix": PIPE_PREFIX,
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

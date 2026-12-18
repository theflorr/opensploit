from __future__ import annotations

import importlib.util
import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location(
    "update_engine", ROOT / "tools" / "update_engine.py")
update_engine = importlib.util.module_from_spec(spec)
spec.loader.exec_module(update_engine)

CALLS: list[tuple[str, dict | None]] = []
PROOF = "1796515885.0d72f9d0b86a18cfe79161f8cbbec6d81f47242d27b265bdbbc6a08a55e34691"
DIRECT = "https://cdn.storagetobox.com/file?expires=1&sig=abc"


def fake_get(url: str, timeout: int = 300, attempts: int = 3,
             headers: dict | None = None) -> bytes:
    CALLS.append((url, headers))
    if url == "https://storage.to/XB6TDrXCd":
        # React Router stream data uses escaped JSON keys and values.
        html = '\\"mint_proof\\",\\"' + PROOF + '\\"'
        return html.encode()
    if url == "https://storage.to/XB6TDrXCd/download":
        return json.dumps({"url": DIRECT, "downloads": 1}).encode()
    raise AssertionError(f"unexpected request: {url}")


def check(label: str, ok: bool, detail: str = "") -> int:
    print(f"{'PASS' if ok else 'FAIL'}  {label}" + (f"  ({detail})" if detail else ""))
    return 0 if ok else 1


def main() -> int:
    failures = 0
    update_engine.http_get = fake_get

    failures += check("pixeldrain host accepted",
                      update_engine.official_host("https://pixeldrain.com/u/abc123"))
    failures += check("storage.to host accepted",
                      update_engine.official_host("https://storage.to/XB6TDrXCd"))
    failures += check("unknown host rejected",
                      not update_engine.official_host("https://evil.example/XB6TDrXCd"))

    failures += check("legacy link still resolves",
                      update_engine.resolve_download(
                          "https://pixeldrain.com/u/abc123")
                      == "https://pixeldrain.com/api/file/abc123")

    CALLS.clear()
    resolved = update_engine.resolve_download("https://storage.to/XB6TDrXCd")
    failures += check("storage link resolves to cdn url", resolved == DIRECT, resolved)
    hdrs = CALLS[1][1] or {}
    failures += check("download proof sent",
                      hdrs.get("x-mint-proof") == PROOF, str(hdrs.get("x-mint-proof")))
    failures += check("challenge fallback sent",
                      hdrs.get("x-challenge-fallback") == "1", str(hdrs))
    failures += check("json response requested",
                      hdrs.get("Accept") == "application/json", str(hdrs.get("Accept")))

    failures += check("gofile host accepted",
                      update_engine.official_host("https://gofile.io/d/4vnIlhNy"))
    failures += check("gofile id parsed",
                      update_engine.gofile_file_id("https://gofile.io/d/4vnIlhNy")
                      == "4vnIlhNy")

    gofile_direct = "https://file-na-phx-1.gofile.io/download/web/abc/Rosemary.zip"

    def fake_gofile(url: str, timeout: int = 300, attempts: int = 3,
                    headers: dict | None = None, method: str = "GET",
                    data: bytes | None = None) -> bytes:
        CALLS.append((url, headers))
        if url == update_engine.GOFILE_API + "/accounts":
            return json.dumps({"status": "ok", "data": {"token": "GUESTTOKEN"}}).encode()
        if url == update_engine.GOFILE_WT_JS:
            return b""
        if url.startswith(update_engine.GOFILE_API + "/contents/4vnIlhNy?"):
            return json.dumps({"status": "ok", "data": {
                "type": "file", "name": "Rosemary.zip", "canAccess": True,
                "link": gofile_direct}}).encode()
        raise AssertionError(f"unexpected request: {url}")

    fake_storage = update_engine.http_get
    fake_secret = update_engine.extract_wt_secret
    update_engine.http_get = fake_gofile
    update_engine.extract_wt_secret = lambda js: "abc123def456"
    CALLS.clear()
    resolved = update_engine.resolve_download("https://gofile.io/d/4vnIlhNy")
    failures += check("gofile link resolves to direct url",
                      resolved == gofile_direct, resolved)
    content_headers = CALLS[2][1] or {}
    failures += check("gofile bearer sent",
                      content_headers.get("Authorization") == "Bearer GUESTTOKEN")
    wt_header = content_headers.get("X-Website-Token", "")
    failures += check("gofile website token sent",
                      len(wt_header) == 64 and all(c in "0123456789abcdef" for c in wt_header),
                      wt_header)
    dl_headers = update_engine.download_headers()
    failures += check("gofile download cookie retained",
                      dl_headers.get("Cookie") == "accountToken=GUESTTOKEN",
                      str(dl_headers))
    update_engine.http_get = fake_storage
    update_engine.extract_wt_secret = fake_secret

    temp = Path(tempfile.mkdtemp(prefix="osp-channel-"))
    version_file = temp / "__init__.py"
    version_file.write_text('__version__ = "0.3.0"\nAPP_NAME = "OpenSploit"\n',
                            encoding="utf-8")
    pyproject = temp / "pyproject.toml"
    pyproject.write_text('[project]\nname = "opensploit"\ndynamic = ["version"]\n',
                         encoding="utf-8")
    update_engine.VERSION_PY = version_file
    update_engine.PYPROJECT = pyproject
    new_version = update_engine.bump_version()
    failures += check("dynamic version bumped", new_version == "0.3.1", new_version)
    failures += check("version source rewritten",
                      '__version__ = "0.3.1"' in version_file.read_text(encoding="utf-8"))
    failures += check("dynamic pyproject untouched",
                      "dynamic" in pyproject.read_text(encoding="utf-8"))

    print()
    print("all checks passed" if failures == 0 else f"{failures} failed")
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    sys.exit(main())

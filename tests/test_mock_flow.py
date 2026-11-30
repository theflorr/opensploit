from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from opensploit.core.bridge import Bridge
from opensploit.core.session import Session
from opensploit.core.updater import Internals, Updater
from opensploit.mock import MockBridge

PROFILE = {
    "schema": 1,
    "version": "test",
    "source_domain": "mock",
    "core": {
        "file": "SolaraV3.dll",
        "sha256": "0" * 64,
        "image_base": 0x180000000,
        "arch": "x64",
        "exports": {},
        "bridge": {
            "bind_ip": "127.0.0.1",
            "routes": ["/client_manager", "/execute_script", "/request", "/state"],
            "json_keys": ["client_id", "script", "state"],
            "auth": {"candidates": [
                {"type": "none"},
                {"type": "header", "name": "Authorization", "value": "Bearer {guid}"},
            ]},
        },
    },
    "luau": {"flags": [], "builtins": ["getgenv", "writefile"]},
}


def check(label: str, ok: bool, detail: str = "") -> int:
    print(f"{'PASS' if ok else 'FAIL'}  {label}" + (f"  ({detail})" if detail else ""))
    return 0 if ok else 1


def test_auth_and_execute() -> int:
    mock = MockBridge()
    mock.start()
    failures = 0
    try:
        tmp = Path(tempfile.mkdtemp()) / "test"
        tmp.mkdir(parents=True)
        item = Internals(tmp, PROFILE)

        session = Session(item, bridge_url=mock.url)
        session.boot()
        failures += check("bridge boots with our guid", session.ready)
        picked = session.bridge.auth if session.bridge else None
        failures += check("auth negotiated", picked is not None, str(picked))
        failures += check("client list parsed", len(session.clients) == 1,
                          json.dumps(session.clients))
        failures += check("prefers in_game client",
                          (session.pick_client() or {}).get("state") == "in_game")

        ok, message = session.execute("print('hi')")
        failures += check("execute accepted", ok, message)
        failures += check("script reached the bridge",
                          mock.last_script == "print('hi')", repr(mock.last_script))

        bare = Bridge("127.0.0.1", mock.port, "")
        status, _ = bare.call("GET", "/state")
        failures += check("unauthenticated request gets 401", status == 401, str(status))
    finally:
        mock.stop()
    return failures


def test_seed() -> int:
    failures = 0
    src = ROOT / "solara_executor" / "dist"
    if not src.is_dir():
        return check("seed skipped (no local dist)", True)

    with tempfile.TemporaryDirectory() as td:
        updater = Updater(Path(td) / "internals")
        versions = [p for p in src.iterdir()
                    if (p / "solara_profile.json").exists() and (p / "SolaraV3.dll").exists()]
        if not versions:
            return check("seed skipped (dist has no profile)", True)
        seeded = updater.seed()
        failures += check("seed imports local extraction", seeded is not None,
                          seeded.version if seeded else "")
        if seeded:
            failures += check("seeded core exists", seeded.core.exists())
            failures += check("seeded profile has routes", len(seeded.routes) >= 4,
                              " ".join(seeded.routes))
            failures += check("seeded profile has builtins", len(seeded.builtins) > 10,
                              str(len(seeded.builtins)))
            failures += check("seeded core verifies", updater.verify(seeded))
            failures += check("cached() finds it", updater.cached() is not None)
    return failures


def main() -> int:
    failures = test_auth_and_execute() + test_seed()
    print()
    print("all checks passed" if failures == 0 else f"{failures} check(s) failed")
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())

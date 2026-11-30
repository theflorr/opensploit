from __future__ import annotations

import json
import os
import shutil
import time
from pathlib import Path

from . import config
from .profiler import (FeedError, download, extract, resolve_manifest,
                       scan_api, sha256_file)


class Internals:

    def __init__(self, root: Path, profile: dict):
        self.root = Path(root)
        self.profile = profile
        self.version = str(profile.get("version", "?"))
        self.core = self.root / profile.get("core", {}).get("file", "SolaraV3.dll")

    @property
    def routes(self) -> list[str]:
        return list(self.profile.get("core", {}).get("bridge", {}).get("routes", []))

    @property
    def keys(self) -> list[str]:
        return list(self.profile.get("core", {}).get("bridge", {}).get("json_keys", []))

    @property
    def builtins(self) -> list[str]:
        return list(self.profile.get("luau", {}).get("builtins", []))

    @property
    def api_strings(self) -> list[str]:
        return list(self.profile.get("api_strings", []))

    @property
    def auth_candidates(self) -> list[dict]:
        b = self.profile.get("core", {}).get("bridge", {})
        found = list(b.get("auth", {}).get("candidates") or [])
        from .profiler import AUTH_CANDIDATES as defaults
        seen = {(c.get("type"), c.get("name"), c.get("value")) for c in found}
        for cand in defaults:
            key = (cand.get("type"), cand.get("name"), cand.get("value"))
            if key not in seen:
                found.append(cand)
                seen.add(key)
        return found

    @property
    def bind_ip(self) -> str:
        return self.profile.get("core", {}).get("bridge", {}).get("bind_ip", "127.0.0.1")

    def valid(self) -> bool:
        return self.core.exists() and self.core.stat().st_size > 0

    def __repr__(self):
        return f"<Internals {self.version} {self.core}>"


class Updater:
    def __init__(self, root_dir: Path | None = None):
        self.dir = Path(root_dir) if root_dir else config.internals_dir()
        self.dir.mkdir(parents=True, exist_ok=True)

    def local(self) -> list[Internals]:
        found = []
        for entry in sorted(self.dir.iterdir()):
            if not entry.is_dir() or entry.name.endswith(".part"):
                continue
            profile_path = entry / "profile.json"
            if not profile_path.exists():
                continue
            try:
                profile = json.loads(profile_path.read_text(encoding="utf-8"))
                item = Internals(entry, profile)
            except Exception:
                continue
            if item.valid():
                found.append(item)
        found.sort(key=lambda i: (i.root / "profile.json").stat().st_mtime)
        return found

    def cached(self) -> Internals | None:
        items = self.local()
        return items[-1] if items else None

    def verify(self, item: Internals) -> bool:
        want = item.profile.get("core", {}).get("sha256")
        if not want:
            return item.valid()
        try:
            return sha256_file(item.core) == want
        except OSError:
            return False

    def reset(self) -> None:
        for entry in list(self.dir.iterdir()):
            if entry.is_dir():
                shutil.rmtree(entry, ignore_errors=True)

    def seed(self) -> Internals | None:
        for base in config.seed_dirs():
            folders = sorted(base.iterdir(), key=lambda p: p.name, reverse=True) \
                if base.is_dir() else []
            for folder in folders:
                if not folder.is_dir():
                    continue
                profile_src = folder / "solara_profile.json"
                core_src = folder / "SolaraV3.dll"
                if not (profile_src.exists() and core_src.exists()):
                    continue
                try:
                    profile = json.loads(profile_src.read_text(encoding="utf-8"))
                except Exception:
                    continue
                version = str(profile.get("version") or folder.name)
                dest = self.dir / version
                if dest.exists():
                    continue
                dest.mkdir(parents=True, exist_ok=True)
                shutil.copy2(core_src, dest / "SolaraV3.dll")
                shutil.copy2(profile_src, dest / "profile.json")
                if "api_strings" not in profile:
                    try:
                        profile["api_strings"] = scan_api(dest / "SolaraV3.dll")
                        (dest / "profile.json").write_text(
                            json.dumps(profile, indent=2), encoding="utf-8")
                    except Exception:
                        pass
                item = Internals(dest, profile)
                if item.valid():
                    return item
                shutil.rmtree(dest, ignore_errors=True)
        return None

    def check_and_update(self, emit, force: bool = False, cancel=None) -> Internals | None:
        emit("checking")
        try:
            domain, manifest, raw = resolve_manifest()
        except FeedError as exc:
            emit("error", message=str(exc), local=self.cached())
            return self.cached()

        def stopped() -> bool:
            return bool(cancel is not None and cancel.is_set())

        version = str(manifest["version"])
        emit("manifest", version=version, domain=domain,
             files=len(manifest.get("files", [])))

        existing = next((i for i in self.local() if i.version == version), None)
        if existing and not force and self.verify(existing):
            emit("up_to_date", version=version, domain=domain)
            return existing

        stage = self.dir / f"{version}.part"
        if force or not stage.exists():
            shutil.rmtree(stage, ignore_errors=True)
            stage.mkdir(parents=True, exist_ok=True)
        (stage / "manifest.json").write_bytes(raw)

        entries = manifest.get("files", [])
        total = sum(int(e.get("size", 0)) for e in entries) or 1
        done = 0
        lock = {"version": version, "source_domain": domain,
                "fetched_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                "files": {}}

        for entry in entries:
            if stopped():
                emit("error", message="update cancelled", local=self.cached())
                return self.cached()
            name = entry["name"]
            dest = stage / name
            if dest.exists() and dest.stat().st_size == entry["size"] and \
                    sha256_file(dest) == entry["hash"]:
                done += entry["size"]
                lock["files"][name] = {"sha256": entry["hash"], "size": entry["size"]}
                emit("progress", name=name, pct=done * 100.0 / total,
                     cached=True)
                continue

            emit("progress", name=name, pct=done * 100.0 / total, cached=False)

            def on_bytes(n, _name=name):
                nonlocal done
                done += n
                emit("progress", name=_name, pct=done * 100.0 / total,
                     cached=False)

            download(domain, entry, dest, on_bytes=on_bytes)
            lock["files"][name] = {"sha256": entry["hash"], "size": entry["size"]}

        (stage / "LOCK.json").write_text(json.dumps(lock, indent=2), encoding="utf-8")

        if stopped():
            emit("error", message="update cancelled", local=self.cached())
            return self.cached()

        core = stage / "SolaraV3.dll"
        if not core.exists():
            raise FeedError("feed did not contain SolaraV3.dll")

        emit("profiling", version=version)
        profile = extract(core, version, domain, lock)
        (stage / "profile.json").write_text(json.dumps(profile, indent=2), encoding="utf-8")

        final = self.dir / version
        if final.exists():
            try:
                shutil.rmtree(final)
            except OSError:
                aside = self.dir / f"{version}.old-{int(time.time())}"
                try:
                    os.replace(final, aside)
                except OSError:
                    pass
        os.replace(stage, final)

        item = Internals(final, profile)
        emit("ready", version=version, domain=domain, internals=item)
        return item

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from opensploit.core import config, workspace

TEMP = Path(tempfile.mkdtemp(prefix="osp-workspace-"))
config.data_dir = lambda: TEMP


def check(name, fn):
    try:
        fn()
        print(f"  ok   {name}")
        return True
    except AssertionError as exc:
        print(f"  FAIL {name}: {exc}")
        return False


def layout():
    base = workspace.ensure()
    assert base == TEMP / "workspace", base
    for folder in workspace.FOLDERS:
        assert (base / folder).is_dir(), folder


def roundtrip():
    workspace.write("scripts/fly.luau", "print('fly')")
    data = workspace.read("scripts/fly.luau")
    assert data["text"] == "print('fly')", data
    listing = workspace.list_files("scripts")
    names = [row["name"] for row in listing["entries"]]
    assert "fly.luau" in names, names
    workspace.delete("scripts/fly.luau")
    assert "fly.luau" not in [row["name"] for row in workspace.list_files("scripts")["entries"]]


def sandbox():
    for bad in ("../escape.txt", "scripts/../../x", "/abs.txt", ""):
        try:
            workspace.write(bad, "x")
        except workspace.WorkspaceError:
            continue
        raise AssertionError(f"accepted {bad!r}")


def results_archive():
    path = workspace.store_result({"ok": True, "data": {"n": 1}}, label="tool")
    assert path.is_file(), path
    archived = list((TEMP / "workspace/results").glob("*-tool.json"))
    assert archived, "no timestamped copy"


def state_persists():
    workspace.state_set("last_mode", "exploit")
    assert workspace.state_get("last_mode") == "exploit"
    assert workspace.state_get()["last_mode"] == "exploit"


def info_counts():
    data = workspace.info()
    assert data["root"].endswith("workspace"), data
    assert set(data["counts"]) == set(workspace.FOLDERS), data


def main() -> int:
    print("workspace")
    results = [
        check("layout", layout),
        check("roundtrip", roundtrip),
        check("sandboxed paths", sandbox),
        check("result archive", results_archive),
        check("state persists", state_persists),
        check("info counts", info_counts),
    ]
    print("all checks passed" if all(results) else f"{results.count(False)} failed")
    return 0 if all(results) else 1


if __name__ == "__main__":
    raise SystemExit(main())

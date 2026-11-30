from __future__ import annotations

import sys


def main(argv=None) -> int:
    args = sys.argv[1:] if argv is None else list(argv)
    if "--sidecar" in args:
        from .sidecar import serve
        return serve(mock="--mock" in args)

    from .tui.app import run
    return run()


if __name__ == "__main__":
    raise SystemExit(main())

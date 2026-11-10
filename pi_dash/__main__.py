"""python -m pi_dash"""

from __future__ import annotations

import argparse
import threading
from pathlib import Path

from pi_dash.logger import open_bus, run_log
from pi_dash.web import serve


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Passat driving reports on a Raspberry Pi.")
    parser.add_argument("--log-dir", type=Path, default=Path("logs"))
    parser.add_argument("--csv", type=Path, default=None, help="Show this log instead of the newest file")
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--log", action="store_true", help="Also poll the engine and write a drive CSV")
    parser.add_argument("--interface", default="socketcan", choices=("socketcan", "slcan"))
    parser.add_argument("--channel", default="can0")
    args = parser.parse_args(argv)

    stop = threading.Event()
    if args.log:
        bus = open_bus(args.interface, args.channel)

        def _stop() -> bool:
            return stop.is_set()

        threading.Thread(target=run_log, args=(bus, args.log_dir, _stop), daemon=True).start()
    print(f"Report on http://{args.host}:{args.port}/", flush=True)
    try:
        serve(args.csv, args.log_dir, args.host, args.port)
    except KeyboardInterrupt:
        stop.set()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

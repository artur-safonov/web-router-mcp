from __future__ import annotations

import argparse
import json
import sys
import time

from .config import load_settings
from .stack import ensure_stack

LOG_MAX_BYTES = 1024 * 1024


def main() -> int:
    parser = argparse.ArgumentParser(description="Start Docker and the web-router containers if they are down")
    parser.add_argument("--wait", type=int, default=240, help="seconds to wait for Docker and services")
    args = parser.parse_args()
    s = load_settings()
    report = ensure_stack(s, args.wait, reason="watchdog")
    line = json.dumps({"time": time.strftime("%Y-%m-%d %H:%M:%S"), **report}, ensure_ascii=False)
    if report.get("actions") or not report.get("ok"):
        log_path = s.data_dir / "ensure.log"
        try:
            if log_path.exists() and log_path.stat().st_size > LOG_MAX_BYTES:
                log_path.replace(log_path.with_suffix(".1.log"))
            with log_path.open("a", encoding="utf-8") as f:
                f.write(line + "\n")
        except OSError:
            pass
    if sys.stdout is not None:
        print(line)
    return 0 if report.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())


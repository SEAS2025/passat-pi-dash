"""Local driving-report page. It never needs the internet."""

from __future__ import annotations

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from pi_dash.report import analyze, load_csv


def latest_csv(log_dir: Path) -> Path | None:
    files = sorted(Path(log_dir).glob("drive_*.csv"), key=lambda path: path.stat().st_mtime)
    return files[-1] if files else None


def _mpg(value: float | None) -> str:
    return f"{value:.1f}" if value else "—"


def _page(report: dict, source: str) -> str:
    if report.get("empty"):
        body = "<p>No drive log yet. Start the logger, then refresh.</p>"
    else:
        speed_rows = "".join(
            "<tr><td>{label}</td><td>{minutes:.0f} min</td><td>{miles:.1f} mi</td><td>{liters:.2f} L</td><td>{mpg}</td></tr>".format(
                label=band["label"],
                minutes=band["minutes"],
                miles=band["miles"],
                liters=band["liters"],
                mpg=_mpg(band["mpg"]),
            )
            for band in report["speed_bands"]
        )
        load_rows = "".join(
            "<tr><td>{label}</td><td>{share:.0%}</td><td>{mpg}</td></tr>".format(
                label=band["label"],
                share=band["fuel_share"],
                mpg=_mpg(band["mpg"]),
            )
            for band in report["load_bands"]
        )
        advice = "".join(f"<li>{line}</li>" for line in report["advice"])
        body = f"""
        <p class="mpg">{_mpg(report["mpg"])} <span>mpg</span></p>
        <p class="meta">{report["miles"]:.1f} miles · {report["liters"]:.2f} liters · {report["minutes"]:.0f} minutes · peak {report["peak_mph"]:.0f} mph</p>
        <p class="meta">{report["started"]} to {report["ended"]}</p>
        <h2>What to change</h2>
        <ul>{advice}</ul>
        <h2>By speed</h2>
        <table><tr><th>Speed</th><th>Time</th><th>Distance</th><th>Fuel</th><th>Mpg</th></tr>{speed_rows}</table>
        <h2>By engine load, while moving</h2>
        <table><tr><th>Load</th><th>Share of moving fuel</th><th>Mpg</th></tr>{load_rows}</table>
        """
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Passat drive report</title>
<style>
body {{ margin: 0; background: #121418; color: #e7e9ee; font: 16px/1.45 sans-serif; }}
main {{ max-width: 820px; margin: 0 auto; padding: 28px 18px 48px; }}
h1 {{ font-size: 28px; margin: 0 0 8px; }}
h2 {{ margin: 28px 0 8px; font-size: 18px; }}
.mpg {{ font-size: 64px; font-weight: 700; margin: 18px 0 0; }}
.mpg span {{ font-size: 22px; font-weight: 500; color: #93a0b5; }}
.meta, .src {{ color: #93a0b5; }}
table {{ width: 100%; border-collapse: collapse; }}
th, td {{ text-align: left; padding: 8px 6px; border-bottom: 1px solid #2c3442; }}
th {{ color: #93a0b5; font-weight: 600; }}
</style></head><body><main>
<h1>Passat drive report</h1>
<p class="src">Local log only. {source}</p>
{body}
</main></body></html>"""


def serve(csv_path: Path | None, log_dir: Path, host: str, port: int) -> None:
    class Handler(BaseHTTPRequestHandler):
        def _report(self) -> tuple[dict, str]:
            path = csv_path or latest_csv(log_dir)
            if path is None or not path.is_file():
                return {"empty": True, "advice": ["No drive has been logged yet."]}, "waiting for a log"
            return analyze(load_csv(path)), path.name

        def do_GET(self) -> None:  # noqa: N802
            report, source = self._report()
            if self.path.startswith("/report.json"):
                body = json.dumps(report).encode()
                kind = "application/json"
            else:
                body = _page(report, source).encode()
                kind = "text/html; charset=utf-8"
            self.send_response(200)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, fmt: str, *args) -> None:
            return

    ThreadingHTTPServer((host, port), Handler).serve_forever()

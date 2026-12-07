"""Read-only LAN feed of the weekly calendar for a desk screen; protected by a shared bearer token."""

import argparse
from datetime import timedelta
import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import logging
import os
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from pplan.colors import plan_parent_palette
from pplan.core import Config, Plan, PlanError, Store

DEFAULT_WEEKS, MAX_WEEKS = 6, 12
EVENT_DAYS = 20  # upcoming special events are listed with their titles
MIN_TOKEN_LENGTH = 32


def screen_calendar(plan, weeks=DEFAULT_WEEKS):
    """Whole weeks starting with today's Monday. Day cells carry event colors only; titles go only to the upcoming list."""
    if type(weeks) is not int or not 1 <= weeks <= MAX_WEEKS:
        raise PlanError(f"Choose between 1 and {MAX_WEEKS} weeks.")
    today = plan.today()
    first = today - timedelta(days=today.weekday())
    last = first + timedelta(days=weeks * 7 - 1)
    events = plan.special_events(first, last)
    anchor, children = plan.config.anchor_date, plan.config.children
    upcoming = sorted(({key: e[key] for key in ("start", "end", "title", "color")}
                       for e in plan.special_events(today, today + timedelta(days=EVENT_DAYS - 1))),
                      key=lambda e: (e["start"], e["end"], e["title"]))
    days = []
    for offset in range(weeks * 7):
        day = first + timedelta(days=offset)
        previous = day - timedelta(days=1)
        days.append({"date": day.isoformat(),
                     "before": {c: plan.assignment(c, previous)["parent"] if previous >= anchor else None for c in children},
                     "after": {c: plan.assignment(c, day)["parent"] if day >= anchor else None for c in children},
                     "events": [e["color"] for e in events if e["start"] <= day.isoformat() <= e["end"]]})
    return {"today": today.isoformat(), "timezone": plan.config.timezone, "weeks": weeks,
            "parents": plan.config.parents, "children": children,
            "parent_colors": {p: c["color"] for p, c in plan_parent_palette(plan).items()},
            "handover_confirmed": plan.config.handover_confirmed, "days": days, "upcoming_events": upcoming}


def make_handler(config, database, token):
    expected = token.encode()

    class Handler(BaseHTTPRequestHandler):
        def setup(self):
            super().setup()
            self.connection.settimeout(15)

        def log_message(self, *args):
            pass  # Never log tokens, headers or family data.

        def reply(self, status, body):
            body = json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            url = urlsplit(self.path)
            if url.path == "/health":
                try:
                    store = Store(database, read_only=True)
                    try:
                        Plan(config, store)
                    finally:
                        store.close()
                    self.reply(200, {"status": "ok"})
                except Exception:
                    self.reply(503, {"error": "Calendar unavailable."})
                return
            if url.path != "/screen/calendar":
                self.reply(404, {"error": "Not found."})
                return
            supplied = self.headers.get("Authorization", "")
            supplied = supplied.removeprefix("Bearer ").encode() if supplied.startswith("Bearer ") else b""
            if not hmac.compare_digest(supplied, expected):
                self.reply(401, {"error": "Unauthorized."})
                return
            try:
                query = parse_qs(url.query, strict_parsing=bool(url.query), max_num_fields=4)
                if set(query) - {"weeks"} or len(query.get("weeks", [""])) != 1:
                    raise ValueError()
                weeks = int(query["weeks"][0]) if "weeks" in query else DEFAULT_WEEKS
                store = Store(database, read_only=True)
                try:
                    store.db.execute("BEGIN")
                    data = screen_calendar(Plan(config, store), weeks)
                finally:
                    store.close()
                self.reply(200, data)
            except (PlanError, ValueError):
                self.reply(400, {"error": "Invalid calendar request."})
            except Exception:
                logging.warning("Screen calendar read failed; check NAS storage and configuration.")
                self.reply(503, {"error": "Calendar unavailable. Please try again."})
    return Handler


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", default="/config/config.json")
    parser.add_argument("--database", default="/data/plan.sqlite3")
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=8090)
    args = parser.parse_args()
    token = Path(os.environ["PPLAN_SCREEN_TOKEN_FILE"]).read_text().strip()
    if len(token) < MIN_TOKEN_LENGTH:
        raise SystemExit(f"The screen token must have at least {MIN_TOKEN_LENGTH} characters.")
    ThreadingHTTPServer((args.host, args.port), make_handler(Config.load(args.config), args.database, token)).serve_forever()


if __name__ == "__main__":
    main()

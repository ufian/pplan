from datetime import date
from http.server import ThreadingHTTPServer
import json
from pathlib import Path
import tempfile
import threading
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from pplan.core import Plan, PlanError, Store
from pplan.screen import make_handler, screen_calendar
from tests.test_plan import Fixture

TOKEN = "fixture-screen-token-" + "x" * 16


class ScreenTests(Fixture):
    def test_weeks_start_on_monday_and_follow_the_confirmed_plan(self):
        pending = self.draft()
        data = screen_calendar(self.plan, 3)
        self.assertEqual(data["today"], "2026-11-22")
        self.assertEqual((data["days"][0]["date"], data["days"][-1]["date"]), ("2026-11-16", "2026-12-06"))
        self.assertEqual(len(data["days"]), 21)
        before_plan = data["days"][0]
        self.assertEqual((before_plan["before"], before_plan["after"]), ({"c1": None, "c2": None},) * 2)
        target = next(d for d in data["days"] if d["date"] == "2026-11-23")
        self.assertEqual((target["before"], target["after"]), ({"c1": None, "c2": None}, {"c1": "p1", "c2": "p1"}))
        self.plan.confirm(42, pending["id"])
        target = next(d for d in screen_calendar(self.plan, 3)["days"] if d["date"] == "2026-11-23")
        self.assertEqual(target["after"], {"c1": "p2", "c2": "p1"})

    def test_titles_only_in_the_upcoming_list_and_never_descriptions(self):
        self.plan.add_special(42, date(2026, 11, 23), date(2026, 11, 24), "Private title")
        self.plan.add_special(42, date(2026, 12, 20), date(2026, 12, 20), "Too far")
        data = screen_calendar(self.plan, 2)
        marked = [d["date"] for d in data["days"] if d["events"]]
        self.assertEqual(marked, ["2026-11-23", "2026-11-24"])
        self.assertTrue(data["days"][8]["events"][0].startswith("#"))
        self.assertNotIn("title", json.dumps(data["days"]))
        self.assertEqual(len(data["upcoming_events"]), 1)
        event = data["upcoming_events"][0]
        self.assertEqual((event["start"], event["end"], event["title"]), ("2026-11-23", "2026-11-24", "Private title"))
        self.assertEqual(set(event), {"start", "end", "title", "color"})
        self.assertNotIn("description", json.dumps(data))
        self.assertEqual(set(data["parent_colors"]), {"p1", "p2"})

    def test_invalid_week_counts(self):
        for weeks in (0, 13, -1, "6", None, True):
            with self.subTest(weeks=weeks), self.assertRaises(PlanError):
                screen_calendar(self.plan, weeks)

    def test_http_requires_the_token_and_exposes_nothing_else(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "plan.sqlite3"
            writer = Store(path)
            Plan(self.config, writer, lambda: self.now)
            server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(self.config, path, TOKEN))
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            url = f"http://127.0.0.1:{server.server_port}"

            def get(target, auth=None):
                headers = {} if auth is None else {"Authorization": auth}
                return urlopen(Request(url + target, headers=headers))
            try:
                with get("/health") as response:
                    self.assertEqual((response.status, response.headers["Cache-Control"]), (200, "no-store"))
                for target, auth, expected in (("/screen/calendar", None, 401), ("/screen/calendar", "Bearer wrong", 401),
                                               ("/screen/calendar", TOKEN, 401), ("/screen/calendar", "Basic " + TOKEN, 401),
                                               ("/screen/calendar?weeks=0", "Bearer " + TOKEN, 400),
                                               ("/screen/calendar?weeks=x", "Bearer " + TOKEN, 400),
                                               ("/screen/calendar?weeks=2&weeks=3", "Bearer " + TOKEN, 400),
                                               ("/screen/calendar?month=2026-11", "Bearer " + TOKEN, 400),
                                               ("/config.json", "Bearer " + TOKEN, 404), ("/", None, 404)):
                    with self.subTest(target=target, auth=auth), self.assertRaises(HTTPError) as exc:
                        get(target, auth)
                    self.assertEqual(exc.exception.code, expected)
                    exc.exception.close()
                for target, weeks in (("/screen/calendar", 6), ("/screen/calendar?weeks=2", 2)):
                    with get(target, "Bearer " + TOKEN) as response:
                        body = json.load(response)
                        self.assertEqual((response.status, body["weeks"], len(body["days"])), (200, weeks, weeks * 7))
            finally:
                server.shutdown()
                server.server_close()
                thread.join()
                writer.close()

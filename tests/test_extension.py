"""Offline tests against a local fake Grades.com API. No key, no network, no Ulauncher needed.

    python -m unittest discover -s tests -v
"""
import importlib
import json
import os
import shutil
import sys
import tempfile
import threading
import types
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlparse

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import grades_reviews as gr  # noqa: E402

KEY = "gk_test_not_a_real_key_123"
A = "11111111-1111-4111-8111-111111111111"
B = "22222222-2222-4222-8222-222222222222"
C = "33333333-3333-4333-8333-333333333333"

STATS = {A: {"total": 1234, "average_rating": 4.66}, B: {"total": 10, "average_rating": 3.0},
         C: {"total": 0, "average_rating": None}}
UNANSWERED = {A: 3, B: 0, C: 0}


class Fake(BaseHTTPRequestHandler):
    scenario = "ok"
    seen = []

    def log_message(self, *args):
        pass

    def send(self, status, body, headers=None):
        raw = json.dumps(body).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        url = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(url.query).items()}
        Fake.seen.append((url.path, q, self.headers.get("Authorization"), self.headers.get("User-Agent")))
        sc = Fake.scenario
        if self.headers.get("Authorization") != "Bearer " + KEY or sc == "401":
            return self.send(401, {"title": "Unauthorized", "detail": "bad key"})
        if sc == "429":
            return self.send(429, {"title": "Too Many Requests"}, {"Retry-After": "30"})
        if sc == "500":
            return self.send(500, {"title": "Server Error"})
        if sc == "redirect":
            return self.send(302, {}, {"Location": "http://127.0.0.1:1/elsewhere"})
        if sc == "garbage":
            raw = b"<html>not json</html>"
            self.send_response(200)
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            return self.wfile.write(raw)
        parts = url.path.split("/")
        if url.path == "/api/v1/companies":
            if sc == "empty":
                return self.send(200, {"data": [], "meta": {"has_more": False}})
            if sc == "paged" and not q.get("cursor"):
                return self.send(200, {"data": [{"uuid": A, "name": "Wrenfield Dental", "location_nickname": "Midtown"}],
                                       "meta": {"has_more": True, "next_cursor": "p2"}})
            if sc == "paged":
                return self.send(200, {"data": [{"uuid": B, "name": "Oak Plumbing"}],
                                       "meta": {"has_more": False, "next_cursor": None}})
            data = [{"uuid": A, "name": "Wrenfield Dental", "location_nickname": "Midtown",
                     "address": {"city": "New York"}},
                    {"uuid": B, "name": "Oak\tPlumbing\x07\u202e", "address": {"city": "Austin"}},
                    {"uuid": "../../etc", "name": "Bad id"}]
            if sc == "forbidden":
                data.append({"uuid": C, "name": "Locked Co"})
            return self.send(200, {"data": data, "meta": {"has_more": False}})
        if len(parts) >= 6 and parts[3] == "companies":
            uuid, what = parts[4], parts[5]
            if sc == "forbidden" and uuid == C:
                return self.send(403, {"title": "Forbidden", "detail": "Key lacks reviews:read."})
            if what == "stats":
                return self.send(200, {"data": STATS[uuid]})
            if what == "reviews" and q.get("needs_reply") == "true":
                assert q.get("include_total_quantity") == "true"
                return self.send(200, {"data": [], "meta": {"total": UNANSWERED[uuid]}})
        return self.send(404, {"title": "Not Found"})


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = HTTPServer(("127.0.0.1", 0), Fake)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.base = "http://127.0.0.1:%d/api/v1" % cls.server.server_address[1]

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        self.cache = tempfile.mkdtemp()
        self.env = {k: os.environ.get(k) for k in ("GRADES_API_BASE", "GRADES_CACHE_DIR")}
        os.environ["GRADES_API_BASE"] = self.base
        os.environ["GRADES_CACHE_DIR"] = self.cache
        Fake.scenario = "ok"
        Fake.seen = []

    def tearDown(self):
        for k, v in self.env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        shutil.rmtree(self.cache, ignore_errors=True)

    def run_query(self, text="", key=KEY, **prefs):
        prefs.setdefault("api_key", key)
        return gr.query(text, prefs)


class QueryTest(Base):
    def test_lists_businesses_with_summary(self):
        rows = self.run_query()
        self.assertEqual(len(rows), 3)
        self.assertEqual(rows[0]["name"], "3 reviews need a reply")
        self.assertIn("2 businesses", rows[0]["description"])
        self.assertIn("1,244 reviews in all", rows[0]["description"])
        self.assertEqual(rows[0]["url"], "https://my.grades.com/reviews/needs-reply")
        dental = rows[1]
        self.assertEqual(dental["name"], "Wrenfield Dental (Midtown)")
        self.assertEqual(dental["description"],
                         "\u2605 4.7 from 1,234 reviews \u00b7 3 need a reply \u00b7 New York")
        self.assertEqual(dental["url"], "https://my.grades.com/reviews?company=" + A)
        self.assertEqual(dental["alt_url"], "https://my.grades.com/reviews/needs-reply?company=" + A)

    def test_no_unanswered_alt_enter_opens_all_reviews(self):
        oak = self.run_query()[2]
        self.assertIn("no reviews need a reply", oak["description"])
        self.assertEqual(oak["alt_url"], oak["url"])

    def test_control_and_bidi_characters_removed(self):
        oak = self.run_query()[2]
        self.assertEqual(oak["name"], "Oak Plumbing")

    def test_invalid_uuid_skipped(self):
        names = [r["name"] for r in self.run_query()]
        self.assertNotIn("Bad id", names)
        self.assertFalse(any("etc" in p for p, _, _, _ in Fake.seen))

    def test_filter_by_name_and_city_without_summary(self):
        rows = self.run_query("austin")
        self.assertEqual([r["name"] for r in rows], ["Oak Plumbing"])
        rows = self.run_query("WREN mid")
        self.assertEqual([r["name"] for r in rows], ["Wrenfield Dental (Midtown)"])

    def test_no_match(self):
        rows = self.run_query("zzz")
        self.assertEqual(rows[0]["name"], 'No business matches "zzz"')

    def test_sends_bearer_key_and_user_agent(self):
        self.run_query()
        self.assertTrue(Fake.seen)
        for _, _, auth, agent in Fake.seen:
            self.assertEqual(auth, "Bearer " + KEY)
            self.assertTrue(agent.startswith("ulauncher-grades-reviews/"))

    def test_only_get_requests_to_read_endpoints(self):
        self.run_query()
        paths = sorted(set(p.rsplit("/", 1)[-1] for p, _, _, _ in Fake.seen))
        self.assertEqual(paths, ["companies", "reviews", "stats"])

    def test_missing_key_shows_setup(self):
        rows = self.run_query(key="")
        self.assertEqual(rows[0]["name"], "Add your Grades.com API key")
        self.assertEqual(rows[0]["url"], "https://my.grades.com/connect")
        self.assertEqual(Fake.seen, [])

    def test_key_with_spaces_rejected(self):
        rows = self.run_query(key="gk live x")
        self.assertIn("not valid", rows[0]["name"])
        self.assertEqual(Fake.seen, [])

    def test_preferences_none(self):
        self.assertEqual(gr.query("", None)[0]["name"], "Add your Grades.com API key")

    def test_401(self):
        rows = self.run_query(key="gk_wrong")
        self.assertEqual(len(rows), 1)
        self.assertIn("HTTP 401", rows[0]["name"])
        self.assertEqual(rows[0]["url"], "https://my.grades.com/connect")
        self.assertNotIn("gk_wrong", json.dumps(rows))

    def test_429_shows_retry_after(self):
        Fake.scenario = "429"
        rows = self.run_query()
        self.assertIn("HTTP 429", rows[0]["name"])
        self.assertEqual(rows[0]["description"], "Try again in 30 seconds.")

    def test_500(self):
        Fake.scenario = "500"
        self.assertIn("HTTP 500", self.run_query()[0]["name"])

    def test_redirect_not_followed(self):
        Fake.scenario = "redirect"
        rows = self.run_query()
        self.assertIn("redirect", rows[0]["name"])
        self.assertEqual(len([s for s in Fake.seen]), 1)

    def test_garbage_body(self):
        Fake.scenario = "garbage"
        self.assertIn("could not read", self.run_query()[0]["name"])

    def test_empty_account(self):
        Fake.scenario = "empty"
        self.assertEqual(self.run_query()[0]["name"], "No businesses on this API key yet")

    def test_pagination(self):
        Fake.scenario = "paged"
        names = [r["name"] for r in self.run_query()[1:]]
        self.assertEqual(names, ["Wrenfield Dental (Midtown)", "Oak Plumbing"])

    def test_one_forbidden_business_does_not_hide_others(self):
        Fake.scenario = "forbidden"
        rows = self.run_query()
        locked = [r for r in rows if r["name"] == "Locked Co"][0]
        self.assertIn("Could not load: Key lacks reviews:read.", locked["description"])
        self.assertTrue(any("4.7" in r["description"] for r in rows))
        self.assertIn("3 businesses", rows[0]["description"])

    def test_max_businesses_preference(self):
        rows = self.run_query(max_businesses="1")
        self.assertEqual([r["name"] for r in rows], ["Wrenfield Dental (Midtown)"])
        self.assertEqual(self.run_query(max_businesses="junk")[0]["name"], "3 reviews need a reply")

    def test_network_failure(self):
        os.environ["GRADES_API_BASE"] = "http://127.0.0.1:1/api/v1"
        self.assertEqual(self.run_query()[0]["name"], "Could not reach Grades.com")

    def test_http_base_refused_unless_local(self):
        os.environ["GRADES_API_BASE"] = "http://example.com/api/v1"
        self.assertIn("https", self.run_query()[0]["name"])
        self.assertEqual(Fake.seen, [])


class CacheTest(Base):
    def test_second_query_uses_cache(self):
        self.run_query()
        count = len(Fake.seen)
        self.run_query("oak")
        self.assertEqual(len(Fake.seen), count)

    def test_cache_file_has_no_key(self):
        self.run_query()
        files = os.listdir(self.cache)
        self.assertEqual(len(files), 1)
        self.assertNotIn(KEY, files[0])
        with open(os.path.join(self.cache, files[0]), encoding="utf-8") as handle:
            self.assertNotIn(KEY, handle.read())

    def test_expired_cache_refetches(self):
        self.run_query()
        path = os.path.join(self.cache, os.listdir(self.cache)[0])
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
        data["saved"] -= gr.CACHE_SECONDS + 1
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(data, handle)
        count = len(Fake.seen)
        self.run_query()
        self.assertGreater(len(Fake.seen), count)

    def test_errors_are_not_cached(self):
        Fake.scenario = "500"
        self.run_query()
        self.assertEqual(os.listdir(self.cache), [])


class HelperTest(unittest.TestCase):
    def test_safe_url(self):
        self.assertEqual(gr.safe_url("https://my.grades.com/x"), "https://my.grades.com/x")
        for bad in ("javascript:alert(1)", "http://my.grades.com", "https://u:p@my.grades.com", "https://a b",
                    "https://my.grades.com/\u202e", ""):
            self.assertIsNone(gr.safe_url(bad))
        self.assertIsNone(gr.safe_url("https://evil.example", grades_only=True))

    def test_clean_truncates(self):
        self.assertEqual(gr.clean("a" * 10, 5), "aaaa\u2026")

    def test_formatting(self):
        self.assertEqual(gr.fmt_rating(None), "-")
        self.assertEqual(gr.fmt_rating(4.25), "4.2")
        self.assertEqual(gr.fmt_int("x"), "0")


# ------------------------------------------------- main.py with a stub Ulauncher

def install_fake_ulauncher():
    """Minimal stand-ins for the Ulauncher API v2 classes main.py imports."""
    class Obj(object):
        def __init__(self, *args, **kwargs):
            self.args, self.kwargs = args, kwargs

    class Extension(object):
        def __init__(self):
            self.listeners = {}
            self.preferences = {}

        def subscribe(self, event_type, listener):
            self.listeners[event_type] = listener

        def run(self):
            pass

    class EventListener(object):
        pass

    class KeywordQueryEvent(object):
        def __init__(self, argument):
            self.argument = argument

        def get_argument(self):
            return self.argument

    modules = {
        "ulauncher.api.client.Extension": {"Extension": Extension},
        "ulauncher.api.client.EventListener": {"EventListener": EventListener},
        "ulauncher.api.shared.event": {"KeywordQueryEvent": KeywordQueryEvent},
        "ulauncher.api.shared.item.ExtensionResultItem": {"ExtensionResultItem": type("ExtensionResultItem", (Obj,), {})},
        "ulauncher.api.shared.action.RenderResultListAction": {
            "RenderResultListAction": type("RenderResultListAction", (Obj,), {})},
        "ulauncher.api.shared.action.OpenUrlAction": {"OpenUrlAction": type("OpenUrlAction", (Obj,), {})},
        "ulauncher.api.shared.action.HideWindowAction": {"HideWindowAction": type("HideWindowAction", (Obj,), {})},
    }
    for name, attrs in modules.items():
        parts = name.split(".")
        for i in range(1, len(parts)):
            sys.modules.setdefault(".".join(parts[:i]), types.ModuleType(".".join(parts[:i])))
        mod = types.ModuleType(name)
        for k, v in attrs.items():
            setattr(mod, k, v)
        sys.modules[name] = mod
    return KeywordQueryEvent


class MainTest(Base):
    def setUp(self):
        Base.setUp(self)
        self.Event = install_fake_ulauncher()
        sys.modules.pop("main", None)
        self.main = importlib.import_module("main")

    def test_keyword_query_renders_items(self):
        ext = self.main.GradesReviewsExtension()
        ext.preferences = {"api_key": KEY, "max_businesses": "20", "kw": "gr"}
        listener = ext.listeners[self.Event]
        action = listener.on_event(self.Event(None), ext)
        items = action.args[0]
        self.assertEqual(len(items), 3)
        first = items[1].kwargs
        self.assertEqual(first["name"], "Wrenfield Dental (Midtown)")
        self.assertEqual(first["icon"], "images/icon.png")
        self.assertEqual(type(first["on_enter"]).__name__, "OpenUrlAction")
        self.assertEqual(first["on_enter"].args[0], "https://my.grades.com/reviews?company=" + A)
        self.assertEqual(first["on_alt_enter"].args[0], "https://my.grades.com/reviews/needs-reply?company=" + A)
        self.assertFalse(first["highlightable"])

    def test_unsafe_url_becomes_hide_window(self):
        self.assertEqual(type(self.main.to_action("javascript:alert(1)")).__name__, "HideWindowAction")
        self.assertEqual(type(self.main.to_action(None)).__name__, "HideWindowAction")


class PackageTest(unittest.TestCase):
    def load(self, name):
        with open(os.path.join(ROOT, name), encoding="utf-8") as handle:
            return json.load(handle)

    def test_manifest_has_fields_ext_ulauncher_io_checks(self):
        m = self.load("manifest.json")
        self.assertEqual(m["required_api_version"], "^2.0.0")
        for field in ("name", "description", "developer_name", "icon"):
            self.assertTrue(m[field])
        self.assertTrue(os.path.isfile(os.path.join(ROOT, m["icon"])))
        types_ = [p["type"] for p in m["preferences"]]
        self.assertIn("keyword", types_)
        for p in m["preferences"]:
            self.assertEqual(set(p) - {"id", "type", "name", "description", "default_value", "options"}, set())
        self.assertEqual(sorted(p["id"] for p in m["preferences"]), ["api_key", "kw", "max_businesses"])

    def test_versions_point_api_2_at_main(self):
        self.assertEqual(self.load("versions.json"), [{"required_api_version": "^2.0.0", "commit": "main"}])

    def test_files_use_lf(self):
        for name in ("main.py", "grades_reviews.py", "manifest.json", "versions.json", "README.md"):
            with open(os.path.join(ROOT, name), "rb") as handle:
                self.assertNotIn(b"\r", handle.read(), name)


if __name__ == "__main__":
    unittest.main()

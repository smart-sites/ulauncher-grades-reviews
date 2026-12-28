# -*- coding: utf-8 -*-
"""Grades.com Reviews for Ulauncher: everything except the Ulauncher wiring.

This module never imports Ulauncher, so it can be tested on any machine. It
reads the Grades.com Reviews API (https://app.grades.com/openapi.json) with
the API key from the extension preferences and turns the answer into plain
result rows (dicts) that main.py hands to Ulauncher.

Read-only: it never posts, replies or contacts anyone. The key is never
printed, logged or written to the cache (the cache file name is a hash).
Python 3 standard library only.
"""
import hashlib
import json
import os
import re
import time
from concurrent.futures import ThreadPoolExecutor
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode, urlparse
from urllib.request import HTTPRedirectHandler, Request, build_opener

VERSION = "1.0.0"
DEFAULT_BASE = "https://app.grades.com/api/v1"
DASHBOARD = "https://my.grades.com"
KEY_PAGE = "https://my.grades.com/connect"
TIMEOUT = 15
CACHE_SECONDS = 120
UUID_RE = re.compile(r"^[0-9a-fA-F-]{8,64}$")
CONTROL_RE = re.compile(r"[\x00-\x1f\x7f-\x9f\u200b-\u200f\u202a-\u202e\u2066-\u2069]")


class GradesError(Exception):
    """A message that is safe to show. Never contains the API key."""

    def __init__(self, title, subtitle="", url=None, fatal=True):
        Exception.__init__(self, title)
        self.title = title
        self.subtitle = subtitle
        self.url = url
        self.fatal = fatal


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


# ----------------------------------------------------------------- helpers

def clean(text, limit=None):
    """Customer-written text as one safe plain line."""
    text = CONTROL_RE.sub(" ", str(text or ""))
    text = re.sub(r"\s+", " ", text).strip()
    if limit and len(text) > limit:
        text = text[:limit - 1].rstrip() + "\u2026"
    return text


def fmt_int(value):
    try:
        return "{:,}".format(int(value))
    except (TypeError, ValueError):
        return "0"


def fmt_rating(value):
    try:
        return "%.1f" % float(value)
    except (TypeError, ValueError):
        return "-"


def int_setting(value, default, low, high):
    try:
        number = int(float(str(value).strip()))
    except (TypeError, ValueError):
        number = default
    return max(low, min(high, number))


def safe_url(url, grades_only=False):
    """Only https links without credentials; dashboard links only on my.grades.com."""
    url = str(url or "").strip()
    try:
        parts = urlparse(url)
    except ValueError:
        return None
    if parts.scheme != "https" or not parts.hostname or parts.username or parts.password:
        return None
    if grades_only and parts.hostname != "my.grades.com":
        return None
    if CONTROL_RE.search(url) or " " in url:
        return None
    return url


def reviews_url(uuid, needs_reply=False):
    path = "/reviews/needs-reply" if needs_reply else "/reviews"
    return "%s%s?company=%s" % (DASHBOARD, path, quote(str(uuid), safe=""))


def api_base():
    base = (os.environ.get("GRADES_API_BASE") or DEFAULT_BASE).rstrip("/")
    parts = urlparse(base)
    local = parts.hostname in ("127.0.0.1", "localhost", "::1")
    if parts.scheme != "https" and not (parts.scheme == "http" and local):
        raise GradesError("GRADES_API_BASE must be an https URL.",
                          "Remove it or point it at https://app.grades.com/api/v1.")
    return base


# ------------------------------------------------------------------ client

class Client(object):
    def __init__(self, key, base):
        self.key = key
        self.base = base
        self.opener = build_opener(_NoRedirect())

    def get(self, path, params=None):
        url = self.base + path
        if params:
            url += "?" + urlencode(params)
        req = Request(url, headers={
            "Authorization": "Bearer " + self.key,
            "Accept": "application/json",
            "User-Agent": "ulauncher-grades-reviews/" + VERSION,
        })
        try:
            resp = self.opener.open(req, timeout=TIMEOUT)
            body = resp.read()
        except HTTPError as err:
            raise self._error(err)
        except (URLError, OSError, ValueError):
            raise GradesError("Could not reach Grades.com", "Check your internet connection and try again.")
        try:
            data = json.loads(body.decode("utf-8"))
        except ValueError:
            data = None
        if not isinstance(data, dict):
            raise GradesError("Grades.com sent an answer the extension could not read",
                              "Please try again in a moment.", fatal=False)
        return data

    @staticmethod
    def _error(err):
        status = err.code
        detail = ""
        try:
            data = json.loads(err.read().decode("utf-8"))
            detail = clean(data.get("detail") or data.get("title") or "", 160)
        except Exception:
            pass
        if status == 401:
            return GradesError("Grades.com did not accept the API key (HTTP 401)",
                               "Check the key in the extension preferences. Enter opens my.grades.com/connect.",
                               KEY_PAGE)
        if status == 403:
            return GradesError(detail or "The API key is missing a scope (HTTP 403)",
                               "The key needs companies:read and reviews:read. Enter opens my.grades.com/connect.",
                               KEY_PAGE, fatal=False)
        if status == 404:
            return GradesError("Business not found (HTTP 404)", "", fatal=False)
        if status == 429:
            wait = err.headers.get("Retry-After") if err.headers else None
            sub = "Try again in %s seconds." % wait if wait and str(wait).isdigit() else "Try again in a minute."
            return GradesError("Too many requests to Grades.com (HTTP 429)", sub)
        if 300 <= status < 400:
            return GradesError("Grades.com answered with a redirect (HTTP %d)" % status,
                               "The extension does not follow redirects.")
        return GradesError("Grades.com had a problem (HTTP %d)" % status, "Please try again in a moment.",
                           fatal=status >= 500)


def list_companies(client, limit):
    companies, cursor = [], None
    while len(companies) < limit:
        params = {"limit": min(100, limit)}
        if cursor:
            params["cursor"] = cursor
        page = client.get("/companies", params)
        for entry in page.get("data") or []:
            if isinstance(entry, dict) and entry.get("uuid") and UUID_RE.match(str(entry["uuid"])):
                companies.append(entry)
        meta = page.get("meta") or {}
        cursor = meta.get("next_cursor")
        if not meta.get("has_more") or not cursor:
            break
    return companies[:limit]


def load_business(client, company):
    uuid = str(company["uuid"])
    path = "/companies/" + quote(uuid, safe="")
    address = company.get("address") if isinstance(company.get("address"), dict) else {}
    out = {
        "uuid": uuid,
        "name": clean(company.get("name") or "Business", 80),
        "nickname": clean(company.get("location_nickname") or "", 50),
        "city": clean(address.get("city") or "", 50),
        "error": None,
    }
    try:
        stats = client.get(path + "/stats").get("data") or {}
        unanswered = client.get(path + "/reviews", {
            "needs_reply": "true", "limit": 1, "include_total_quantity": "true",
        })
        out["rating"] = stats.get("average_rating")
        out["total"] = int(stats.get("total") or 0)
        out["unanswered"] = int((unanswered.get("meta") or {}).get("total") or 0)
    except GradesError as err:
        if err.fatal:
            raise
        out["error"] = err.title
    return out


# ------------------------------------------------------------------- cache

def cache_dir():
    folder = os.environ.get("GRADES_CACHE_DIR")
    if folder:
        return folder
    root = os.environ.get("XDG_CACHE_HOME") or os.path.join(os.path.expanduser("~"), ".cache")
    return os.path.join(root, "ulauncher-grades-reviews")


def cache_path(key, base, limit):
    digest = hashlib.sha256(("%s\n%s\n%d" % (base, key, limit)).encode("utf-8")).hexdigest()[:24]
    return os.path.join(cache_dir(), "businesses-%s.json" % digest)


def read_cache(path):
    try:
        with open(path, "r", encoding="utf-8") as handle:
            data = json.load(handle)
        if time.time() - float(data["saved"]) < CACHE_SECONDS:
            return data["businesses"]
    except Exception:
        pass
    return None


def write_cache(path, businesses):
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as handle:
            json.dump({"saved": time.time(), "businesses": businesses}, handle)
        try:
            os.chmod(tmp, 0o600)
        except OSError:
            pass
        os.replace(tmp, path)
    except OSError:
        pass


def fetch_businesses(key, limit):
    base = api_base()
    path = cache_path(key, base, limit)
    cached = read_cache(path)
    if cached is not None:
        return cached
    client = Client(key, base)
    companies = list_companies(client, limit)
    with ThreadPoolExecutor(max_workers=4) as pool:
        businesses = list(pool.map(lambda c: load_business(client, c), companies))
    write_cache(path, businesses)
    return businesses


# ----------------------------------------------------------------- results
# A row is {"name", "description", "url", "alt_url"}. main.py turns each row
# into an ExtensionResultItem: Enter opens url, Alt+Enter opens alt_url.

def row(name, description="", url=None, alt_url=None):
    return {"name": name, "description": description, "url": url, "alt_url": alt_url or url}


def display_name(business):
    name = business["name"]
    nick = business.get("nickname") or ""
    if nick and nick.lower() not in name.lower():
        name = "%s (%s)" % (name, nick)
    return name


def business_row(business):
    name = display_name(business)
    if business.get("error"):
        return row(name, "Could not load: " + clean(business["error"], 120), DASHBOARD)
    desc = "\u2605 %s from %s reviews" % (fmt_rating(business.get("rating")), fmt_int(business.get("total")))
    if business.get("unanswered"):
        desc += " \u00b7 %s need a reply" % fmt_int(business["unanswered"])
    else:
        desc += " \u00b7 no reviews need a reply"
    if business.get("city"):
        desc += " \u00b7 " + business["city"]
    alt = reviews_url(business["uuid"], True) if business.get("unanswered") else None
    return row(name, desc, reviews_url(business["uuid"]), alt)


def summary_row(businesses):
    """One line on top when there are several businesses."""
    good = [b for b in businesses if not b.get("error")]
    waiting = sum(int(b.get("unanswered") or 0) for b in good)
    reviews = sum(int(b.get("total") or 0) for b in good)
    name = "%s reviews need a reply" % fmt_int(waiting) if waiting else "No reviews need a reply"
    desc = "%s businesses \u00b7 %s reviews in all \u00b7 Enter opens the Grades.com dashboard" % (
        fmt_int(len(businesses)), fmt_int(reviews))
    return row(name, desc, DASHBOARD + ("/reviews/needs-reply" if waiting else ""))


def matches(business, words):
    haystack = " ".join([business.get("name", ""), business.get("nickname", ""), business.get("city", "")]).lower()
    return all(word in haystack for word in words)


def setup_rows():
    return [row("Add your Grades.com API key",
                "Create one with companies:read and reviews:read, then paste it in Ulauncher > Extensions > "
                "Grades.com Reviews. Enter opens my.grades.com/connect.",
                KEY_PAGE)]


def query(text, preferences):
    """Rows for the text typed after the keyword. Never raises."""
    preferences = preferences if isinstance(preferences, dict) else {}
    key = str(preferences.get("api_key") or "").strip()
    if not key:
        return setup_rows()
    if not key.isascii() or any(c.isspace() for c in key):
        return [row("The API key in the preferences is not valid",
                    "Paste the key again without spaces. Enter opens my.grades.com/connect.", KEY_PAGE)]
    limit = int_setting(preferences.get("max_businesses"), 20, 1, 50)
    try:
        businesses = fetch_businesses(key, limit)
    except GradesError as err:
        return [row(err.title, err.subtitle, err.url or DASHBOARD)]
    except Exception:
        return [row("Something went wrong reading Grades.com", "Please try again in a moment.", DASHBOARD)]
    if not businesses:
        return [row("No businesses on this API key yet", "Enter opens the Grades.com dashboard.", DASHBOARD)]
    words = clean(text, 100).lower().split()
    shown = [b for b in businesses if matches(b, words)]
    if not shown:
        return [row('No business matches "%s"' % clean(text, 60),
                    "Type part of a business name or city. Enter opens the Grades.com dashboard.", DASHBOARD)]
    rows = [business_row(b) for b in shown]
    if len(shown) > 1 and not words:
        rows.insert(0, summary_row(shown))
    return rows

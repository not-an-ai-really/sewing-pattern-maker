#!/usr/bin/env python3
"""
update.py - is there a newer version of the app? (IMPROVEMENTS.md 63)

    latest()                 {"version", "page", "words"} of the newest release, None when there is none yet; UpdateError in words
    newer(theirs, ours)      is that version newer

It asks one page of GitHub's, only when somebody presses the button or has ticked "once a week"; nothing about the person, the computer or the patterns goes
with the question. It never downloads or starts a program: it opens the page of the release in the web browser, and the person decides.

    python tools\\update.py --selftest
"""
import json
import os
import re
import sys
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from version import APP_VERSION

HOME = "https://github.com/not-an-ai-really/sewing-pattern-maker"
ASK = "https://api.github.com/repos/not-an-ai-really/sewing-pattern-maker/releases/latest"
RELEASES, PROBLEMS = HOME + "/releases", HOME + "/issues"
MOST = 200_000                                            # bytes read of an answer
WEEK = 7 * 86400


class UpdateError(ValueError):
    """Why it could not be looked up, in words."""


def number(version):
    """2026.12.28, v2026.12.28 or 2026.12.28.1 as numbers; () when it is no version."""
    m = re.fullmatch(r"v?(\d{4}(?:\.\d{1,3}){1,3})", str(version).strip())
    return tuple(int(q) for q in m.group(1).split(".")) if m else ()


def newer(theirs, ours=APP_VERSION):
    return bool(number(theirs)) and number(theirs) > number(ours)


def latest(ask=ASK, wait=8.0):
    req = urllib.request.Request(ask, headers={"User-Agent": "SewingPatternMaker", "Accept": "application/vnd.github+json"})
    try:
        with urllib.request.urlopen(req, timeout=wait) as r:
            got = json.loads(r.read(MOST + 1)[:MOST].decode("utf-8"))
    except urllib.error.HTTPError as ex:
        if ex.code == 404:
            return None
        raise UpdateError("the page answered with %d; try again later" % ex.code) from None
    except (OSError, ValueError, RecursionError):
        raise UpdateError("the page could not be reached or read. Is the computer on the internet?") from None
    if not isinstance(got, dict) or not number(got.get("tag_name")):
        raise UpdateError("the answer was not one of a release")
    page = str(got.get("html_url") or "")
    return dict(version=".".join(str(n) for n in number(got["tag_name"])), page=page if page.startswith(HOME + "/") else RELEASES, words=str(got.get("body") or "")[:2000])


def said(got, ours=APP_VERSION):
    if got is None:
        return "No release has been published yet. You have %s." % ours
    return "Version %s is there; you have %s." % (got["version"], ours) if newer(got["version"], ours) else "You have the newest version (%s)." % ours


def selftest():
    import threading
    from http.server import BaseHTTPRequestHandler, HTTPServer
    ok = True

    def check(cond, what):
        nonlocal ok
        ok &= bool(cond)
        print("  [%s] %s" % ("PASS" if cond else "FAIL", what), flush=True)
    seen, answer = [], {}

    class Page(BaseHTTPRequestHandler):
        def do_GET(self):
            seen.append((self.path, dict(self.headers)))
            code, body = answer["is"]
            self.send_response(code)
            self.end_headers()
            try:
                self.wfile.write(body)
            except OSError:
                pass

        def log_message(self, *a):
            pass
    s = HTTPServer(("127.0.0.1", 0), Page)                    # (a page of our own: the test asks nobody)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    ask = "http://127.0.0.1:%d/latest" % s.server_address[1]

    def why(code, body):
        answer["is"] = code, body
        try:
            return latest(ask, 3)
        except UpdateError as ex:
            return str(ex)
    release = lambda **kw: json.dumps(dict(dict(tag_name="v2031.1.2", html_url=HOME + "/releases/tag/v2031.1.2", body="New."), **kw)).encode()
    try:
        got = why(200, release())
        check(got == dict(version="2031.1.2", page=HOME + "/releases/tag/v2031.1.2", words="New.") and newer(got["version"]) and "is there" in said(got), "a newer release is found: %s" % said(got))
        head = {k.lower(): v for k, v in seen[-1][1].items()}
        check(set(head) <= {"host", "user-agent", "accept", "accept-encoding", "connection"} and head["user-agent"] == "SewingPatternMaker" and seen[-1][0] == "/latest", "nothing about the person or the computer goes with the question %s" % sorted(head))
        check(why(200, release(html_url="https://evil.example/x"))["page"] == RELEASES, "a page elsewhere is not opened")
        check("newest" in said(why(200, release(tag_name=APP_VERSION))) and not newer("2020.1.1") and not newer("latest") and newer("2026.12.28.1", "2026.12.28") and not newer("2026.9.30", "2026.12.28"), "the same, an older one and no version are not newer")
        check(why(404, b"") is None and "No release" in said(None), said(None))
        bad = [why(500, b""), why(200, b"<html>"), why(200, b"[1]"), why(200, b"[" * 50000), why(200, release(tag_name="soon")), why(200, b" " * (MOST + 10) + release())]
        check(all(isinstance(b, str) for b in bad), "an error, another page or a huge one is said in words %s" % sorted(set(bad)))
    finally:
        s.shutdown()
        s.server_close()
    try:
        latest(ask, 2)
        check(False, "no internet")
    except UpdateError as ex:
        check("internet" in str(ex), "without internet: %s" % ex)
    print("HEADLESS %s" % ("PASS" if ok else "FAIL"))
    return 0 if ok else 1


if __name__ == "__main__":
    if sys.argv[1:] != ["--selftest"]:
        raise SystemExit(__doc__)
    sys.exit(selftest())

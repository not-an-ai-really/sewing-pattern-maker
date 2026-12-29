#!/usr/bin/env python3
"""
remote.py - a phone or tablet as the remote control of the projector (IMPROVEMENTS.md 61).

You kneel on the fabric with the chalk, the keyboard is at the other end of the room. The computer shows a small page on the home network; a phone
opens it, types the code that stands on the computer, and has the keys of the viewer (keystone.Viewer) as buttons.

    R = Remote()        starts; R.url and R.code are to be shown      R.tick(viewer) often, from the window's own thread
    R.told("SKIRT FRONT: part 2 of 3")      the line the phone shows   R.close()

What keeps strangers out:
- It is off until somebody switches it on, and listens on one address of the home network only; a public address is refused.
- A code of six digits lets one phone in and is then used up. Five wrong ones make a new code, twenty close the door until it is switched on again.
- A phone that is in has a random key as a cookie. Requests that name another host, or come from another page, are refused.
- The phone can only do what BUTTONS lists. No pattern, picture or measurement is sent: only the line of words.
It is plain http: somebody on the same network who listens in could press the same buttons, and nothing more. No internet is used.

    python tools\\keystone.py live ... --remote
    python tools\\remote.py --selftest
"""
import hmac
import ipaddress
import json
import os
import queue
import secrets
import socket
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

PORT = 8765                                               # the first one tried; the next nine if it is taken
WRONG, SHUT = 5, 20                                       # wrong codes until a new code, until the door is shut
BUTTONS = {   # what a phone may do: words on the button (keystone.Viewer.press knows the same names)
    "next": "Next", "back": "Back", "blank": "Light off / on", "check": "Check the scale", "left": "\u2190", "right": "\u2192", "up": "\u2191", "down": "\u2193",
    "centre": "Put back", "turn": "Turn", "mirror": "Mirror", "thicker": "Lines +", "thinner": "Lines \u2212", "light": "Room light"}


class RemoteError(ValueError):
    """Why there is no remote, in words."""


def home_address():
    """This computer's address on the home network. RemoteError when it has none."""
    found = []
    try:                                                  # which address a packet would leave from; none is sent (192.0.2.1 belongs to nobody)
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("192.0.2.1", 9))
            found.append(s.getsockname()[0])
    except OSError:
        pass
    try:
        found += socket.gethostbyname_ex(socket.gethostname())[2]
    except OSError:
        pass
    for a in found:
        if _at_home(a):
            return a
    raise RemoteError("this computer is not on a home network: connect it to the same Wi-Fi as the phone")


def _at_home(address):
    a = ipaddress.ip_address(address)
    return a.version == 4 and any(a in ipaddress.ip_network(n) for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"))


class _Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = os.name != "nt"                 # (on Windows it would let two programs share a port)
    request_queue_size = 8

    def handle_error(self, request, address):
        """A phone that goes out of reach in the middle of an answer is no fault of the app."""


class Remote:
    def __init__(self, address=None, port=PORT):
        """address: for tests, else the one on the home network."""
        self.address = address or home_address()
        if address and not (_at_home(address) or ipaddress.ip_address(address).is_loopback):
            raise RemoteError("%s is not an address of a home network" % address)
        self.lock, self.pressed = threading.Lock(), queue.Queue(maxsize=50)
        self.keys, self.wrong, self.words, self.showing = set(), 0, "Nothing is shown yet.", False
        self.code = self._new_code()
        for p in range(port, port + 10) if port else [0]:
            try:
                self.server = _Server((self.address, p), _handler(self))
                break
            except OSError:
                continue
        else:
            raise RemoteError("the ports %d to %d are all in use" % (port, port + 9))
        self.port = self.server.server_address[1]
        self.url = "http://%s:%d" % (self.address, self.port)
        self.thread = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.2}, daemon=True)
        self.thread.start()

    @staticmethod
    def _new_code():
        return "%06d" % secrets.randbelow(10 ** 6)

    # ---- the computer's side
    def told(self, words):
        self.words = str(words)

    def tick(self, viewer):
        """Do what was pressed since the last time. viewer: the one that is open, or None."""
        self.showing = viewer is not None
        for _ in range(10):
            try:
                name = self.pressed.get_nowait()
            except queue.Empty:
                return
            if viewer is not None:
                viewer.press(name)

    def line(self):
        """What to show on the computer."""
        if self.wrong >= SHUT:
            return "The remote was closed: %d wrong codes were tried. Switch it off and on again for a new code." % self.wrong
        n = len(self.keys)
        return "On the phone, in the same Wi-Fi, open  %s  and type  %s%s." % (
            self.url, self.code[:3] + " " + self.code[3:], "" if not n else "  (one is connected; the code is for another one)" if n == 1 else "  (%d are connected)" % n)

    def close(self):
        self.keys.clear()
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(3)

    # ---- the phone's side (called from the server's threads)
    def enter(self, code):
        """A key for a phone that has the code, else None."""
        with self.lock:
            if self.wrong >= SHUT:
                return None
            if hmac.compare_digest("".join(c for c in str(code) if c.isdigit())[:12].encode(), self.code.encode()):
                key = secrets.token_urlsafe(24)
                self.keys.add(key)
                self.code, self.wrong = self._new_code(), 0
                return key
            self.wrong += 1
            if self.wrong % WRONG == 0:
                self.code = self._new_code()
        time.sleep(0.5)
        return None

    def knows(self, key):
        return any(hmac.compare_digest(k.encode(), str(key).encode()) for k in list(self.keys))


def _handler(remote):
    class Handler(BaseHTTPRequestHandler):
        timeout = 10                                      # s: nobody holds a line open
        server_version, sys_version = "SewingPatternMaker", ""

        def log_message(self, *a):
            pass

        def answer(self, code, body, kind="application/json", cookie=None):
            data = body.encode("utf-8") if isinstance(body, str) else json.dumps(body).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", kind + "; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            for k, v in (("Cache-Control", "no-store"), ("X-Content-Type-Options", "nosniff"), ("Referrer-Policy", "no-referrer"), ("X-Frame-Options", "DENY"),
                         ("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; connect-src 'self'")):
                self.send_header(k, v)
            if cookie:
                self.send_header("Set-Cookie", "remote=%s; HttpOnly; SameSite=Strict; Path=/" % cookie)
            self.end_headers()
            self.wfile.write(data)

        def ours(self):
            """Meant for this address, and from its own page. (A page elsewhere that has its name point here is not.)"""
            host = "%s:%d" % (remote.address, remote.port)
            return self.headers.get("Host") == host and self.headers.get("Origin", "http://" + host) == "http://" + host

        def known(self):
            for part in (self.headers.get("Cookie") or "").split(";"):
                k, _, v = part.strip().partition("=")
                if k == "remote" and remote.knows(v):
                    return True
            return False

        def do_GET(self):
            if not self.ours():
                return self.answer(403, {"error": "not for here"})
            if self.path == "/":
                return self.answer(200, PAGE, "text/html")
            if self.path == "/state":
                if not self.known():
                    return self.answer(401, {"error": "code"})
                return self.answer(200, {"words": remote.words if remote.showing else "Nothing is shown. Choose the pieces on the computer.", "showing": remote.showing})
            return self.answer(404, {"error": "nothing here"})

        def do_POST(self):
            try:
                n = int(self.headers.get("Content-Length", ""))
            except ValueError:
                n = -1
            if not self.ours() or not 0 <= n <= 200 or self.headers.get("Content-Type", "").split(";")[0] != "application/json":
                self.close_connection = True
                return self.answer(403, {"error": "not for here"})
            try:
                got = json.loads(self.rfile.read(n))
                got = got if isinstance(got, dict) else {}
            except (ValueError, RecursionError):
                got = {}
            if self.path == "/enter":
                key = remote.enter(got.get("code", ""))
                return self.answer(200, {"ok": True}, cookie=key) if key else self.answer(401, {"error": "code"})
            if self.path == "/press":
                if not self.known():
                    return self.answer(401, {"error": "code"})
                if not isinstance(got.get("button"), str) or got["button"] not in BUTTONS:
                    return self.answer(400, {"error": "no such button"})
                try:
                    remote.pressed.put_nowait(got["button"])
                except queue.Full:
                    pass
                return self.answer(200, {"ok": True})
            return self.answer(404, {"error": "nothing here"})
    return Handler


def _page():
    big = lambda k, more="": '<button data-b="%s" class="%s">%s</button>' % (k, more, BUTTONS[k])
    word = {"left": "Move left", "right": "Move right", "up": "Move away", "down": "Move nearer"}
    arrow = lambda k: '<button data-b="%s" class="%s" aria-label="%s">%s</button>' % (k, k, word[k], BUTTONS[k])
    return """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>Projector remote</title><meta name="viewport" content="width=device-width, initial-scale=1">
<style>
:root{color-scheme:dark}*{box-sizing:border-box}
body{margin:0;padding:16px;background:#111;color:#eee;font:18px/1.4 system-ui,"Segoe UI",sans-serif;max-width:560px;margin-inline:auto}
#words{min-height:4.2em;margin:0 0 14px;overflow-wrap:anywhere}
button,input{font:inherit;color:inherit;border-radius:12px;border:1px solid #555;background:#222;min-height:60px;width:100%;touch-action:manipulation}
button:active{background:#3b5b85}button:focus-visible,input:focus-visible{outline:3px solid #8ab4f8;outline-offset:2px}
.go{background:#2d4a6d;font-size:24px;min-height:96px}
.two,.three{display:grid;gap:10px;margin-bottom:10px}.two{grid-template-columns:1fr 1fr}.three{grid-template-columns:1fr 1fr 1fr}
.arrows{display:grid;gap:10px;margin:18px 0;grid-template-areas:". up ." "left centre right" ". down ."}
.up{grid-area:up}.left{grid-area:left}.right{grid-area:right}.down{grid-area:down}.centre{grid-area:centre}.arrows button{font-size:24px}.arrows .centre{font-size:16px}
input{font-size:30px;text-align:center;letter-spacing:.2em;margin:12px 0}[hidden]{display:none!important}
</style></head><body>
<form id="door" hidden><label for="code">Type the six digits on the computer's Projector page.</label>
<input id="code" inputmode="numeric" autocomplete="off" maxlength="7"><button class="go">Connect</button><p id="no" role="alert"></p></form>
<main id="keys" hidden><p id="words" role="status"></p>
<div class="two">""" + big("back", "go") + big("next", "go") + """</div><div class="arrows">""" + "".join(arrow(k) for k in ("up", "left")) + big("centre", "centre") + arrow("right") + arrow("down") + """</div>
<div class="three">""" + "".join(big(k) for k in ("turn", "mirror", "check", "thinner", "thicker", "light")) + """</div>""" + big("blank") + """</main>
<script>
const $=i=>document.getElementById(i);
const send=(p,b)=>fetch(p,{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(b)});
function show(inside){$("door").hidden=inside;$("keys").hidden=!inside;}
async function look(){
  try{const r=await fetch("/state");if(r.status===401){show(false);return;}
    const s=await r.json();show(true);$("words").textContent=s.words;}
  catch(e){if(!$("keys").hidden)$("words").textContent="The computer does not answer. Is the app open, and the phone in the same Wi-Fi?";else if($("door").hidden)show(false);}
}
$("door").addEventListener("submit",async e=>{e.preventDefault();$("no").textContent="";
  try{const r=await send("/enter",{code:$("code").value});$("code").value="";if(r.ok)look();else $("no").textContent="That is not the code. Look again: it may have changed.";}
  catch(e){$("no").textContent="The computer does not answer.";}});
document.querySelectorAll("[data-b]").forEach(b=>b.addEventListener("click",async()=>{try{await send("/press",{button:b.dataset.b});setTimeout(look,150);}catch(e){look();}}));
look();setInterval(look,1500);
</script></body></html>"""


PAGE = _page()


# ------------------------------------------------------------------ self-test

def selftest():
    import http.client
    ok = True

    def check(cond, what):
        nonlocal ok
        ok &= bool(cond)
        print("  [%s] %s" % ("PASS" if cond else "FAIL", what), flush=True)
    R = Remote("127.0.0.1", 0)

    def ask(method, path, body=None, cookie=None, **head):
        c = http.client.HTTPConnection("127.0.0.1", R.port, timeout=5)
        h = {"Content-Type": "application/json"} if body is not None else {}
        if cookie:
            h["Cookie"] = "remote=" + cookie
        h.update({k.replace("_", "-"): v for k, v in head.items()})
        c.request(method, path, None if body is None else body if isinstance(body, bytes) else json.dumps(body), h)
        r = c.getresponse()
        text, new = r.read().decode("utf-8"), r.getheader("Set-Cookie")
        c.close()
        return r.status, text, new

    class Viewer:
        did = []

        def press(self, name):
            self.did.append(name)
    try:
        s, page, _ = ask("GET", "/")
        check(s == 200 and all('data-b="%s"' % b in page for b in BUTTONS) and R.code not in page and "http" not in page.replace("http-equiv", ""), "the page has every button, no code and nothing from elsewhere")
        check(ask("GET", "/state")[0] == 401 and ask("POST", "/press", {"button": "next"})[0] == 401 and R.pressed.empty(), "without the code nothing is told and nothing can be pressed")
        code = R.code
        s, _, cookie = ask("POST", "/enter", {"code": code[:3] + " " + code[3:]})
        key = cookie.split(";")[0].split("=", 1)[1]
        check(s == 200 and "HttpOnly" in cookie and "SameSite=Strict" in cookie and R.code != code and ask("POST", "/enter", {"code": code})[0] == 401, "the code lets one phone in, and is used up")
        R.told("SKIRT FRONT: part 2 of 3")
        v = Viewer()
        R.tick(v)
        check("part 2 of 3" in ask("GET", "/state", cookie=key)[1], "the phone reads what is shown")
        for b in ("next", "turn", "left"):
            ask("POST", "/press", {"button": b}, cookie=key)
        R.tick(v)
        check(v.did == ["next", "turn", "left"], "what is pressed on the phone happens in turn")
        bad = [ask("POST", "/press", {"button": "close"}, cookie=key)[0], ask("POST", "/press", {"button": ["next"]}, cookie=key)[0], ask("POST", "/press", b"[1", cookie=key)[0],
               ask("GET", "/../people", cookie=key)[0], ask("POST", "/press", {"button": "next"}, cookie="x" * 32)[0]]
        check(bad == [400, 400, 400, 404, 401], "another button, broken words, another page and another key are refused %s" % bad)
        far = [ask("POST", "/press", {"button": "next"}, cookie=key, Host="evil.example")[0], ask("POST", "/press", {"button": "next"}, cookie=key, Origin="http://evil.example")[0],
               ask("POST", "/press", {"button": "next"}, cookie=key, Content_Type="text/plain")[0], ask("POST", "/press", b"x" * 5000, cookie=key)[0]]
        check(far == [403] * 4 and R.pressed.empty(), "a page elsewhere cannot press a button through the phone's browser, and a long message is not read")
        R.tick(None)
        check("Nothing is shown" in ask("GET", "/state", cookie=key)[1], "with no viewer open it says so")
        t0, code, codes = time.time(), R.code, set()
        R.wrong = 0
        for _ in range(WRONG):
            R.enter("no")
        codes.add(R.code)
        check(code not in codes and time.time() - t0 > 2, "five wrong codes make a new one, half a second each")
        R.wrong = SHUT
        check(R.enter(R.code) is None and "closed" in R.line() and ask("GET", "/state", cookie=key)[0] == 200, "twenty shut the door; the phone that is in stays in")
        for a in ("8.8.8.8", "0.0.0.0"):
            try:
                Remote(a, 0).close()
                check(False, "%s is refused" % a)
            except RemoteError as ex:
                check("home network" in str(ex), "%s" % ex)
        import keystone
        check(set(BUTTONS) == set(keystone.Viewer.PRESSES), "the viewer knows every button")
    finally:
        R.close()
    try:
        socket.create_connection(("127.0.0.1", R.port), 1).close()
        check(False, "closed, nobody answers")
    except OSError:
        check(not R.thread.is_alive(), "closed, nobody answers")
    print("HEADLESS %s" % ("PASS" if ok else "FAIL"))
    return 0 if ok else 1


if __name__ == "__main__":
    if sys.argv[1:] != ["--selftest"]:
        raise SystemExit(__doc__)
    sys.exit(selftest())

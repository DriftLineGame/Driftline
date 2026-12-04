"""
SCODE Hub: one phone-friendly admin page for every SCODE game server on this PC.

- Listens on 127.0.0.1 only; run_hub.py puts it behind its own private Cloudflare link.
- Login = the hub password (hub-password.txt) + a 6-digit code emailed to the owner the first
  time a phone or computer signs in. That device is then trusted for 30 days.
- Each game keeps its own admin page (127.0.0.1 only). The hub signs in to them with their
  admin-password.txt files and passes your actions through, so the games need no changes.
- Games are listed in games.json; adding a future game is one more entry there.
"""
import asyncio, hashlib, hmac, json, os, re, secrets, shutil, sqlite3, sys, time
from aiohttp import web, ClientSession, ClientTimeout, CookieJar

import hub_mail

VERSION = "1.0"
HERE = os.path.dirname(os.path.abspath(__file__))
P = lambda *a: os.path.join(HERE, *a)
START = time.time()
CFG = hub_mail.load_config()
if os.environ.get("HUB_PORT"):
    CFG["port"] = int(os.environ["HUB_PORT"])


def log(*a):
    print(time.strftime("[%H:%M:%S]"), *a, flush=True)


def hub_password():
    path = P("hub-password.txt")
    if not os.path.exists(path):
        words = ["reel", "tide", "kelp", "storm", "coral", "cubed", "comet", "orbit", "harbor", "drift", "lunar", "pixel"]
        pw = "-".join(secrets.choice(words) for _ in range(3)) + "-" + str(secrets.randbelow(900) + 100)
        open(path, "w").write(pw)
        print(f"\n*** SCODE Hub password created: {pw}  (saved in hub\\hub-password.txt)\n", flush=True)
    return open(path).read().strip()


def expand(p):
    return os.path.normpath(os.path.join(HERE, os.path.expandvars(os.path.expanduser(p.replace("%USERPROFILE%", os.environ.get("USERPROFILE") or os.path.expanduser("~"))))))


def load_games():
    try:
        games = json.load(open(P("games.json"), encoding="utf-8"))
    except Exception as e:
        log("!! games.json could not be read:", e)
        games = []
    if os.environ.get("HUB_GAMES"):
        games = json.loads(os.environ["HUB_GAMES"])
    return games


# ======================= storage =======================
os.makedirs(P("data"), exist_ok=True)
db = sqlite3.connect(os.environ.get("HUB_DB") or P("data", "hub.db"), isolation_level=None, check_same_thread=False)
db.row_factory = sqlite3.Row
db.executescript("""
CREATE TABLE IF NOT EXISTS devices(hash TEXT PRIMARY KEY, label TEXT, created REAL, last_used REAL, expires REAL);
CREATE TABLE IF NOT EXISTS codes(id INTEGER PRIMARY KEY AUTOINCREMENT, hash TEXT, created REAL, expires REAL, tries INTEGER DEFAULT 0, used INTEGER DEFAULT 0, pending TEXT);
CREATE TABLE IF NOT EXISTS events(ts REAL, ip TEXT, what TEXT);
""")
q1 = lambda sql, *a: db.execute(sql, a).fetchone()
sha = lambda s: hashlib.sha256(s.encode()).hexdigest()


def event(ip, what):
    db.execute("INSERT INTO events VALUES(?,?,?)", (time.time(), ip, what[:200]))
    db.execute("DELETE FROM events WHERE ts < ?", (time.time() - 30 * 86400,))


SESSIONS = {}  # token -> expiry
HITS = {}


def limited(key, n, window):
    t = time.time()
    h = [x for x in HITS.get(key, []) if x > t - window]
    HITS[key] = h
    return len(h) >= n


def hit(key):
    HITS.setdefault(key, []).append(time.time())


def client_ip(request):
    return request.headers.get("CF-Connecting-IP") or request.remote or "?"


def is_https(request):
    return request.secure or request.headers.get("X-Forwarded-Proto", "").lower() == "https" or "https" in request.headers.get("CF-Visitor", "")


def set_cookie(resp, request, name, value, max_age):
    resp.set_cookie(name, value, httponly=True, samesite="Strict", secure=is_https(request), max_age=max_age, path="/")


def authed(request):
    t = request.cookies.get("hub")
    return bool(t and SESSIONS.get(t, 0) > time.time())


def trusted_device(request):
    t = request.cookies.get("hubdev")
    if not t:
        return False
    r = q1("SELECT * FROM devices WHERE hash=?", sha(t))
    if not r or r["expires"] < time.time():
        return False
    db.execute("UPDATE devices SET last_used=? WHERE hash=?", (time.time(), sha(t)))
    return True


def mask(e):
    name, _, dom = e.partition("@")
    return (name[:2] if len(name) > 2 else name[:1]) + "•••@" + dom


def device_label(request):
    ua = request.headers.get("User-Agent", "")
    for k, v in (("iPhone", "iPhone"), ("iPad", "iPad"), ("Android", "Android phone"), ("Windows", "Windows PC"), ("Macintosh", "Mac")):
        if k in ua:
            return v
    return "a browser"


# ======================= game admin clients =======================
class GameClient:
    def __init__(self, g):
        self.g = g
        self.base = g["admin"].rstrip("/")
        self.session = None

    async def http(self):
        if not self.session or self.session.closed:
            self.session = ClientSession(cookie_jar=CookieJar(unsafe=True), timeout=ClientTimeout(total=8))
        return self.session

    async def login(self):
        try:
            pw = open(expand(self.g["password_file"]), encoding="utf-8").read().strip()
        except OSError:
            raise RuntimeError(f"Can't read {self.g['name']}'s admin-password.txt (check password_file in hub\\games.json)")
        s = await self.http()
        async with s.post(self.base + "/login", json={"password": pw}) as r:
            if r.status != 200:
                raise RuntimeError(f"{self.g['name']} refused the admin password")

    async def call(self, method, path, body=None, query=None, retry=True):
        s = await self.http()
        async with s.request(method, self.base + path, json=body if method == "POST" else None, params=query) as r:
            if r.status == 401 and retry:
                await self.login()
                return await self.call(method, path, body, query, retry=False)
            try:
                data = await r.json(content_type=None)
            except Exception:
                data = {"ok": False, "error": f"{self.g['name']} answered with something unexpected ({r.status})"}
            return r.status, data


CLIENTS = {}


def client(gid):
    g = next((g for g in load_games() if g["id"] == gid), None)
    if not g:
        return None
    c = CLIENTS.get(gid)
    if not c or c.g != g:
        c = CLIENTS[gid] = GameClient(g)
    return c


async def game_status(g):
    c = client(g["id"])
    out = {k: g.get(k) for k in ("id", "name", "kind", "color", "site", "tagline")}
    try:
        st, d = await asyncio.wait_for(c.call("GET", "/api/overview"), 6)
        out["online"] = st == 200
        out["overview"] = d if st == 200 else None
        if st != 200:
            out["error"] = d.get("error") if isinstance(d, dict) else f"HTTP {st}"
    except Exception as e:
        out["online"] = False
        out["error"] = "Server isn't running" if "Connect" in type(e).__name__ or "refused" in str(e).lower() or isinstance(e, (asyncio.TimeoutError, OSError)) else str(e)
    return out


# ======================= web app =======================
@web.middleware
async def guard(request, handler):
    path = request.path
    if request.method == "POST" and request.headers.get("X-Hub") != "1":
        return web.json_response({"ok": False, "error": "Bad request"}, status=400)  # blocks cross-site form posts
    open_paths = ("/", "/manifest.json", "/icon.png", "/auth/login", "/auth/code", "/auth/me")
    if path not in open_paths and not authed(request):
        return web.json_response({"ok": False, "error": "Sign in", "code": "auth"}, status=401)
    try:
        resp = await handler(request)
    except web.HTTPException as e:
        resp = e
    resp.headers["X-Frame-Options"] = "DENY"
    resp.headers["Referrer-Policy"] = "no-referrer"
    resp.headers["X-Content-Type-Options"] = "nosniff"
    if path.startswith(("/api", "/g/", "/auth")):
        resp.headers["Cache-Control"] = "no-store"
    return resp


r = web.RouteTableDef()


@r.get("/")
async def index(request):
    return web.FileResponse(P("hub.html"), headers={"Cache-Control": "no-cache"})


@r.get("/manifest.json")
async def manifest(request):
    return web.json_response({"name": "SCODE Hub", "short_name": "SCODE Hub", "start_url": "/", "display": "standalone",
                              "background_color": "#0d0a1f", "theme_color": "#0d0a1f",
                              "icons": [{"src": "/icon.png", "sizes": "384x384", "type": "image/png"}]})


@r.get("/icon.png")
async def icon(request):
    return web.FileResponse(P("icon.png"))


@r.get("/auth/me")
async def me(request):
    return web.json_response({"ok": True, "authed": authed(request), "owner": mask(CFG["owner_email"]) if CFG["owner_email"] else None})


@r.post("/auth/login")
async def login(request):
    ip = client_ip(request)
    if limited(("pw", ip), 8, 900) or limited("pw-all", 30, 900):
        return web.json_response({"ok": False, "error": "Too many tries. Wait 15 minutes."}, status=429)
    d = await request.json()
    if not hmac.compare_digest(str(d.get("password", "")).strip().encode(), hub_password().encode()):
        hit(("pw", ip)); hit("pw-all")
        event(ip, "wrong password")
        return web.json_response({"ok": False, "error": "That's not the hub password."}, status=401)
    if trusted_device(request):
        return start_session(request, "signed in (trusted device)")
    if not CFG.get("owner_email"):
        return web.json_response({"ok": False, "error": "No owner email set. Run start-hub.bat on the PC to set it."}, status=503)
    if limited("codes", 10, 3600):
        return web.json_response({"ok": False, "error": "Too many codes this hour. Try again later."}, status=429)
    hit("codes")
    code = f"{secrets.randbelow(1000000):06d}"
    pending = secrets.token_urlsafe(24)
    db.execute("UPDATE codes SET used=1 WHERE used=0")
    db.execute("INSERT INTO codes(hash, created, expires, pending) VALUES(?,?,?,?)", (sha(pending + ":" + code), time.time(), time.time() + 600, sha(pending)))
    ok, err = await asyncio.to_thread(hub_mail.send, CFG["owner_email"], f"SCODE Hub sign-in code: {code}",
                                      f"Someone with your hub password is signing in to SCODE Hub on {device_label(request)}.\n\nCode: {code}\n\nIt works for 10 minutes. If this wasn't you, change hub\\hub-password.txt on the PC.",
                                      f'<p style="margin:0 0 14px">Someone with your hub password is signing in on <b>{device_label(request)}</b>. Your code:</p>'
                                      f'<div style="background:#8B5CF6;background:linear-gradient(135deg,#EC4899,#8B5CF6,#3B82F6);border-radius:16px;padding:18px 0;text-align:center;font-size:38px;font-weight:900;letter-spacing:10px;color:#fff;font-family:Consolas,Menlo,monospace">{code}</div>'
                                      f'<p style="margin:14px 0 0;color:#6b6880">It works for <b>10 minutes</b>. If this wasn\'t you, change <b>hub\\hub-password.txt</b> on the PC and restart the hub.</p>', CFG)
    if not ok:
        log("!! couldn't email the hub code:", err)
        return web.json_response({"ok": False, "error": "Couldn't send the email code. Check the hub window on the PC."}, status=503)
    event(ip, "code sent")
    resp = web.json_response({"ok": True, "needCode": True, "to": mask(CFG["owner_email"])})
    set_cookie(resp, request, "hubpend", pending, 900)
    return resp


@r.post("/auth/code")
async def code_route(request):
    ip = client_ip(request)
    pending = request.cookies.get("hubpend", "")
    d = await request.json()
    code = re.sub(r"\D", "", str(d.get("code", "")))
    row = q1("SELECT * FROM codes WHERE pending=? AND used=0 ORDER BY id DESC LIMIT 1", sha(pending)) if pending else None
    if not row or row["expires"] < time.time():
        return web.json_response({"ok": False, "error": "That code expired. Enter the password again for a new one."}, status=400)
    if row["tries"] >= 5:
        return web.json_response({"ok": False, "error": "Too many wrong codes. Enter the password again for a new one."}, status=400)
    if not hmac.compare_digest(row["hash"], sha(pending + ":" + code)):
        db.execute("UPDATE codes SET tries=tries+1 WHERE id=?", (row["id"],))
        event(ip, "wrong code")
        return web.json_response({"ok": False, "error": "That code isn't right."}, status=400)
    db.execute("UPDATE codes SET used=1 WHERE id=?", (row["id"],))
    dev = secrets.token_urlsafe(32)
    days = int(CFG.get("trusted_days") or 30)
    label = device_label(request)
    db.execute("INSERT INTO devices VALUES(?,?,?,?,?)", (sha(dev), label, time.time(), time.time(), time.time() + days * 86400))
    resp = start_session(request, f"new device trusted: {label}")
    set_cookie(resp, request, "hubdev", dev, days * 86400)
    resp.del_cookie("hubpend", path="/")
    asyncio.ensure_future(asyncio.to_thread(hub_mail.send, CFG["owner_email"], "New device signed in to SCODE Hub",
                                            f"{label} just signed in to SCODE Hub and will be trusted for {days} days. If this wasn't you, change hub\\hub-password.txt and use Sign out everywhere.",
                                            f"<p style='margin:0'><b>{label}</b> just signed in to SCODE Hub and will be trusted for {days} days.</p><p style='margin:12px 0 0;color:#6b6880'>If this wasn't you, change <b>hub\\hub-password.txt</b> on the PC and use <b>Sign out everywhere</b> in the hub.</p>", CFG))
    return resp


def start_session(request, why):
    t = secrets.token_urlsafe(32)
    SESSIONS[t] = time.time() + 12 * 3600
    event(client_ip(request), why)
    resp = web.json_response({"ok": True, "authed": True})
    set_cookie(resp, request, "hub", t, 12 * 3600)
    return resp


@r.post("/auth/logout")
async def logout(request):
    d = await request.json()
    SESSIONS.pop(request.cookies.get("hub", ""), None)
    resp = web.json_response({"ok": True})
    if d.get("everywhere"):
        SESSIONS.clear()
        db.execute("DELETE FROM devices")
    elif d.get("forget"):
        db.execute("DELETE FROM devices WHERE hash=?", (sha(request.cookies.get("hubdev", "")),))
    resp.del_cookie("hub", path="/")
    if d.get("forget") or d.get("everywhere"):
        resp.del_cookie("hubdev", path="/")
    return resp


@r.get("/api/status")
async def status(request):
    games = load_games()
    results = await asyncio.gather(*(game_status(g) for g in games))
    try:
        du = shutil.disk_usage(HERE)
        disk = {"free": du.free, "total": du.total}
    except Exception:
        disk = None
    devices = [dict(d) for d in db.execute("SELECT label, created, last_used, expires FROM devices ORDER BY last_used DESC").fetchall()]
    recent = [dict(e) for e in db.execute("SELECT * FROM events ORDER BY ts DESC LIMIT 12").fetchall()]
    return web.json_response({"ok": True, "hub": {"version": VERSION, "uptime": int(time.time() - START), "disk": disk,
                                                   "owner": mask(CFG["owner_email"]) if CFG.get("owner_email") else None,
                                                   "devices": devices, "events": recent, "now": time.time()},
                              "games": results})


@r.route("*", "/g/{gid}/{tail:api/.*}")
async def proxy(request):
    c = client(request.match_info["gid"])
    if not c:
        return web.json_response({"ok": False, "error": "No such game in games.json"}, status=404)
    tail = request.match_info["tail"]
    if request.method not in ("GET", "POST") or not re.fullmatch(r"api(/[A-Za-z0-9_\-@.]+)*", tail) or ".." in tail:
        return web.json_response({"ok": False, "error": "Bad path"}, status=400)
    body = None
    if request.method == "POST":
        try:
            body = await request.json()
        except Exception:
            body = {}
    try:
        st, d = await c.call(request.method, "/" + tail, body, dict(request.query))
    except Exception as e:
        return web.json_response({"ok": False, "error": f"{c.g['name']} isn't answering ({type(e).__name__}). Is its server window open?"}, status=502)
    if request.method == "POST":
        event(client_ip(request), f"{c.g['name']}: {tail[4:]}")
    return web.json_response(d, status=st)


def make_app():
    app = web.Application(middlewares=[guard], client_max_size=256 * 1024)
    app.add_routes(r)
    return app


async def main():
    hub_password()
    runner = web.AppRunner(make_app(), access_log=None)
    await runner.setup()
    await web.TCPSite(runner, "127.0.0.1", CFG["port"]).start()
    games = load_games()
    log(f"SCODE Hub v{VERSION} on http://127.0.0.1:{CFG['port']} · {len(games)} game{'s' if len(games) != 1 else ''}: " + ", ".join(g["name"] for g in games))
    if not hub_mail.email_password() and not os.environ.get("HUB_EMAIL_SINK"):
        log("!! No email-password.txt found, so login codes can't be emailed.")
    while True:
        await asyncio.sleep(3600)
        for t, exp in list(SESSIONS.items()):
            if exp < time.time():
                SESSIONS.pop(t, None)
        db.execute("DELETE FROM devices WHERE expires < ?", (time.time(),))
        db.execute("DELETE FROM codes WHERE created < ?", (time.time() - 86400,))


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass

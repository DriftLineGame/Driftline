"""
Starts SCODE Hub and its own private Cloudflare link, and emails you the link whenever it changes.
  1. first run: asks for the email that gets login codes (saved in hub\\config.json, never on GitHub)
  2. starts hub_server.py on 127.0.0.1:5070 (restarts it if it ever stops)
  3. starts a Cloudflare quick tunnel to it, prints the link and emails it to you
  4. watchdog: if the link has been dead for 15 minutes, starts a fresh one (and emails it)
The link is NOT pushed to GitHub: only you get it.
"""
import datetime, os, re, shutil, subprocess, sys, threading, time, urllib.request
import hub_mail

HERE = os.path.dirname(os.path.abspath(__file__))
CFG = hub_mail.load_config()
PORT = CFG["port"]
URL_RE = re.compile(r"https://[a-z0-9-]+\.trycloudflare\.com")
stop = threading.Event()
TUNNEL = {"proc": None, "url": None, "since": 0}


def say(msg):
    print(time.strftime("[%H:%M:%S] ") + msg, flush=True)


def ask_owner_email():
    if CFG.get("owner_email"):
        return
    print("\nSCODE Hub needs the email address that should get your login codes and new hub links.")
    print("Use one only you can read. It's saved in hub\\config.json on this PC, never on GitHub.\n")
    while True:
        e = input("Your email: ").strip()
        if re.fullmatch(r"[^@\s]+@[^@\s]+\.[A-Za-z]{2,}", e):
            break
        print("That doesn't look like an email address. Try again.")
    CFG["owner_email"] = e
    hub_mail.save_config(CFG)
    say(f"Saved. Login codes will go to {e}.")


def find_cloudflared():
    home = os.environ.get("USERPROFILE") or os.path.expanduser("~")
    for c in [CFG.get("cloudflared_path") or "", os.path.join(home, "tictactoe3", "server", "cloudflared.exe"),
              os.path.join(HERE, "cloudflared.exe"), shutil.which("cloudflared") or "",
              r"C:\Program Files (x86)\cloudflared\cloudflared.exe", r"C:\Program Files\cloudflared\cloudflared.exe"]:
        if c and os.path.isfile(c):
            return c
    return None


def publish(url):
    bar = "=" * 64
    print(f"\n{bar}\n  SCODE HUB LINK (private, just for you):  {url}\n{bar}\n", flush=True)
    last_path = os.path.join(HERE, "data", "last-link.txt")
    os.makedirs(os.path.dirname(last_path), exist_ok=True)
    try:
        last = open(last_path).read().strip()
    except OSError:
        last = ""
    open(last_path, "w").write(url)
    if url == last or not CFG.get("owner_email"):
        return
    when = datetime.datetime.now().strftime("%b %d, %I:%M %p")
    ok, err = hub_mail.send(CFG["owner_email"], "Your SCODE Hub link",
                            f"SCODE Hub started a new private link ({when}):\n\n{url}\n\nOpen it on your phone and add it to your home screen. Don't share it.",
                            f'<p style="margin:0 0 14px">The hub started a new private link ({when}). Tap it on your phone:</p>'
                            f'<p style="margin:0 0 16px"><a href="{url}" style="display:inline-block;background:#8B5CF6;background:linear-gradient(135deg,#EC4899,#8B5CF6,#3B82F6);color:#fff;text-decoration:none;font-weight:800;padding:13px 22px;border-radius:14px">Open SCODE Hub</a></p>'
                            f'<p style="margin:0;color:#6b6880;font-size:13px;word-break:break-all">{url}<br><br>The link changes when the PC restarts; a new one is emailed each time. Don\'t share it.</p>', CFG)
    say("Link emailed to you." if ok else f"Couldn't email the link ({err}). Copy it from above.")


def run_server():
    while not stop.is_set():
        say("Starting SCODE Hub…")
        p = subprocess.Popen([sys.executable, "-u", os.path.join(HERE, "hub_server.py")], cwd=HERE)
        while p.poll() is None and not stop.is_set():
            time.sleep(1)
        if stop.is_set():
            p.terminate()
            return
        say(f"Hub stopped (code {p.returncode}). Restarting in 5 s…")
        time.sleep(5)


def run_tunnel():
    exe = find_cloudflared()
    if not exe:
        say("!! Couldn't find cloudflared.exe (it's normally in tictactoe3\\server). The hub still works on this PC at http://127.0.0.1:%d" % PORT)
        return
    say(f"Using {exe}")
    while not stop.is_set():
        say("Starting the hub's private Cloudflare link…")
        p = subprocess.Popen([exe, "tunnel", "--no-autoupdate", "--url", f"http://localhost:{PORT}"],
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace", bufsize=1)
        TUNNEL["proc"], TUNNEL["url"] = p, None
        published = False
        tail = []
        for line in p.stdout:
            if stop.is_set():
                break
            tail = (tail + [line.strip()])[-6:]
            m = URL_RE.search(line)
            if m and not published:
                published = True
                TUNNEL["url"], TUNNEL["since"] = m.group(0), time.time()
                publish(m.group(0))
        if stop.is_set():
            p.terminate()
            return
        if not published:
            say(f"Cloudflare quit (code {p.wait()}). Its last words:")
            for t in tail:
                print("   cloudflared: " + t[:220], flush=True)
        say("Hub link stopped. Restarting in 10 s (a new link will be emailed)…")
        time.sleep(10)


def reachable(url, timeout=15):
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "SCODE-Hub-watchdog"}), timeout=timeout) as r:
            return 200 <= r.status < 400
    except Exception:
        return False


def run_watchdog():
    fails = 0
    while not stop.is_set():
        time.sleep(300)
        url, p = TUNNEL["url"], TUNNEL["proc"]
        if not url or not p or p.poll() is not None or time.time() - TUNNEL["since"] < 120:
            fails = 0
            continue
        if not reachable(f"http://127.0.0.1:{PORT}/auth/me", 5):
            fails = 0
            continue
        if reachable(url + "/auth/me"):
            fails = 0
            continue
        fails += 1
        if fails < 3:
            continue
        if not (reachable("https://www.cloudflare.com/cdn-cgi/trace") or reachable("https://www.google.com/generate_204")):
            fails = 2
            continue
        say("Watchdog: the hub link has been dead for 15 minutes. Starting a fresh one…")
        fails = 0
        try:
            p.terminate()
        except Exception:
            pass


if __name__ == "__main__":
    print("SCODE Hub launcher · Powered by SCODE\n", flush=True)
    ask_owner_email()
    for fn in (run_server, run_tunnel, run_watchdog):
        threading.Thread(target=fn, daemon=True).start()
        time.sleep(2)
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        say("Shutting down…")
        stop.set()
        time.sleep(2)

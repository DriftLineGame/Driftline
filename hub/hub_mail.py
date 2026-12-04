"""Email for SCODE Hub: login codes and new-link notices, sent from the same Gmail as the games."""
import os, smtplib, ssl, html, json, time
from email.message import EmailMessage
from email.utils import formataddr

HERE = os.path.dirname(os.path.abspath(__file__))


def load_config():
    path = os.path.join(HERE, "config.json")
    cfg = {"port": 5070, "owner_email": "", "email_from": "scodeai2026@gmail.com", "email_name": "SCODE Hub", "trusted_days": 30}
    if os.path.exists(path):
        try:
            cfg.update(json.load(open(path, encoding="utf-8")))
        except Exception as e:
            print("!! hub config.json could not be read:", e, flush=True)
    return cfg


def save_config(cfg):
    json.dump(cfg, open(os.path.join(HERE, "config.json"), "w", encoding="utf-8"), indent=2)


def email_password():
    home = os.environ.get("USERPROFILE") or os.path.expanduser("~")
    for path in (os.path.join(HERE, "email-password.txt"), os.path.join(home, "tictactoe3", "server", "email-password.txt"),
                 os.path.join(HERE, "..", "server", "email-password.txt")):
        try:
            v = open(path, encoding="utf-8").read().strip()
            if v:
                return v
        except OSError:
            pass
    return None


def page(title, body_html):
    return f"""<!DOCTYPE html><html><body style="margin:0;background:#f1f0fb;font-family:Segoe UI,Helvetica,Arial,sans-serif;color:#1f1b2e">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="padding:24px 10px"><tr><td align="center">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="max-width:460px;background:#fff;border-radius:22px;box-shadow:0 8px 30px rgba(80,50,160,.14)">
<tr><td style="border-radius:22px 22px 0 0;background:#8B5CF6;background:linear-gradient(90deg,#EC4899,#8B5CF6,#3B82F6);padding:20px 26px">
  <div style="font-size:24px;font-weight:900;color:#fff;letter-spacing:-.02em">SCODE Hub</div>
  <div style="font-size:13px;font-weight:700;color:#f3e8ff">Your game servers, from your phone</div></td></tr>
<tr><td style="padding:22px 26px 6px;font-size:20px;font-weight:900">{html.escape(title)}</td></tr>
<tr><td style="padding:6px 26px 24px;font-size:15px;line-height:1.55;color:#3a3550">{body_html}</td></tr>
<tr><td style="padding:14px 26px 20px;border-top:1px solid #eee8fb;text-align:center;font-size:12px;font-weight:800;color:#8B5CF6">Powered by SCODE</td></tr>
</table></td></tr></table></body></html>"""


def send(to, subject, text, body_html, cfg=None):
    """Blocking. Returns (ok, error)."""
    cfg = cfg or load_config()
    sink = os.environ.get("HUB_EMAIL_SINK")
    if sink:
        with open(sink, "a", encoding="utf-8") as f:
            f.write(json.dumps({"to": to, "subject": subject, "text": text, "ts": time.time()}) + "\n")
        return True, None
    pw = email_password()
    if not pw:
        return False, "no email-password.txt found"
    msg = EmailMessage()
    msg["Subject"], msg["To"] = subject, to
    msg["From"] = formataddr((cfg["email_name"], cfg["email_from"]))
    msg.set_content(text)
    msg.add_alternative(page(subject, body_html), subtype="html")
    try:
        with smtplib.SMTP_SSL("smtp.gmail.com", 465, context=ssl.create_default_context(), timeout=20) as s:
            s.login(cfg["email_from"], pw.replace(" ", ""))
            s.send_message(msg)
        return True, None
    except Exception as e:
        return False, str(e)[:200]

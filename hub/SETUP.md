# SCODE Hub: your phone admin for every game

One private page that lets you manage Driftline, Tic-Tac-Toe³ and future games from your phone.

## How it stays private
- The hub only listens on `127.0.0.1:5070`. The outside world reaches it only through its own Cloudflare link.
- That link is **emailed to you only**. It is never pushed to GitHub.
- Signing in needs the **hub password** plus a **6-digit code emailed to you**. A phone you sign in on is trusted for 30 days, so after that it only asks for the password.
- If the link ever leaks, the password and code still protect it. Use **Sign out everywhere** on the hub, or delete `hub\data\hub.db`, to forget every device.
- These files stay on the PC and are never on GitHub: `hub\config.json` (your email), `hub\hub-password.txt`, and `hub\data\`.

## First-time setup
1. Pull the latest code: `cd %USERPROFILE%\Driftline` and then `git pull`.
2. Restart the Driftline server window once so it picks up the new restart button.
3. Open the `hub` folder and double-click `start-hub.bat`.
4. Type the email that should get your login codes.
5. Write down the **hub password** it prints. It's also saved in `hub\hub-password.txt`.
6. Wait for the "SCODE Hub link" email, open it on your phone, and sign in.
7. Add it to your home screen:
   - iPhone: tap Share, then **Add to Home Screen**.
   - Android: tap the ⋮ menu, then **Add to Home screen**.
8. Double-click `install-autostart.bat` so the hub starts by itself when Windows starts.

## Adding a future game
Add an entry to `hub\games.json`:
```json
{ "id": "newgame", "name": "New Game", "kind": "generic", "color": "#22c55e",
  "tagline": "What it is", "admin": "http://127.0.0.1:PORT",
  "password_file": "%USERPROFILE%/newgame/server/admin-password.txt" }
```
The game's admin server needs three things:
- `POST /login` taking `{password}` and setting a cookie;
- `GET /api/overview` returning `{version, uptime, ...numbers}`;
- any other `/api/...` routes you want.

Restart the hub. Generic games show their overview numbers, and custom pages can be added in `hub.html`.

## Ports in use
| Port | What |
|------|------|
| 8765 | TTT game |
| 5050 | TTT admin |
| 8766 | Driftline game |
| 5051 | Driftline admin |
| 5070 | Hub |
| 11500 | SCODE AI |

Port 5060 is avoided because browsers block it.

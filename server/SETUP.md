# Driftline game server: setup (Windows)

Runs next to Tic-Tac-Toe³ on the same PC, on its own ports: **game 8766**, **admin 5051** (TTT³ keeps 8765/5050, SCODE AI keeps 11500).
Nothing secret goes on GitHub: `admin-password.txt`, `config.json`, `data\` and `backups\` are in `.gitignore`.
Since v4.0 Driftline sends email (sign-up codes, PIN resets, and the news/recaps/alerts players opt into) from the same Gmail account as
Tic-Tac-Toe³. It reuses TTT's app password automatically (`C:\Users\Administrator\tictactoe3\server\email-password.txt`), or put one in
`server\email-password.txt` (never on GitHub). Driftline sends at most **200 emails a day** (`"daily_email_limit"` in `server\config.json`) and always
keeps 40 of those free for sign-in codes. Gmail allows about 500 a day for the whole account, so set TTT³'s
`"daily_email_limit"` in `C:\Users\Administrator\tictactoe3\server\config.json` to **250** (it starts at 450).

## 1. Get the code (once)
```
cd %USERPROFILE%
git clone https://github.com/DriftLineGame/Driftline.git
cd Driftline\server
```
aiohttp is already installed for TTT³. If not: `python -m pip install -r requirements.txt`.
cloudflared is reused from `C:\Users\Administrator\tictactoe3\server\cloudflared.exe` automatically.

## 2. Copy everyone over from the old Firebase cloud (once, server closed)
Double-click **`migrate.bat`** (or `python migrate_from_firestore.py`). It prints how many players, battles,
listings and gift codes it copied. Safe to run again: players already here are skipped.

## 3. Start it
Double-click **`start-server.bat`**. The window shows the **admin password** (first run only, saved in
`admin-password.txt`), then a big **DRIFTLINE SERVER LINK**, then pushes `server.json` so the website finds the server.

## 4. Admin page
Double-click **`open-admin.bat`** (http://127.0.0.1:5051, this computer only). Shows players online, data used per day,
gift codes, PIN resets and backups. The same password is the in-game gift-code passcode for the `admin` account.

## 5. Email and the Mailbox (v4.0)
- The window says `Email: on (scodeai2026@gmail.com, up to 200 a day)` when it found the app password.
- **Announcements:** admin page → *Send an announcement*. It goes to every player's in-game Mailbox, and is emailed to players who turned on news.
- **Daily Catch** (Fish of the Day + yesterday's top anglers) goes out at 7 AM, **Weekly Recaps** on Mondays at 8 AM (`"daily_news_hour"`, `"weekly_recap_hour"` in config.json).
- Players manage their emails in Account › Email settings, and every optional email has an unsubscribe link.

## 6. Start by itself
Double-click **`install-autostart.bat`** (`remove-autostart.bat` undoes it).

## Day to day
- Off 11 PM to 7 AM is fine: the site says "Game servers are offline" and people keep fishing; their catches sync when it's back.
- Each start makes a new tunnel link and pushes it automatically.
- Watchdog: every 5 minutes the launcher checks the public link from outside. If it has been dead for 15 minutes (while the PC and internet work), it starts a fresh tunnel and pushes the new link by itself.
- Data: phones send only new catches, leaderboards come as totals, and bigger replies are gzipped. The admin page shows MB used per day.
- Backups: a dated copy of the database is saved in `server\backups` every day (last 14 kept).

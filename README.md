# Sovetimer – micro:bit + Raspberry Pi

## Start
```
cd ~/Desktop/WoT
.venv/bin/python server.py
```
Open `http://<pi-ip>:5000` on a phone on the same network (find the IP with `hostname -I`).

## Files
- `server.py` – web server + micro:bit connection over USB
- `web/` – **the website goes here** (`web/index.html` is the start page). Replace the test page.
- `settings.json` – saved sleep time
- `logg.csv` – all messages from the micro:bit
- `microbit_kode.ts` – the code on the micro:bit

## API for the website
All answers are JSON. If the website is placed in `web/`, use paths like `/api/status`.

### `GET /api/status`
```json
{"connected": true, "status": "aktiv", "hours": 8,
 "seconds_left": 27512, "pause_seconds_left": null,
 "last_event": {"time": "2026-12-02T14:44:13", "message": "PHONE_ON", "description": "..."}}
```
`status` is one of: `venter`, `aktiv`, `pause`, `nullstilt`, `ferdig`.

### Login (session name)
Only one session at a time. The name is never saved: it and the statistics are
forgotten when the session ends (logout, someone else logging in, or a server restart).
- `POST /api/login` with `{"username": "Tuva"}` → `{"username": "Tuva", "token": "..."}`.
  Any name with 2–20 letters, numbers, spaces, `-` or `_`. Throws out the session before.
- Send the token on the requests below: header `Authorization: Bearer <token>`.
- `POST /api/logout` → logs out and forgets the user's statistics.
- `GET /api/me` → `{"username": "tuva", "since": "..."}`
- Without a valid token these answer `401 {"error": "not_logged_in", "message": "..."}`.

### `GET /api/events?limit=50` (login needed)
The logged-in user's messages since they logged in, newest first: `[{"time": "...", "message": "PHONE_OFF", "description": "..."}]`

### `GET /api/settings` → `{"hours": 8}`

### `POST /api/settings` (login needed) with body `{"hours": 7.5}`
Changes the sleep time (0–24). It applies the next time the phone is put down.

```js
await fetch("/api/settings", {method: "POST",
  headers: {"Content-Type": "application/json"}, body: JSON.stringify({hours: 7.5})});
```

## Test mode vs real
`MS_PER_HOUR` in `server.py` must match `msPerTime` in the micro:bit code
(`10000` = test, `3600000` = real hours).

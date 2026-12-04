"""Web server + micro:bit connection on the Raspberry Pi.

- Talks to the micro:bit over the USB cable (same messages as before).
- Serves the website from the "web" folder (put the finished website there).
- Offers a JSON API that the website uses:

    GET  /api/status     -> current state, sleep hours, time left
    POST /api/login      -> {"username": "Tuva"} starts a session with that name, gives a
                            token, throws out the old session. The name is never saved.
    POST /api/logout     -> logs out, forgets the statistics
    GET  /api/me         -> who is logged in (needs the token)
    GET  /api/events     -> logged-in user's messages since login (needs the token)
    GET  /api/history    -> real events from logg.csv, the last ?days=7 days (Week tab)
    GET  /api/demo-history -> DEMO: a made-up year of nights built from logg.csv
    GET  /api/settings   -> {"hours": 8}
    POST /api/settings   -> send {"hours": 7.5} to change the sleep time

Run:  .venv/bin/python server.py
Open: http://<pi-address>:5000 in a browser on the same network.
"""
import csv
import glob
import json
import os
import random
import secrets
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path

import serial
from flask import Flask, jsonify, request, send_from_directory

HERE = Path(__file__).parent
WEB_DIR = HERE / "web"
LOG_FILE = HERE / "logg.csv"
SETTINGS_FILE = HERE / "settings.json"
PORT = int(os.environ.get("PORT", 5000))  # on a Mac: PORT=8000 (AirPlay uses 5000)

# Must match msPerTime in the micro:bit code (10000 = test mode, 3600000 = real hours)
MS_PER_HOUR = 10000
PAUSE_LIMIT_S = 30
# Must match VIS_TID in the micro:bit code: "nullstilt" goes back to "venter" after this
RESET_SHOW_S = 5

DESCRIPTIONS = {
    "PHONE_ON": "Telefonen lagt ned - sender tid",
    "PHONE_OFF": "Telefonen tatt opp - pause",
    "PHONE_BACK": "Telefonen lagt tilbake - fortsetter",
    "DONE": "Ferdig - godt sovet!",
    "RESET": "Nullstilt (pause for lang)",
}

lock = threading.Lock()


# ---------- settings (saved to settings.json so they survive a restart) ----------

def load_settings():
    if SETTINGS_FILE.exists():
        return json.loads(SETTINGS_FILE.read_text())
    return {"hours": 8}


def save_settings(settings):
    SETTINGS_FILE.write_text(json.dumps(settings, indent=2))


settings = load_settings()

# ---------- state, kept up to date from the micro:bit's messages ----------

state = {
    "connected": False,
    "status": "venter",       # venter, henter, aktiv, pause, nullstilt, ferdig
    "total_s": 0,             # length of this session in seconds
    "used_s": 0,              # seconds counted before the current run
    "running_since": None,    # time.time() when the timer last (re)started
    "pause_since": None,
    "reset_at": None,         # time.time() of the last RESET
}
events = []                   # newest last, capped below

# ---------- login (one user at a time, nothing kept after logout) ----------
# The logged-in user only lives in memory. Logging out, another user logging in,
# or the server restarting throws the user out and forgets their statistics.
session = None                # {"username", "token", "since", "events": [...]}


def current_user():
    """The session for the token in the request, or None."""
    token = request.headers.get("Authorization", "").removeprefix("Bearer ").strip()
    if session and token and secrets.compare_digest(token, session["token"]):
        return session
    return None


def not_logged_in():
    return jsonify(error="not_logged_in",
                   message="Someone else logged in" if session else "You are logged out"), 401


def log_event(message):
    now = datetime.now()
    print(f"[{now:%H:%M:%S}] {message:<11} {DESCRIPTIONS.get(message, '')}", flush=True)
    event = {"time": now.isoformat(timespec="seconds"), "message": message,
             "description": DESCRIPTIONS.get(message, "")}
    events.append(event)
    del events[:-200]
    if session:
        session["events"].append(event)
    new_file = not LOG_FILE.exists()
    with LOG_FILE.open("a", newline="") as f:
        writer = csv.writer(f)
        if new_file:
            writer.writerow(["tid", "melding"])
        writer.writerow([now.isoformat(timespec="seconds"), message])


def handle_message(message):
    now = time.time()
    with lock:
        log_event(message)
        if message == "PHONE_ON":
            state.update(status="aktiv", total_s=settings["hours"] * MS_PER_HOUR / 1000,
                         used_s=0, running_since=now, pause_since=None)
        elif message == "PHONE_OFF" and state["running_since"]:
            state["used_s"] += now - state["running_since"]
            state.update(status="pause", running_since=None, pause_since=now)
        elif message == "PHONE_BACK":
            state.update(status="aktiv", running_since=now, pause_since=None)
        elif message == "DONE":
            state.update(status="ferdig", running_since=None, pause_since=None)
        elif message == "RESET":
            state.update(status="nullstilt", used_s=0, running_since=None, pause_since=None,
                         reset_at=now)


def serial_loop():
    """Runs in the background: read the micro:bit, answer PHONE_ON with the hours."""
    while True:
        ports = sorted(glob.glob("/dev/ttyACM*"))
        if not ports:
            state["connected"] = False
            time.sleep(2)
            continue
        try:
            with serial.Serial(ports[0], 115200, timeout=1) as mb:
                state["connected"] = True
                print(f"micro:bit koblet til på {ports[0]}", flush=True)
                while True:
                    line = mb.readline().decode(errors="replace").strip()
                    if not line:
                        continue
                    if line == "PHONE_ON":
                        mb.write(f"{settings['hours']:g}\n".encode())
                    handle_message(line)
        except serial.SerialException:
            state["connected"] = False
            print("Mistet kontakten med micro:bit, prøver igjen...", flush=True)
            time.sleep(2)


# ---------- web server ----------

app = Flask(__name__)


@app.after_request
def allow_other_sites(response):
    # Lets a website hosted somewhere else (or opened from a file) use this API.
    response.headers["Access-Control-Allow-Origin"] = "*"
    response.headers["Access-Control-Allow-Headers"] = "Content-Type, Authorization"
    response.headers["Access-Control-Allow-Methods"] = "GET, POST, OPTIONS"
    return response


@app.get("/api/status")
def api_status():
    with lock:
        # Same as the micro:bit screen: "nullstilt" only shows for a few seconds
        if state["status"] == "nullstilt" and time.time() - state["reset_at"] >= RESET_SHOW_S:
            state["status"] = "venter"
        used = state["used_s"]
        if state["running_since"]:
            used += time.time() - state["running_since"]
        left = max(0, state["total_s"] - used) if state["status"] in ("aktiv", "pause") else 0
        pause_left = None
        if state["status"] == "pause" and state["pause_since"]:
            pause_left = max(0, PAUSE_LIMIT_S - (time.time() - state["pause_since"]))
        last = events[-1] if events else None
        return jsonify(
            connected=state["connected"],
            status=state["status"],
            hours=settings["hours"],
            # seconds of "real" time left (converted like the OLED screen does)
            seconds_left=round(left * 3600000 / MS_PER_HOUR),
            pause_seconds_left=None if pause_left is None else round(pause_left),
            last_event=last,
        )


@app.route("/api/login", methods=["POST", "OPTIONS"])
def api_login():
    if request.method == "OPTIONS":
        return "", 204
    """Start a session with any name. It isn't saved anywhere: it's forgotten when
    the session ends. A new session throws out the old one."""
    global session
    if request.method == "OPTIONS":
        return "", 204
    name = str((request.get_json(silent=True) or {}).get("username", "")).strip()
    if not 2 <= len(name) <= 20 or not all(c.isalnum() or c in " _-" for c in name):
        return jsonify(error="invalid_name",
                       message="Use 2–20 letters, numbers, spaces, - or _"), 400
    with lock:
        if session:
            print(f"{session['username']} ble kastet ut", flush=True)
        session = {"username": name, "token": secrets.token_urlsafe(24),
                   "since": datetime.now().isoformat(timespec="seconds"), "events": []}
        print(f"{name} logget inn", flush=True)
        return jsonify(username=name, token=session["token"], since=session["since"])


@app.route("/api/logout", methods=["POST", "OPTIONS"])
def api_logout():
    global session
    if request.method == "OPTIONS":
        return "", 204
    with lock:
        if current_user():
            print(f"{session['username']} logget ut", flush=True)
            session = None          # forget the user and their statistics
    return jsonify(ok=True)


@app.get("/api/me")
def api_me():
    with lock:
        user = current_user()
        if not user:
            return not_logged_in()
        return jsonify(username=user["username"], since=user["since"])


@app.get("/api/events")
def api_events():
    """Only the logged-in user's events, since they logged in. Newest first."""
    limit = request.args.get("limit", default=50, type=int)
    with lock:
        user = current_user()
        if not user:
            return not_logged_in()
        return jsonify(list(reversed(user["events"]))[:limit])


@app.get("/api/history")
def api_history():
    """REAL history for the Week tab: every event in logg.csv from the last ?days=7 days.
    The log belongs to the device, not to a user, so nobody is remembered. Newest first,
    same format as /api/events."""
    days = request.args.get("days", default=7, type=int)
    with lock:
        if not current_user():
            return not_logged_in()
    if not LOG_FILE.exists():
        return jsonify([])
    since = datetime.now() - timedelta(days=days)
    history = []
    with LOG_FILE.open(newline="") as f:
        for row in csv.DictReader(f):
            if datetime.fromisoformat(row["tid"]) >= since:
                history.append({"time": row["tid"], "message": row["melding"],
                                "description": DESCRIPTIONS.get(row["melding"], "")})
    return jsonify(list(reversed(history)))


@app.get("/api/demo-history")
def api_demo_history():
    """DEMO DATA for the Week/Month/Year tabs: a made-up year of nights.

    Each past night (some are skipped) gets a random real session from logg.csv,
    moved to that evening. If logg.csv has no sessions yet, a made-up session is
    used instead, so Week/Month/Year always have something to show. The same night
    always gets the same session, so the numbers don't jump around when the page
    refreshes. Newest first, same format as /api/events."""
    with lock:
        if not current_user():
            return not_logged_in()
        goal_hours = settings["hours"]
    sessions = sessions_from_log()
    fake = []
    today = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
    for days_ago in range(1, 366):
        night = today - timedelta(days=days_ago)
        rng = random.Random(night.date().isoformat())
        if rng.random() < 0.15:                  # no session that night
            continue
        session_events = rng.choice(sessions) if sessions else made_up_session(rng, goal_hours)
        bedtime = night + timedelta(hours=22, minutes=rng.randrange(120))
        first = session_events[0][0]
        for t, message in session_events:
            fake.append({"time": (bedtime + (t - first)).isoformat(timespec="seconds"),
                         "message": message, "description": DESCRIPTIONS.get(message, "")})
    fake.sort(key=lambda e: e["time"], reverse=True)
    return jsonify(fake)


def made_up_session(rng, goal_hours):
    """One made-up session as [(time, message)], following the micro:bit's rules: the
    timer pauses while the phone is picked up, coming back within PAUSE_LIMIT_S keeps
    going, staying away longer resets. About 60 % of the nights reach the goal."""
    goal_s = goal_hours * MS_PER_HOUR / 1000      # phone-down time needed (real seconds)
    t = datetime(2000, 1, 1)                      # moved to the right evening by the caller
    events = [(t, "PHONE_ON")]
    done = rng.random() < 0.6
    pickups = int(rng.random() * rng.random() * 5) + (0 if done else 1)
    # gave up: somewhere between 10 % and 95 % of the goal
    span = goal_s if done else goal_s * (0.1 + rng.random() * 0.85)
    down = 0.0
    for i in range(pickups):
        last = not done and i == pickups - 1
        step = span / (pickups + 1 if done else pickups) * (0.6 + rng.random() * 0.6)
        nxt = span if last else min(down + step, span * 0.95)
        t += timedelta(seconds=nxt - down)
        down = nxt
        events.append((t, "PHONE_OFF"))
        if last:
            t += timedelta(seconds=PAUSE_LIMIT_S)
            events.append((t, "RESET"))
            return events
        t += timedelta(seconds=rng.uniform(3, PAUSE_LIMIT_S - 5))
        events.append((t, "PHONE_BACK"))
    t += timedelta(seconds=goal_s - down)
    events.append((t, "DONE"))
    return events


def sessions_from_log():
    """Complete sessions in logg.csv: PHONE_ON ... DONE or RESET, as [(time, message)]."""
    if not LOG_FILE.exists():
        return []
    sessions, current = [], None
    with LOG_FILE.open(newline="") as f:
        for row in csv.DictReader(f):
            t, message = datetime.fromisoformat(row["tid"]), row["melding"]
            if message == "PHONE_ON":
                current = [(t, message)]
            elif current:
                current.append((t, message))
                if message in ("DONE", "RESET"):
                    sessions.append(current)
                    current = None
    return sessions


@app.route("/api/settings", methods=["GET", "POST", "OPTIONS"])
def api_settings():
    if request.method == "OPTIONS":
        return "", 204
    if request.method == "POST":
        with lock:
            if not current_user():
                return not_logged_in()
        data = request.get_json(silent=True) or {}
        try:
            hours = float(data["hours"])
        except (KeyError, TypeError, ValueError):
            return jsonify(error='Send JSON like {"hours": 8}'), 400
        if not 0 < hours <= 24:
            return jsonify(error="hours must be between 0 and 24"), 400
        with lock:
            settings["hours"] = hours
            save_settings(settings)
        print(f"Ny sovetid: {hours:g} timer", flush=True)
    # ms_per_hour lets the website turn real time into goal hours (test mode is faster)
    return jsonify({**settings, "ms_per_hour": MS_PER_HOUR})


@app.get("/")
@app.get("/<path:path>")
def website(path="index.html"):
    return send_from_directory(WEB_DIR, path)


if __name__ == "__main__":
    threading.Thread(target=serial_loop, daemon=True).start()
    app.run(host="0.0.0.0", port=PORT)

"""Web server + micro:bit connection on the Raspberry Pi.

- Talks to the micro:bit over the USB cable (same messages as before).
- Serves the website from the "web" folder (put the finished website there).
- Offers a JSON API that the website uses:

    GET  /api/status     -> current state, sleep hours, time left
    GET  /api/events     -> recent messages from the micro:bit (newest first)
    GET  /api/settings   -> {"hours": 8}
    POST /api/settings   -> send {"hours": 7.5} to change the sleep time

Run:  .venv/bin/python server.py
Open: http://<pi-address>:5000 in a browser on the same network.
"""
import csv
import glob
import json
import threading
import time
from datetime import datetime
from pathlib import Path

import serial
from flask import Flask, jsonify, request, send_from_directory

HERE = Path(__file__).parent
WEB_DIR = HERE / "web"
LOG_FILE = HERE / "logg.csv"
SETTINGS_FILE = HERE / "settings.json"
PORT = 5000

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


def log_event(message):
    now = datetime.now()
    print(f"[{now:%H:%M:%S}] {message:<11} {DESCRIPTIONS.get(message, '')}", flush=True)
    events.append({"time": now.isoformat(timespec="seconds"), "message": message,
                   "description": DESCRIPTIONS.get(message, "")})
    del events[:-200]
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
    response.headers["Access-Control-Allow-Headers"] = "Content-Type"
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


@app.get("/api/events")
def api_events():
    limit = request.args.get("limit", default=50, type=int)
    with lock:
        return jsonify(list(reversed(events))[:limit])


@app.route("/api/settings", methods=["GET", "POST", "OPTIONS"])
def api_settings():
    if request.method == "POST":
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
    return jsonify(settings)


@app.get("/")
@app.get("/<path:path>")
def website(path="index.html"):
    return send_from_directory(WEB_DIR, path)


if __name__ == "__main__":
    threading.Thread(target=serial_loop, daemon=True).start()
    app.run(host="0.0.0.0", port=PORT)

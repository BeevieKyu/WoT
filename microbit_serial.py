"""Talk to the micro:bit over the USB cable.

The micro:bit sends:   PHONE_ON, PHONE_OFF, PHONE_BACK, DONE, RESET
The Pi answers PHONE_ON with the number of hours (e.g. "8").

Every message is printed and saved to logg.csv.

Run:  .venv/bin/python microbit_serial.py          (8 hours)
      .venv/bin/python microbit_serial.py 7.5      (7.5 hours)
"""
import csv
import glob
import sys
import time
from datetime import datetime
from pathlib import Path

import serial

HOURS = float(sys.argv[1]) if len(sys.argv) > 1 else 8
LOG_FILE = Path(__file__).with_name("logg.csv")

DESCRIPTIONS = {
    "PHONE_ON": "Telefonen lagt ned - sender tid",
    "PHONE_OFF": "Telefonen tatt opp - pause",
    "PHONE_BACK": "Telefonen lagt tilbake - fortsetter",
    "DONE": "Ferdig - godt sovet!",
    "RESET": "Nullstilt (pause for lang)",
}


def find_port():
    ports = sorted(glob.glob("/dev/ttyACM*"))
    if not ports:
        sys.exit("Fant ingen micro:bit. Er USB-kabelen koblet til?")
    return ports[0]


def log(message):
    now = datetime.now()
    print(f"[{now:%H:%M:%S}] {message:<11} {DESCRIPTIONS.get(message, '')}", flush=True)
    new_file = not LOG_FILE.exists()
    with LOG_FILE.open("a", newline="") as f:
        writer = csv.writer(f)
        if new_file:
            writer.writerow(["tid", "melding"])
        writer.writerow([now.isoformat(timespec="seconds"), message])


def main():
    port = find_port()
    while True:
        try:
            with serial.Serial(port, 115200, timeout=1) as mb:
                print(f"Koblet til {port}. Timer: {HOURS:g}. Ctrl+C for å stoppe.")
                while True:
                    line = mb.readline().decode(errors="replace").strip()
                    if not line:
                        continue
                    log(line)
                    if line == "PHONE_ON":
                        mb.write(f"{HOURS:g}\n".encode())
        except serial.SerialException:
            print("Mistet kontakten med micro:bit, prøver igjen om 2 sek...")
            time.sleep(2)
            port = find_port()


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nStoppet.")

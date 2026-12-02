"""Connect to a BBC micro:bit over Bluetooth LE and print the data it sends.

Supports these micro:bit Bluetooth services (whichever your program enables):
  - UART        -> text sent with "bluetooth uart write string/line"
  - Temperature -> temperature in degrees C
  - Buttons     -> button A / B presses

Run:  .venv/bin/python microbit_receive.py
"""
import asyncio
import sys
from datetime import datetime

from bleak import BleakClient, BleakScanner

# micro:bit characteristic UUIDs
UART_TX = "6e400002-b5a3-f393-e0a9-e50e24dcca9e"      # micro:bit -> Pi
TEMPERATURE = "e95d9250-251d-470a-a062-fa1922dfa9a8"
BUTTON_A = "e95dda90-251d-470a-a062-fa1922dfa9a8"
BUTTON_B = "e95dda91-251d-470a-a062-fa1922dfa9a8"

BUTTON_STATES = {0: "released", 1: "pressed", 2: "long press"}


def log(msg):
    print(f"[{datetime.now():%H:%M:%S}] {msg}", flush=True)


def on_uart(_, data: bytearray):
    log(f"UART: {data.decode(errors='replace').rstrip()}")


def on_temperature(_, data: bytearray):
    log(f"Temperature: {int.from_bytes(data[:1], 'little', signed=True)} C")


def make_button_handler(name):
    def handler(_, data: bytearray):
        log(f"Button {name}: {BUTTON_STATES.get(data[0], data[0])}")
    return handler


HANDLERS = {
    UART_TX: ("UART", on_uart),
    TEMPERATURE: ("Temperature", on_temperature),
    BUTTON_A: ("Button A", make_button_handler("A")),
    BUTTON_B: ("Button B", make_button_handler("B")),
}


async def find_microbit():
    log("Scanning for a micro:bit (10 s)...")
    devices = await BleakScanner.discover(timeout=10)
    for d in devices:
        if d.name and "micro:bit" in d.name:
            return d
    return None


async def main():
    device = await find_microbit()
    if device is None:
        log("No micro:bit found. Is it running a Bluetooth program and nearby?")
        sys.exit(1)

    log(f"Found {device.name} ({device.address}), connecting...")
    disconnected = asyncio.Event()

    async with BleakClient(device, disconnected_callback=lambda _: disconnected.set()) as client:
        log("Connected.")
        available = {c.uuid.lower() for s in client.services for c in s.characteristics}

        subscribed = []
        for uuid, (name, handler) in HANDLERS.items():
            if uuid in available:
                await client.start_notify(uuid, handler)
                subscribed.append(name)

        if not subscribed:
            log("Connected, but none of the supported services are enabled on the micro:bit.")
            log("Services it offers: " + ", ".join(s.uuid for s in client.services))
            return

        log(f"Listening for: {', '.join(subscribed)}  (Ctrl+C to stop)")
        await disconnected.wait()
        log("micro:bit disconnected.")


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("\nStopped.")

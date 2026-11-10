# Passat Pi dash

A Raspberry Pi on the 2013 Passat TDI diagnostic plug. It logs the drive on the Pi and serves a fuel report in a browser. The page stays on the Pi. It does not need the internet.

This is separate from the laptop monitor. It uses the same OBD formulas and the same CSV columns.

## Wiring

OBD plug, classic CAN at 500 kbit/s:

- CANH to pin 6
- CANL to pin 14
- Ground to pin 5

Leave pin 16 (+12 V) disconnected. Leave the adapter's 5 V pin open. If the adapter has a termination switch, leave it off. The car already terminates the bus.

On the Pi, a CANable with candleLight firmware comes up as `can0`:

```bash
sudo ip link set can0 up type can bitrate 500000
```

SLCAN firmware uses a serial port instead. Pass `--interface slcan --channel /dev/ttyACM0`.

## Run

```bash
python3 -m pi_dash --log --interface socketcan --channel can0
```

Open `http://<pi>:8765/` from a phone on the same Wi-Fi, or from the Pi itself. To show a log that was already recorded:

```bash
python3 -m pi_dash --csv logs/drive_example.csv
```

The logger only requests engine data. It does not move windows, clear codes, or write a module.

## What the report uses

Speed, fuel rate, engine load, coolant, and exhaust temperature. A hard load burns more fuel than staying at highway speed on this car. The page says so when the log shows it.

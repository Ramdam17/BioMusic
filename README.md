# BioMusic — single-note fork, BLE transport

**Turn living organisms into musical instruments.**

BioMusic is a real-time biosensor-to-MIDI bridge. On this branch (`single-note-ble`), a **single capacitive sensor** on a wireless Adafruit Feather drives a **MIDI note stream**: the calibrated sensor value selects a scale-quantized pitch (e.g. D minor pentatonic over C2–C6) played into Logic Pro X. Touch and proximity become melody — with no cable between the electrode and the Mac.

> The USB-serial version of this pipeline lives on `single-note`; the 3-sensor / MIDI CC version lives on `main`. Both transports remain available here via `--source`.

---

## How It Works

```
                        ┌──────────────────────┐
                        │     LIVING THINGS     │
                        │  (plants & humans)    │
                        └──────┬───────────────┘
                               │ bioelectric contact
                               ▼
┌──────────────────────────────────────────────────────────┐
│            FEATHER 32U4 BLUEFRUIT LE                     │
│                                                          │
│   A1 (reference) ──────── 10M Ohm ──────── A0 (sensor)  │
│                                                          │
│   CapacitiveSensor library → EMA smoothing (λ=0.1)      │
│   Bluefruit LE module (nRF51) driven by AT over SPI      │
│   Notifies uint16 LE on 0xFFF1 of service 0xFFF0 @ 30 Hz │
└──────────────────────┬───────────────────────────────────┘
                       │ BLE notify (FFF0 / FFF1)
                       ▼
┌──────────────────────────────────────────────────────────┐
│                   PYTHON BRIDGE                          │
│                                                          │
│   BLEReader → piecewise_map(a,b,c,d) → EMA → NOTE       │
│                                                          │
│   Zones:  raw < a       → value 0        → note OFF      │
│           a ≤ raw < b   → value ∈ [0,48]  (proximity)    │
│           b ≤ raw < c   → value = 48      (dead zone)    │
│           c ≤ raw < d   → value ∈ [48,127] (touch)       │
│           raw ≥ d       → value = 127     (saturated)    │
│                                                          │
│   value 1–127 → pitch in the scale pool (note_min..max) │
│   note_off(old) + note_on(new, fixed velocity) on change│
│   BLE stale > 1 s → value 0 → note released (no hang)   │
│                                                          │
│   Virtual MIDI port: "BioMusic"                          │
│   Web UI: http://localhost:8765 (FastAPI + WebSocket)    │
└──────────────────────┬───────────────────────────────────┘
                       │ MIDI notes
                       ▼
┌──────────────────────────────────────────────────────────┐
│                  LOGIC PRO X                             │
│                                                          │
│   Software Instrument track, MIDI input "BioMusic"       │
│   Channel + scale + range set in config/note_mapping.yaml│
└──────────────────────────────────────────────────────────┘
```

## Wiring Diagram

A **10 MΩ resistor** connects A1 (reference) to A0 (sense). A wire extends from A0 to a conductive surface (foil, plant electrode, skin contact pad). The onboard Bluefruit module occupies pins 8 (CS), 7 (IRQ) and 4 (RST) — no conflict with the analog pins.

```
         Feather 32u4 Bluefruit LE
            ┌──────────────────┐
            │                  │
            │  A0   ●─────────┼──── 10MΩ ────┐
            │                  │              │
            │  A1   ●─────────┼──────────────┘  (reference)
            │                  │
            │  GND  ●         │
            │  BAT  ●         │  LiPo for untethered use
            └──────────────────┘
                   │
              USB (power / flashing only — data goes over BLE)

     From A0 ──→ wire to Plant / Human
```

> **Why megohm-range resistance?** Higher resistance = more sensitivity to proximity (body capacitance at distance). Standard capacitive touch uses 1–10 MΩ; the high value favors proximity detection range for living organisms.

## BLE Transport

The board is a BLE peripheral; the Python bridge is the central. Discovery is by
**service UUID**, so no MAC address needs hardcoding.

| Item | Value |
|---|---|
| Service | `0xFFF0` → `0000fff0-0000-1000-8000-00805f9b34fb` |
| Characteristic | `0xFFF1` → `0000fff1-0000-1000-8000-00805f9b34fb` |
| Properties | Read + Notify (`0x12`) |
| Payload | `uint16` little-endian, 2 bytes |
| Device name | `BioMusic` (fallback filter) |
| Rate | ~30 Hz, matching the bridge loop |

Settings live in `config/ble.yaml`:

```yaml
ble:
  service_uuid: "0000fff0-0000-1000-8000-00805f9b34fb"
  char_uuid: "0000fff1-0000-1000-8000-00805f9b34fb"
  device_name: BioMusic
  scan_timeout_s: 10.0
  stale_timeout_s: 1.0       # beyond this, read() returns 0 -> note off
  reconnect_delay_s: 2.0
```

**Link loss releases the note.** If no notification arrives within
`stale_timeout_s`, the reader returns 0, which the pipeline already maps to
`note_off`. A dead battery or a walk out of range produces silence, never a note
sustaining forever in Logic. The reader then reconnects on its own.

### Power and grounding — this determines whether the sensor works at all

Capacitive sensing measures capacitance between the sense pin and the board's
ground. Touching the electrode adds the body's capacitance *to earth*, so the
board's ground reference decides whether that addition is measurable. Measured
on this hardware:

| Ground reference | Idle | Touch | Works? |
|---|---|---|---|
| USB to the Mac (earth-referenced) | ~1 000 | rises clearly | yes |
| USB to a mains charger (transformer) | ~2 240 | ~5 060 (+362 %) | yes |
| **LiPo battery (fully floating)** | **~38 300** | **no change at all** | **no** |

On battery the board's ground floats: body and board float together, so the
touch couples them but there is no large reference left to measure against. The
reading sits on a huge floating offset that the body cannot move. **No
calibration can fix this** — there is no signal to calibrate.

To run untethered, give the body a path to the board's ground: a **second
electrode wired to GND** (foil pad, metal strip, wristband) that the performer
also contacts. The body then becomes part of the measured circuit, which is the
standard arrangement for battery-powered capacitive instruments. With a plant,
hold the GND pad in one hand and touch the plant with the other.

Note that thresholds are **not portable between power configurations** — each
reference gives a different baseline, so recalibrate after changing how the
board is powered.

### Troubleshooting

- **The board is never found.** First suspect is a missing
  `AT+GAPSETADVDATA` in the firmware. On Bluefruit AT firmware a custom service
  UUID does *not* reach the advertisement packet by itself, so a central
  filtering by service UUID cannot see the board at all.
- **`Option Error: DATATYPE=...` when flashing.** Older module firmware (0.6.7,
  shipped 2015) has no `DATATYPE` parameter on `AT+GATTADDCHAR`. Omit it — the
  default byte-array behaviour is what this design wants anyway.
- **Sluggish response.** The capacitive read dominates the loop, not BLE:
  `capacitiveSensor(30)` costs ~40 ms against ~9 ms for an AT round-trip. Lower
  `CS_SAMPLES` in the firmware to trade a little noise for latency.

## Note Mapping

`config/note_mapping.yaml` defines the sensor → note behavior:

```yaml
track:
  name: bio
  midi_channel: 1        # 1-based (Logic convention)
  note_min: C2
  note_max: C6
  velocity: 100          # fixed note_on velocity (1-127)
  scale:
    root: D
    name: minor_pentatonic   # dorian, minor_pentatonic, natural_minor, major
```

The calibrated value (1–127) indexes linearly into the pool of scale notes within `[note_min, note_max]`. The idle zone (value 0) releases the note. Notes are strictly monophonic: `note_off(previous)` then `note_on(new)`. On shutdown, the bridge sends All Notes Off (CC 123) — no stuck notes.

## Calibration UI

The web-based calibration interface runs at `http://localhost:8765` and provides:

- **Real-time waveform** for the sensor (10-second rolling window)
- **Draggable threshold lines** (a, b, c, d) directly on the waveform
- **Current note display** (e.g. `E3`) + calibrated value (0–127)
- **Zone indicator** (IDLE / PROXIMITY / DEAD ZONE / TOUCH / SATURATED)
- **Max override** — lock the Y-axis scale or let it auto-expand
- **10 reactive WebGL shaders** driven by the calibrated value in real time
- **Save/Load** calibration profiles to `config/calibration.yaml`

---

## Quickstart

### Prerequisites

- **Hardware:** Adafruit Feather 32u4 Bluefruit LE + 10 MΩ resistor + electrode (foil, wire to plant); optional LiPo for untethered use
- **Software:** Python 3.14+, [uv](https://docs.astral.sh/uv/), Logic Pro X (macOS)
- **Arduino:** Install [CapacitiveSensor](https://github.com/PaulStoffregen/CapacitiveSensor) and [Adafruit_BluefruitLE_nRF51](https://github.com/adafruit/Adafruit_BluefruitLE_nRF51), then flash `resources/arduino/ble_capacitive/ble_capacitive.ino`

### Install

```bash
git clone https://github.com/<your-username>/BioMusic.git
cd BioMusic
git checkout single-note-ble
uv sync
```

### Run

```bash
# Wireless Feather over BLE (default) — discovers the board by service UUID
uv run python scripts/launch.py --ui

# Simulated sensor (no hardware)
uv run python scripts/launch.py --source sim --ui

# USB-tethered Arduino (auto-detects the port)
uv run python scripts/launch.py --source serial --ui
```

Then open `http://localhost:8765` for the calibration UI.

### Logic Pro X setup

1. Preferences → MIDI → Inputs: enable **BioMusic**
2. Create a **Software Instrument** track (e.g. a synth or sampler)
3. Set the track's MIDI input to "BioMusic" and the channel from `note_mapping.yaml`
4. Record-arm the track — touching the sensor plays notes directly

---

## Project Structure

```
BioMusic/
├── config/
│   ├── calibration.yaml       # a/b/c/d thresholds + max_override
│   ├── note_mapping.yaml      # MIDI channel, note range, scale, velocity
│   ├── ble.yaml               # service/char UUIDs, scan + staleness timeouts
│   └── cc_mapping.yaml        # (legacy, used by main-branch CC scripts)
├── resources/
│   ├── arduino/
│   │   ├── ble_capacitive/            # BLE peripheral firmware (this branch)
│   │   └── single_capacitive_serial/  # USB serial reference sketch
│   └── logicprox/             # Logic Pro X project files
├── scripts/
│   ├── launch.py              # Unified launcher (sim/serial, UI, PID mgmt)
│   ├── arduino_cc_bridge.py   # (legacy) serial → MIDI CC bridge
│   └── midi_cc_bridge.py      # (legacy) simulator → MIDI CC bridge
├── src/biomusic/
│   ├── calibration.py         # Piecewise a/b/c/d → 0-127 mapping + YAML I/O
│   ├── ble_reader.py          # BLE central (bleak) + staleness-to-silence
│   ├── note_sender.py         # EMA smoothing + scale-quantized MIDI notes
│   ├── cc_sender.py           # (legacy) EMA smoothing + MIDI CC output
│   ├── scales.py              # Musical scales + note name ↔ MIDI number
│   ├── serial_reader.py       # Arduino USB serial auto-detect + parsing
│   ├── sensor_sim.py          # Perlin noise sensor simulator
│   ├── web_server.py          # FastAPI + WebSocket calibration server
│   └── static/index.html      # Calibration UI (WebGL shaders, waveform)
└── pyproject.toml             # uv project config
```

## Signal Processing Pipeline

```
BLE uint16 (LE) ──→ piecewise_map(a,b,c,d) ──→ value (0–127)
                                                     │
                                                     ▼
                                            EMA smoothing (α=0.15)
                                                     │
                                                     ▼
                                   value 0    → note_off (silence)
                                   value 1–127 → pool[round((v-1)/126·(N-1))]
                                                     │
                                                     ▼
                                   pitch changed? → note_off(old) + note_on(new)
                                   (dedup: silent while pitch holds)
```

Values arrive by BLE notification into a cache that the bridge loop samples; a
stale cache reads as 0, so link loss releases the note. The **piecewise
mapping** is scale-agnostic — it works with any sensor range (0–1023, 0–16000, etc.) as long as the a/b/c/d thresholds are calibrated to match. Quantizing to a musical scale means each pitch covers a band of the 0–127 range, which adds natural stability on top of the EMA smoothing.

## References

- Frey, J. (2016). Émersions sensorielles. *CORPS : Revue Interdisciplinaire*, 13, Le Corps du Rock et Arts immersifs. [hal-01288542](https://inria.hal.science/hal-01288542/document)
- Arduino [CapacitiveSensor](https://github.com/PaulStoffregen/CapacitiveSensor) library by Paul Stoffregen.

## License

MIT

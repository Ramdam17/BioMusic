# BioMusic — single-note fork

**Turn living organisms into musical instruments.**

BioMusic is a real-time biosensor-to-MIDI bridge. On this branch (`single-note`), a **single capacitive sensor** drives a **MIDI note stream**: the calibrated sensor value selects a scale-quantized pitch (e.g. D minor pentatonic over C2–C6) played into Logic Pro X. Touch and proximity become melody.

> The 3-sensor / MIDI CC version lives on `main`.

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
│                    ARDUINO UNO                           │
│                                                          │
│   Pin 2 (reference) ──── 10M Ohm ──── Pin 4 (sensor)    │
│                                                          │
│   CapacitiveSensor library → EMA smoothing (λ=0.1)      │
│   Output: one value per line, "raw\n" @ 115200 baud     │
└──────────────────────┬───────────────────────────────────┘
                       │ USB Serial
                       ▼
┌──────────────────────────────────────────────────────────┐
│                   PYTHON BRIDGE                          │
│                                                          │
│   SerialReader → piecewise_map(a,b,c,d) → EMA → NOTE    │
│                                                          │
│   Zones:  raw < a       → value 0        → note OFF      │
│           a ≤ raw < b   → value ∈ [0,48]  (proximity)    │
│           b ≤ raw < c   → value = 48      (dead zone)    │
│           c ≤ raw < d   → value ∈ [48,127] (touch)       │
│           raw ≥ d       → value = 127     (saturated)    │
│                                                          │
│   value 1–127 → pitch in the scale pool (note_min..max) │
│   note_off(old) + note_on(new, fixed velocity) on change│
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

A **10 MΩ resistor** connects pin 2 (reference) to pin 4 (sensor). A wire extends from pin 4 to a conductive surface (foil, plant electrode, skin contact pad).

```
                Arduino Uno
            ┌──────────────────┐
            │                  │
            │  Pin 4 ●────────┼──── 10MΩ ────┐
            │                  │              │
            │  Pin 2 ●────────┼──────────────┘  (reference)
            │                  │
            │  GND  ●         │
            │  5V   ●         │
            └──────────────────┘
                   │
              USB to Mac

     From Pin 4 ──→ wire to Plant / Human
```

> **Why megohm-range resistance?** Higher resistance = more sensitivity to proximity (body capacitance at distance). Standard capacitive touch uses 1–10 MΩ; the high value favors proximity detection range for living organisms.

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

- **Hardware:** Arduino Uno + 10 MΩ resistor + electrode (foil, wire to plant)
- **Software:** Python 3.14+, [uv](https://docs.astral.sh/uv/), Logic Pro X (macOS)
- **Arduino:** Install the [CapacitiveSensor](https://github.com/PaulStoffregen/CapacitiveSensor) library, flash the single-sensor sketch (one `Serial.println(value)` per loop @ 115200 baud)

### Install

```bash
git clone https://github.com/<your-username>/BioMusic.git
cd BioMusic
git checkout single-note
uv sync
```

### Run

```bash
# With real Arduino (auto-detects USB port)
uv run python scripts/launch.py --source serial --ui

# With simulated sensor (for testing without hardware)
uv run python scripts/launch.py --ui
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
│   └── cc_mapping.yaml        # (legacy, used by main-branch CC scripts)
├── resources/
│   ├── arduino/               # Arduino sketch (CapacitiveSensor)
│   └── logicprox/             # Logic Pro X project files
├── scripts/
│   ├── launch.py              # Unified launcher (sim/serial, UI, PID mgmt)
│   ├── arduino_cc_bridge.py   # (legacy) serial → MIDI CC bridge
│   └── midi_cc_bridge.py      # (legacy) simulator → MIDI CC bridge
├── src/biomusic/
│   ├── calibration.py         # Piecewise a/b/c/d → 0-127 mapping + YAML I/O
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
Raw sensor (int) ──→ piecewise_map(a,b,c,d) ──→ value (0–127)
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

The **piecewise mapping** is scale-agnostic — it works with any sensor range (0–1023, 0–16000, etc.) as long as the a/b/c/d thresholds are calibrated to match. Quantizing to a musical scale means each pitch covers a band of the 0–127 range, which adds natural stability on top of the EMA smoothing.

## References

- Frey, J. (2016). Émersions sensorielles. *CORPS : Revue Interdisciplinaire*, 13, Le Corps du Rock et Arts immersifs. [hal-01288542](https://inria.hal.science/hal-01288542/document)
- Arduino [CapacitiveSensor](https://github.com/PaulStoffregen/CapacitiveSensor) library by Paul Stoffregen.

## License

MIT

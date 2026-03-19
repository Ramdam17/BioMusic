# BioMusic

**Turn living organisms into musical instruments.**

BioMusic is a real-time biosensor-to-MIDI bridge that transforms capacitive readings from plants, humans, and other living conductors into MIDI CC messages. These messages drive synthesizer parameters in Logic Pro X, creating music that responds to touch, proximity, and bioelectric presence.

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
│   Pin 2 (reference) ──┬── 5.6M Ohm ── Pin 4 (sensor 1) │
│                        ├── 5.6M Ohm ── Pin 6 (sensor 2) │
│                        └── 5.6M Ohm ── Pin 8 (sensor 3) │
│                                                          │
│   CapacitiveSensor library → EMA smoothing (λ=0.1)      │
│   Output: "raw1,raw2,raw3\n" @ 115200 baud              │
└──────────────────────┬───────────────────────────────────┘
                       │ USB Serial
                       ▼
┌──────────────────────────────────────────────────────────┐
│                   PYTHON BRIDGE                          │
│                                                          │
│   SerialReader → piecewise_map(a,b,c,d) → EMA → MIDI CC │
│                                                          │
│   Zones:  raw < a       → CC = 0      (idle)            │
│           a ≤ raw < b   → CC ∈ [0,48] (proximity)       │
│           b ≤ raw < c   → CC = 48     (dead zone)       │
│           c ≤ raw < d   → CC ∈ [48,127] (touch)         │
│           raw ≥ d       → CC = 127    (saturated)        │
│                                                          │
│   Virtual MIDI port: "BioMusic"                          │
│   Web UI: http://localhost:8765 (FastAPI + WebSocket)    │
└──────────────────────┬───────────────────────────────────┘
                       │ MIDI CC
                       ▼
┌──────────────────────────────────────────────────────────┐
│                  LOGIC PRO X                             │
│                                                          │
│   Ambient mode:                                          │
│     Sensor 1 → Drone   (CC20, ch1) → Filter cutoff      │
│     Sensor 2 → Texture (CC21, ch2) → Reverb wet/dry     │
│     Sensor 3 → Hang    (CC22, ch3) → Delay feedback     │
│                                                          │
│   Techno mode:                                           │
│     Sensor 1 → Drums   (CC23, ch1) → Filter cutoff      │
│     Sensor 2 → Bass    (CC24, ch2) → Filter resonance   │
│     Sensor 3 → Arp     (CC25, ch3) → Delay wet/dry      │
└──────────────────────────────────────────────────────────┘
```

## Wiring Diagram

All three sensors share **pin 2** as the reference pin. A **5.6 MΩ resistor** connects pin 2 to each sensor pin. A wire extends from each sensor pin to a conductive surface (foil, plant electrode, skin contact pad).

```
                Arduino Uno
            ┌──────────────────┐
            │                  │
            │  Pin 8 ●────────┼──── 5.6MΩ ───┐
            │                  │              │
            │  Pin 6 ●────────┼──── 5.6MΩ ───┤
            │                  │              │
            │  Pin 4 ●────────┼──── 5.6MΩ ───┤
            │                  │              │
            │  Pin 2 ●────────┼──────────────┘  (reference)
            │                  │
            │  GND  ●         │
            │  5V   ●         │
            └──────────────────┘
                   │
              USB to Mac

     From Pin 4 ──→ wire to Plant A / Human A
     From Pin 6 ──→ wire to Plant B / Human B
     From Pin 8 ──→ wire to Plant C / Human C
```

> **Why 5.6 MΩ?** Higher resistance = more sensitivity to proximity (body capacitance at distance). Standard capacitive touch uses 1–10 MΩ; 5.6 MΩ gives a good balance between proximity detection range and noise rejection for living organisms.

## Logic Pro X Projects

Two pre-configured Logic Pro X projects are included in `resources/logicprox/`:

| Project | Description |
|---------|-------------|
| **AmbiantBioMusic.logicx** | Ambient/drone soundscape — 3 tracks (drone, texture, hang) mapped to CC20-22 |
| **TechnoBioMusic.logicx** | Techno/electronic — 3 tracks (drums, bass, arp) mapped to CC23-25 |

Each project has a `*SAFE.logicx` backup copy.

To connect: open the project in Logic Pro X, and the "BioMusic" virtual MIDI port will appear automatically when the Python bridge is running.

## Calibration UI

The web-based calibration interface runs at `http://localhost:8765` and provides:

- **Real-time waveforms** for all 3 sensor channels (10-second rolling window)
- **Draggable threshold lines** (a, b, c, d) directly on the waveform
- **VU meters** showing MIDI CC output (0–127)
- **Zone indicators** (IDLE / PROXIMITY / DEAD ZONE / TOUCH / SATURATED)
- **Solo mode** — expand any channel to full height for precise calibration
- **Max override** — lock the Y-axis scale or let it auto-expand
- **10 reactive WebGL shaders** driven by the CC values in real time
- **Save/Load** calibration profiles to `config/calibration.yaml`

---

## Quickstart

### Prerequisites

- **Hardware:** Arduino Uno + 3 × 5.6 MΩ resistors + electrodes (foil, wires to plants)
- **Software:** Python 3.14+, [uv](https://docs.astral.sh/uv/), Logic Pro X (macOS)
- **Arduino:** Install the [CapacitiveSensor](https://github.com/PaulStoffregen/CapacitiveSensor) library, flash `resources/arduino/multiple_capacitive/multiple_capacitive.ino`

### Install

```bash
git clone https://github.com/<your-username>/BioMusic.git
cd BioMusic
uv sync
```

### Run

```bash
# With real Arduino (auto-detects USB port)
uv run python scripts/launch.py --source serial --ambiance ambient --ui

# With simulated sensors (for testing without hardware)
uv run python scripts/launch.py --ambiance ambient --ui
```

Then open `http://localhost:8765` for the calibration UI.

### MIDI Learn in Logic Pro X

1. Open `AmbiantBioMusic.logicx` or `TechnoBioMusic.logicx`
2. Select a track, open the target plugin
3. Click the parameter you want to modulate
4. Press `Cmd+L` (MIDI Learn)
5. Touch the corresponding sensor — Logic maps it automatically

---

## Project Structure

```
BioMusic/
├── config/
│   ├── calibration.yaml       # Per-channel a/b/c/d thresholds + max_override
│   └── cc_mapping.yaml        # MIDI CC routing for ambient/techno modes
├── resources/
│   ├── arduino/               # Arduino sketch (CapacitiveSensor)
│   └── logicprox/             # Logic Pro X project files
├── scripts/
│   ├── launch.py              # Unified launcher (sim/serial, UI, PID mgmt)
│   ├── arduino_cc_bridge.py   # Standalone serial → MIDI CC bridge
│   └── midi_cc_bridge.py      # Standalone simulator → MIDI CC bridge
├── src/biomusic/
│   ├── calibration.py         # Piecewise a/b/c/d → CC mapping + YAML I/O
│   ├── cc_sender.py           # EMA smoothing + MIDI CC output
│   ├── serial_reader.py       # Arduino USB serial auto-detect + parsing
│   ├── sensor_sim.py          # Perlin noise sensor simulator
│   ├── web_server.py          # FastAPI + WebSocket calibration server
│   └── static/index.html      # Calibration UI (WebGL shaders, waveforms)
└── pyproject.toml             # uv project config
```

## Signal Processing Pipeline

```
Raw sensor (int) ──→ piecewise_map(a,b,c,d) ──→ CC target (0–127)
                                                       │
                                                       ▼
                                              EMA smoothing (α=0.15)
                                                       │
                                                       ▼
                                              Round + dedup ──→ MIDI CC out
                                              (only send if changed)
```

The **piecewise mapping** is scale-agnostic — it works with any sensor range (0–1023, 0–16000, etc.) as long as the a/b/c/d thresholds are calibrated to match. The EMA (Exponential Moving Average) smoothing produces organic, fluid parameter changes without jitter.

## References

- Miranda, E. R., & Wanderley, M. M. (2006). *New Digital Musical Instruments: Control and Interaction Beyond the Keyboard.* A-R Editions.
- Perlin, K. (1985). An image synthesizer. *ACM SIGGRAPH Computer Graphics*, 19(3), 287–296.
- Arduino [CapacitiveSensor](https://github.com/PaulStoffregen/CapacitiveSensor) library by Paul Stoffregen.

## License

MIT

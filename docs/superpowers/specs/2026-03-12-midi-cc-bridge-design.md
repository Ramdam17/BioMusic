# MIDI CC Bridge — Design Spec

## Purpose

Send simulated sensor data as MIDI CC messages to Logic Pro X in real-time via a virtual MIDI port. Replaces Arduino serial input until hardware is ready.

## Data Flow

```
Perlin noise (3 channels, 0.0–1.0)
  → EMA smoothing: smoothed = α * new + (1-α) * old
    → Map to CC 0–127
      → mido virtual port → Logic Pro X (30 Hz)
```

## Components

### `src/biomusic/sensor_sim.py`
- `SensorSimulator(n_sensors=3, seed=42)`: generates Perlin noise per channel
- `.read() -> list[float]`: returns current values (0.0–1.0) for all sensors
- Each sensor advances at a different speed to avoid correlation

### `src/biomusic/cc_sender.py`
- `CCSender(port, channel, cc_number, alpha=0.15)`
- `.send(raw_value: float) -> None`: applies EMA, sends CC only if int value changed
- Formula: `self._smoothed = alpha * raw + (1 - alpha) * self._smoothed`

### `scripts/midi_cc_bridge.py`
- CLI: `--ambiance {ambient,techno}`, `--alpha 0.15`, `--rate 30`
- Loads CC mapping from `config/cc_mapping.yaml`
- Opens virtual MIDI port named "BioMusic"
- Main loop at `rate` Hz: read sensors → send CCs → print to terminal
- Ctrl+C for clean shutdown

## Swap path for real Arduino
Replace `SensorSimulator` with `SerialReader` — rest of pipeline unchanged.

## CC Mapping (from config)

| Ambiance | Track | Channel | CC |
|----------|-------|---------|-----|
| Ambient | Drone | 1 | 20 |
| Ambient | Texture | 2 | 21 |
| Ambient | Hang | 3 | 22 |

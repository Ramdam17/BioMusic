# VCV Rack Ambient Patch — Design Spec

## Purpose

Generate a VCV Rack 2 patch file (`.vcv`, JSON format) for the BioMusic ambient ambiance. The patch receives MIDI CC from the Python bridge script (`scripts/midi_cc_bridge.py`) via a virtual MIDI port and modulates 3 independent voices.

## Platform

- VCV Rack 2 Free (standalone)
- macOS ARM64
- Installed plugins: AudibleInstruments, EricaCopies, Fundamental, Instruo, SurgeXTRack

## Signal Path

```
MIDI-CC (BioMusic port)
  ├── CC 20 → SurgeXT Filter cutoff (Drone)
  ├── CC 21 → Clouds blend (Texture)
  └── CC 22 → SurgeXT Delay mix (Hang)

Voice 1 — Drone:
  Plaits (organ mode) → slow LFO → Timbre modulation
  → SurgeXT Filter (LP, CC 20 controls cutoff)
  → Mixer ch1

Voice 2 — Texture:
  Slow irregular trigger → Rings (sympathetic strings)
  → Clouds (granular, CC 21 controls blend)
  → Mixer ch2

Voice 3 — Hang Drum:
  Slow clock (~0.5 Hz) → Marbles (constrained random, D pentatonic)
  → Plaits (FM percussion mode)
  → SurgeXT Delay (ping-pong, CC 22 controls mix)
  → Mixer ch3

Master:
  Mixer → SurgeXT Reverb (long decay ~3-4s) → Audio-8 Output
```

## Module List

| # | Module | Plugin | Role |
|---|--------|--------|------|
| 1 | MIDI-CC | Fundamental | Receives CC 20, 21, 22 from BioMusic virtual port |
| 2 | Plaits | AudibleInstruments | Voice 1 source — organ/string mode |
| 3 | LFO | Fundamental | Slow modulation of Drone timbre (~0.015 Hz) |
| 4 | SurgeXT Filter | SurgeXTRack | Voice 1 filter — LP, cutoff controlled by CC 20 |
| 5 | LFO-2 | Fundamental | Slow irregular trigger for Rings (~0.1 Hz, random shape) |
| 6 | Rings | AudibleInstruments | Voice 2 source — sympathetic strings mode |
| 7 | Clouds | AudibleInstruments | Voice 2 granular processor — blend controlled by CC 21 |
| 8 | LFO-3 | Fundamental | Clock for Marbles (~0.5 Hz) |
| 9 | Marbles | AudibleInstruments | Voice 3 sequencer — constrained random, D pentatonic |
| 10 | Plaits-2 | AudibleInstruments | Voice 3 source — FM percussion mode |
| 11 | SurgeXT Delay | SurgeXTRack | Voice 3 effect — ping-pong, mix controlled by CC 22 |
| 12 | Mixer | Fundamental | 3-channel summing |
| 13 | SurgeXT Reverb | SurgeXTRack | Master reverb — long decay |
| 14 | Audio-8 | Fundamental | Output to system audio |

## Cable Map

### Voice 1 — Drone
- LFO.SIN → Plaits.TIMBRE (attenuated)
- Plaits.OUT → SurgeXT Filter.IN
- MIDI-CC.CC20 → SurgeXT Filter.CUTOFF
- SurgeXT Filter.OUT → Mixer.CH1

### Voice 2 — Texture
- LFO-2.SQR → Rings.STRUM
- Rings.ODD → Clouds.IN L
- Rings.EVEN → Clouds.IN R
- MIDI-CC.CC21 → Clouds.BLEND
- Clouds.OUT L → Mixer.CH2

### Voice 3 — Hang Drum
- LFO-3.SQR → Marbles.CLK
- Marbles.X1 → Plaits-2.V/OCT
- Marbles.T1 → Plaits-2.TRIG
- Plaits-2.OUT → SurgeXT Delay.IN
- MIDI-CC.CC22 → SurgeXT Delay.MIX
- SurgeXT Delay.OUT → Mixer.CH3

### Master
- Mixer.OUT → SurgeXT Reverb.IN
- SurgeXT Reverb.OUT L → Audio-8.IN 1
- SurgeXT Reverb.OUT R → Audio-8.IN 2

## Key Parameter Settings

### Plaits (Drone)
- Model: 4 (organ) or 7 (string)
- Frequency: D2 (~73.4 Hz, knob ~30%)
- Harmonics: ~60%
- Timbre: ~40% (modulated by LFO)
- Morph: ~30%

### Rings (Texture)
- Polyphony: 4
- Mode: sympathetic strings
- Frequency: D4
- Structure: ~50%
- Brightness: ~60%
- Damping: ~30% (long sustain)

### Marbles (Hang sequencer)
- T_RATE: driven by external clock
- T_BIAS: 50% (balanced gate distribution)
- X_SPREAD: ~25% (constrained intervals, stay close to D pentatonic)
- X_STEPS: ~70% (quantized, pentatonic-like)
- X_BIAS: 50% (centered around root)

### Plaits-2 (Hang sound)
- Model: 10 (FM percussion) or 14 (struck metallic)
- Harmonics: ~70%
- Timbre: ~50%
- Morph: ~20% (short decay, percussive)

### SurgeXT Filter
- Type: LP 12dB
- Cutoff: ~30% (default dark, CC 20 opens it)
- Resonance: ~20%

### SurgeXT Delay
- Type: Ping-pong
- Time: ~500ms
- Feedback: ~40%
- Mix: ~20% (default subtle, CC 22 increases it)

### SurgeXT Reverb
- Decay: ~3-4s
- Pre-delay: ~30ms
- Mix: ~40%
- Damping: ~60%

## Implementation

The patch will be generated as a Python script (`scripts/generate_vcv_patch.py`) that outputs a `.vcv` file (JSON). This approach allows:
- Precise module positioning on the VCV Rack grid
- Reproducible patches
- Easy parameter tweaking without opening VCV Rack

Output: `data/derivative/biomusic_ambient.vcv`

## Verification

1. Run `python scripts/generate_vcv_patch.py --ambiance ambient`
2. Open `biomusic_ambient.vcv` in VCV Rack 2
3. Verify all modules load (no missing plugins)
4. Run `python scripts/midi_cc_bridge.py --ambiance ambient`
5. Verify CC 20/21/22 modulate the correct parameters
6. Listen: drone should evolve slowly, texture should shimmer, hang should be sparse and resonant

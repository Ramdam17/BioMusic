# BLE transport for the single-note bridge — design

**Date:** 2026-08-14
**Branch:** `single-note-ble` (off `single-note`)
**Status:** implemented and verified on hardware

## Context

The `single-note` branch reads one capacitive sensor over USB serial and turns
it into scale-quantized MIDI notes. USB tethering is a constraint for live
performance: the electrode (plant or human) must sit within cable reach of the
Mac running Logic Pro.

This design replaces the wire with Bluetooth Low Energy while changing nothing
downstream. The sensor board becomes a BLE peripheral publishing the smoothed
sensor value; the Python bridge becomes a BLE central that discovers the board
by service UUID, subscribes, and feeds the existing calibration → note pipeline
untouched.

**Outcome:** `uv run python scripts/launch.py --source ble --ui` behaves exactly
like the serial version, wirelessly.

## Hardware

Adafruit **Feather 32u4 Bluefruit LE** — confirmed by USB VID/PID
(`0x239A` / `0x800C`, product name "Feather 32u4") plus the presence of the
`Adafruit_BluefruitLE_nRF51` library in the user's sketchbook.

Two consequences follow from the board being an **AVR + companion BLE module**
rather than a native BLE SoC:

- `CapacitiveSensor` (Paul Stoffregen) manipulates AVR port registers directly.
  It compiles natively here, which is why the existing test sketch works. It
  would *not* compile on nRF52/SAMD21 without a fork.
- BLE is driven over SPI by **AT commands** (`Adafruit_BluefruitLE_nRF51`), not
  by the native nRF52 `BLEService`/`BLECharacteristic` API. Every GATT value
  update costs one AT round-trip (~9 ms measured), and the module's firmware
  vintage constrains which AT parameters exist — see both findings below.

Sensor wiring is unchanged: 10 MΩ between A1 (reference) and A0 (sense).
No pin conflict — the onboard Bluefruit module uses pins 8 (CS), 7 (IRQ),
4 (RST).

## GATT contract

| Item | Value |
|---|---|
| Service | `0xFFF0` → `0000fff0-0000-1000-8000-00805f9b34fb` |
| Characteristic | `0xFFF1` → `0000fff1-0000-1000-8000-00805f9b34fb` |
| Properties | Read + Notify (`0x12`) |
| Payload | `uint16` little-endian, 2 bytes |
| Device name | `BioMusic` |

**Payload width is 2 bytes, not 1.** `config/calibration.yaml` carries `d: 4096`
and `max_override: 4096`, so raw sensor values routinely exceed 255 and 1023.
Values are clamped to `[0, 65535]` on the firmware side.

## Firmware — `resources/arduino/ble_capacitive/ble_capacitive.ino`

The GATT table is rebuilt on every boot so the board's state is deterministic
rather than dependent on what is left in the module's NVM:

```
AT+GATTCLEAR
AT+GAPDEVNAME=BioMusic
AT+GATTADDSERVICE=UUID=0xFFF0
AT+GATTADDCHAR=UUID=0xFFF1,PROPERTIES=0x12,MIN_LEN=2,MAX_LEN=2,VALUE=00-00
AT+GAPSETADVDATA=02-01-06-03-02-F0-FF
AT+GATTLIST                (debug echo of the resulting table)
ATZ                        (reset so the new GATT table takes effect)
```

`AT+GATTADDCHAR` returns the characteristic index; it is captured and reused for
every update (`AT+GATTCHAR=<idx>,<value>`).

**No `DATATYPE` parameter at all** (measured, not assumed). This module ships
Bluefruit firmware **0.6.7 (Sep 2015)**, confirmed by `ATI`:
`BLESPIFRIEND / nRF51822 0x00D6 / 0.6.7 / S110 8.0.0`. That firmware rejects the
parameter outright:

```
>>> AT+GATTADDCHAR=UUID=0xFFF1,...,DATATYPE=2,VALUE=00-00
    Option Error: DATATYPE=2
    ERROR
```

Omitting it succeeds and yields the default byte-array behaviour, which is
exactly what is wanted — values are written as explicit little-endian hex byte
pairs. `AT+GATTLIST` then confirms
`ID=01,UUID=0xFFF1,PROPERTIES=0x12,MIN_LEN=2,MAX_LEN=2,VALUE=00-00`.

An earlier revision of this spec specified `DATATYPE=3`, then `DATATYPE=2`; both
were wrong for this firmware. The failure mode was severe: the sketch's
`fatal()` handler trapped on the error, so the board never advertised at all.

### `AT+GAPSETADVDATA` is mandatory, not cosmetic

On Bluefruit AT firmware a custom service UUID does **not** reach the
advertisement packet on its own. Without explicit advertising data, a central
filtering by service UUID finds nothing — and discovery-by-service is precisely
what this design requires. The 7 bytes decode as:

```
02 01 06      flags: LE General Discoverable, BR/EDR not supported
03 02 F0 FF   length 3, type 0x02 (16-bit service UUID list), 0xFFF0 little-endian
```

Setting custom advertising data pushes the device name into the scan response
rather than the advertisement; discovery by service UUID is unaffected, and the
name remains available as a fallback filter.

### Sampling and notification rate — measured, and the reverse of the assumption

The initial assumption was that the AT round-trip limits throughput, so
notifications should be throttled. On-device timing disproves it:

| Operation | Measured |
|---|---|
| `capacitiveSensor(30)` | **~40 ms** ← dominant cost |
| `capacitiveSensor(10)` | ~11.5 ms |
| `capacitiveSensor(5)` | ~12 ms (no gain — per-sample settling floor) |
| `AT+GATTCHAR` + `waitForOK` | **~9 ms** (so the link sustains >100 Hz) |

The capacitive read is the bottleneck, not BLE. Throttling notifications was
therefore actively harmful — the first working build ran at **5.9 Hz**.

**Decision:** drop the throttle entirely and use `CS_SAMPLES = 10` with a 5 ms
slack delay. Measured result: **30.7 Hz**, matching the bridge loop's 30 Hz
consumption exactly. Pushing higher would only produce samples the bridge
discards.

Fewer samples per read also shortens the EMA's wall-clock time constant
(~10 samples ⇒ ~0.25 s at 30 Hz versus ~1.7 s at 6 Hz), which is what makes
touch feel immediate rather than sluggish. The trade is slightly more
per-sample noise, visible in the waveform; if it causes audible note flapping in
performance, lowering λ below 0.1 buys smoothness back while keeping most of the
responsiveness gain.

The sketch keeps a `Serial.print` of the same value for USB debugging, which
costs nothing when no host is attached. `fatal()` re-prints in a loop rather than
once: the 32u4 discards CDC output written with no host attached, so print-once
diagnostics are invisible — this cost real debugging time.

## Python — `src/biomusic/ble_reader.py`

`bleak` is asyncio; the bridge loop is synchronous at 30 Hz. Three options were
weighed:

| Approach | Verdict |
|---|---|
| **A. Dedicated BLE thread + latest-value cache** | **Chosen.** Honors the existing `.read() -> list[int]` contract; mirrors the daemon-thread-with-own-event-loop pattern already used by `web_server.py`. |
| B. Make the whole bridge async | Rejected — forces a rewrite of `run_bridge`, MIDI output, and the sim/serial sources' sync interface for no gain. |
| C. Separate BLE process + IPC | Rejected — extra moving part and latency on a live performance tool. |

```python
class BLEReader:
    def __init__(self, service_uuid: str, char_uuid: str,
                 device_name: str | None = None, scan_timeout: float = 10.0,
                 stale_timeout: float = 1.0, reconnect_delay: float = 2.0,
                 n_sensors: int = 1) -> None: ...
    def read(self) -> list[int]: ...   # non-blocking; same contract as SerialReader
    def close(self) -> None: ...
    @property
    def connected(self) -> bool: ...
```

A daemon thread runs its own event loop: scan filtered by service UUID (falling
back to device name), connect, `start_notify`, then reconnect on drop after
`reconnect_delay`. The notification callback decodes the uint16 and stamps a
monotonic timestamp. `read()` only reads that cached pair — it never blocks the
audio-rate loop.

### Stale data must silence, not sustain

`SerialReader.read()` holds its last value on error, which is right for a wire
that glitches for one line. Applied to BLE it is wrong: a dropped link would
leave `read()` returning the same non-zero value forever, and the note pipeline
would **sustain a note indefinitely** in Logic Pro.

**Decision:** if no notification has arrived within `stale_timeout` (default
1 s), `read()` returns `0`. The pipeline already maps 0 to `note_off`, so a
BLE failure degrades to silence rather than a stuck note. This composes with
the `all_notes_off()` already sent on shutdown.

## Configuration — `config/ble.yaml`

```yaml
ble:
  service_uuid: "0000fff0-0000-1000-8000-00805f9b34fb"
  char_uuid:    "0000fff1-0000-1000-8000-00805f9b34fb"
  device_name: BioMusic      # fallback when service-UUID filtering finds nothing
  scan_timeout_s: 10.0
  stale_timeout_s: 1.0       # beyond this, read() returns 0 -> note off
  reconnect_delay_s: 2.0
```

## Integration

`scripts/launch.py`: `"ble"` joins `--source` (and becomes the default on this
branch); `_create_source()` gains a `ble` branch loading `config/ble.yaml`.
Nothing else in the loop changes — `NoteSender`, calibration, the web UI and
`all_notes_off()` on shutdown are all transport-agnostic.

`pyproject.toml`: add `bleak`.

## Verification

1. `ATI` on the module — confirms the Bluefruit LE variant and its firmware
   version (the USB PID alone does not distinguish it from the Basic Proto).
2. Compile via the IDE-bundled `arduino-cli` before flashing.
3. Throwaway probe script (scratchpad): scan by service UUID → report the
   discovered device → decode and print notified values. Validates end-to-end
   **before** `launch.py` is touched.
4. `--source ble --ui` plus the MIDI monitor and WebSocket state checks already
   written for the serial version.
5. Link-loss test: power down / walk the board out of range → the note must
   release (value → 0), not hang.

## Post-implementation finding: grounding gates the sensor

Measured after the transport was working, because untethered operation is the
whole point of going wireless:

| Ground reference | Idle | Touch | Works? |
|---|---|---|---|
| USB to the Mac | ~1 000 | rises clearly | yes |
| USB to a mains charger | ~2 240 | ~5 060 (+362 %) | yes |
| LiPo battery (floating) | ~38 300 | no change | **no** |

On battery the board's ground floats, so the body and the board float together:
the touch couples them but leaves no reference to measure against. The reading
rests on a large floating offset the body cannot move, and **no calibration can
recover it** — there is no signal.

The fix is hardware: a second electrode wired to GND that the performer also
contacts, making the body part of the measured circuit. This is the standard
arrangement for battery-powered capacitive instruments and is untested here.

Two consequences worth recording:
- Calibration thresholds are **not portable across power configurations**.
- Notification rate also tracks the measured capacitance (5.1 Hz on mains vs
  30.7 Hz on Mac USB). The capacitive read time grows with capacitance, which
  explains part of it but not a factor of 6; distinguishing a slow firmware loop
  from a BLE connection-interval limit needs the firmware to notify a loop
  counter. Not yet done.

## Post-implementation finding: what the sensor value actually means

`CapacitiveSensor::capacitiveSensor(N)` does not report an absolute capacitance.
It reports the **deviation from an internal reference** (`leastTotal`), and it
returns a **sum over N samples**, not an average. Both matter here:

- **The value scale moves with N.** Changing `CS_SAMPLES` rescales every reading
  by roughly N, which silently invalidates the a/b/c/d thresholds. Read time is
  linear in N too — measured 16.6 ms per sample in one setup, so 5 -> 12 Hz,
  10 -> 6 Hz, 20 -> 3 Hz, 30 -> 2 Hz.
- **With autocalibration disabled** (`0xFFFFFFFF`, as in the original sketch),
  the reference is fixed at boot and never updated, so the reading drifts without
  bound as conditions diverge from the moment of boot. Measured at rest: 48 -> 95
  in 30 s, a doubling. This is the structural cause of the "signal drifts on its
  own" symptom — not noise, not the BLE link, not the thresholds.

This also reframes the earlier readings: the ~38 300 on battery and ~6 600 on the
mains charger were not baselines but *accumulated deviations* since boot.

Consequences:
- Absolute thresholds only hold for a limited window after boot.
- Short-term noise measured ~0.03% of signal regardless of N, so raising the
  sample count cannot suppress the multi-second wander.
- Enabling autocalibration bounds the drift but swallows touches held longer than
  its period and re-zeroes after each recalibration. Left disabled here to match
  the known-good original sketch; revisit deliberately.

## Out of scope

- Battery / power management on the Feather.
- Multiple simultaneous sensors or boards.
- Bonding, pairing, or encryption — the payload is a capacitance reading.
- Touching the legacy CC scripts (`arduino_cc_bridge.py`, `midi_cc_bridge.py`).

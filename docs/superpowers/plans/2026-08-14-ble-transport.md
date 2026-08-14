# BLE Transport Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace the USB serial link with BLE so the capacitive sensor drives the existing MIDI note pipeline wirelessly.

**Architecture:** The Feather 32u4 Bluefruit LE becomes a BLE peripheral publishing a uint16 sensor value by notification on characteristic `0xFFF1` of service `0xFFF0`. A `BLEReader` runs `bleak` in a daemon thread with its own event loop, caching the latest notified value; `read()` returns it non-blocking, honoring the same `.read() -> list[int]` contract as `SerialReader`. Nothing downstream of the source changes.

**Tech Stack:** Arduino AVR (`Adafruit_BluefruitLE_nRF51` AT commands over SPI, `CapacitiveSensor`), Python 3.14 + `bleak`, `pytest` for the pure-logic layer.

**Spec:** `docs/superpowers/specs/2026-08-14-ble-transport-design.md`

## Global Constraints

- Board: Adafruit Feather 32u4 Bluefruit LE (AVR + nRF51 module over SPI, pins CS=8 / IRQ=7 / RST=4). Sensor: 10 MΩ between A1 (reference) and A0 (sense).
- GATT: service `0xFFF0`, characteristic `0xFFF1`, properties `0x12` (Read + Notify), payload **uint16 little-endian, 2 bytes**, device name `BioMusic`.
- 128-bit expansions: `0000fff0-0000-1000-8000-00805f9b34fb`, `0000fff1-0000-1000-8000-00805f9b34fb`.
- `AT+GAPSETADVDATA=02-01-06-03-02-F0-FF` is mandatory — without it the service UUID never reaches the advertisement and discovery-by-service finds nothing.
- Sample at 100 Hz for the EMA (λ = 0.1), notify every 3rd sample (≈33 Hz) — one AT round-trip per notification is the limiting cost.
- Stale BLE data returns `0`, never the last value: 0 maps to `note_off` downstream, so link loss becomes silence instead of a stuck note.
- All tunables live in `config/ble.yaml` — no magic numbers in Python (project `config-first` rule).
- Python: type hints + NumPy-style docstrings, `logging` (never `print`) in library code.
- Do not modify the legacy CC scripts (`arduino_cc_bridge.py`, `midi_cc_bridge.py`).

---

### Task 1: BLE firmware

**Files:**
- Create: `resources/arduino/single_capacitive_serial/single_capacitive_serial.ino` (preserve the known-good serial test sketch before it is superseded)
- Create: `resources/arduino/ble_capacitive/ble_capacitive.ino`

**Interfaces:**
- Consumes: nothing.
- Produces: a BLE peripheral named `BioMusic` advertising service `0xFFF0`, notifying 2-byte little-endian uint16 values on `0xFFF1` at ≈33 Hz.

- [ ] **Step 1: Preserve the working serial sketch**

Create `resources/arduino/single_capacitive_serial/single_capacitive_serial.ino` with the currently-flashed, known-good test code so it can be restored:

```cpp
#include <CapacitiveSensor.h>

// 10M resistor between A1 and A0; A0 is the sense pin (add wire/foil as needed)
CapacitiveSensor cs = CapacitiveSensor(A1, A0);

double newValue = 0;
double lambda = 0.1;

void setup() {
  cs.set_CS_AutocaL_Millis(0xFFFFFFFF);  // disable autocalibration
  Serial.begin(115200);
}

void loop() {
  double total = cs.capacitiveSensor(30);
  if (total < 0) total = 0;
  newValue = lambda * total + (1 - lambda) * newValue;

  // "0,<value>,4000" — outer columns are fixed plot guides
  Serial.print((int) 0);
  Serial.print(",");
  Serial.print((int) newValue);
  Serial.print(",");
  Serial.println((int) 4000);

  delay(10);
}
```

- [ ] **Step 2: Write the BLE sketch**

Create `resources/arduino/ble_capacitive/ble_capacitive.ino`:

```cpp
/*
 * BioMusic — BLE capacitive sensor peripheral (Feather 32u4 Bluefruit LE).
 *
 * Publishes the EMA-smoothed capacitive reading as a uint16 (little-endian)
 * by notification on characteristic 0xFFF1 of custom service 0xFFF0.
 *
 * Wiring: 10M resistor between A1 (reference) and A0 (sense).
 * The onboard Bluefruit module uses pins 8 (CS), 7 (IRQ), 4 (RST) — no conflict.
 */

#include <Arduino.h>
#include <SPI.h>
#include <CapacitiveSensor.h>
#include "Adafruit_BLE.h"
#include "Adafruit_BluefruitLE_SPI.h"

#define BLUEFRUIT_SPI_CS   8
#define BLUEFRUIT_SPI_IRQ  7
#define BLUEFRUIT_SPI_RST  4

// Sensor: 10M resistor between A1 and A0, A0 is the sense pin
CapacitiveSensor cs = CapacitiveSensor(A1, A0);

Adafruit_BluefruitLE_SPI ble(BLUEFRUIT_SPI_CS, BLUEFRUIT_SPI_IRQ, BLUEFRUIT_SPI_RST);

// EMA smoothing — same lambda as the serial firmware, keeps the signal's character
static const double LAMBDA = 0.1;
static double smoothed = 0.0;

// Sample at 100 Hz but notify every Nth sample: each notification is one AT
// round-trip over SPI, which the module cannot sustain at 100 Hz.
static const uint8_t NOTIFY_EVERY = 3;   // -> ~33 Hz, matches the 30 Hz bridge loop
static const uint16_t SAMPLE_DELAY_MS = 10;

static int32_t charId = 0;
static uint8_t sampleCount = 0;

static void fatal(const __FlashStringHelper *msg) {
  Serial.println(msg);
  while (1) { delay(1000); }
}

void setup() {
  cs.set_CS_AutocaL_Millis(0xFFFFFFFF);  // disable autocalibration

  Serial.begin(115200);
  // Do not block waiting for a USB host — the board must run untethered

  if (!ble.begin(false)) {
    fatal(F("Bluefruit module not found — check the board variant"));
  }

  // ATI: confirms the module is a Bluefruit LE and reports its firmware version
  Serial.println(F("--- Bluefruit module info (ATI) ---"));
  ble.info();

  // Rebuild the GATT table every boot so board state is deterministic rather
  // than dependent on whatever is left in the module's NVM.
  if (!ble.sendCommandCheckOK(F("AT+GATTCLEAR"))) {
    fatal(F("AT+GATTCLEAR failed"));
  }
  if (!ble.sendCommandCheckOK(F("AT+GAPDEVNAME=BioMusic"))) {
    fatal(F("AT+GAPDEVNAME failed"));
  }

  int32_t serviceId = 0;
  if (!ble.sendCommandWithIntReply(F("AT+GATTADDSERVICE=UUID=0xFFF0"), &serviceId)) {
    fatal(F("AT+GATTADDSERVICE failed"));
  }
  // DATATYPE=2 (BYTEARRAY) with explicit hex bytes: deterministic encoding,
  // unlike INTEGER whose packing depends on firmware interpretation.
  if (!ble.sendCommandWithIntReply(
        F("AT+GATTADDCHAR=UUID=0xFFF1,PROPERTIES=0x12,MIN_LEN=2,MAX_LEN=2,DATATYPE=2,VALUE=00-00"),
        &charId)) {
    fatal(F("AT+GATTADDCHAR failed"));
  }

  // MANDATORY: a custom service UUID does not reach the advertisement on its
  // own. Without this, scanning by service UUID finds nothing.
  //   02 01 06    flags: LE General Discoverable, BR/EDR not supported
  //   03 02 F0 FF 16-bit service UUID list, 0xFFF0 little-endian
  if (!ble.sendCommandCheckOK(F("AT+GAPSETADVDATA=02-01-06-03-02-F0-FF"))) {
    fatal(F("AT+GAPSETADVDATA failed"));
  }

  ble.sendCommandCheckOK(F("AT+GATTLIST"));  // debug echo of the GATT table

  ble.reset();  // ATZ — required for the new GATT table to take effect

  Serial.print(F("BLE ready — service 0xFFF0 / char 0xFFF1, charId="));
  Serial.println(charId);
}

void loop() {
  long total = cs.capacitiveSensor(30);
  if (total < 0) total = 0;

  smoothed = LAMBDA * (double) total + (1.0 - LAMBDA) * smoothed;

  if (++sampleCount >= NOTIFY_EVERY) {
    sampleCount = 0;

    // Clamp to uint16 — raw values exceed 1023 (calibration d=4096)
    uint32_t clamped = (uint32_t) smoothed;
    if (clamped > 65535UL) clamped = 65535UL;
    uint16_t value = (uint16_t) clamped;

    // Little-endian hex byte pair: low byte first
    char payload[6];
    snprintf(payload, sizeof(payload), "%02X-%02X",
             (unsigned int) (value & 0xFF),
             (unsigned int) ((value >> 8) & 0xFF));

    ble.print(F("AT+GATTCHAR="));
    ble.print(charId);
    ble.print(F(","));
    ble.println(payload);
    ble.waitForOK();

    Serial.println(value);  // USB debug mirror; harmless with no host attached
  }

  delay(SAMPLE_DELAY_MS);
}
```

- [ ] **Step 3: Compile to verify it builds**

The IDE ships its own `arduino-cli`; no separate install needed.

```bash
CLI="/Applications/Arduino IDE.app/Contents/Resources/app/lib/backend/resources/arduino-cli"
"$CLI" compile --fqbn adafruit:avr:feather32u4 \
  resources/arduino/ble_capacitive/ble_capacitive.ino
```

Expected: `Sketch uses N bytes` with no errors. If flash/RAM is over budget, the
sketch is too heavy for the 32u4 (2.5 KB SRAM) — reduce debug strings first.

- [ ] **Step 4: Flash and confirm the module variant**

The Arduino IDE's Serial Monitor must be closed first — it holds the port and
upload will fail with "Resource busy".

```bash
CLI="/Applications/Arduino IDE.app/Contents/Resources/app/lib/backend/resources/arduino-cli"
"$CLI" upload -p /dev/cu.usbmodem2101 --fqbn adafruit:avr:feather32u4 \
  resources/arduino/ble_capacitive/ble_capacitive.ino
```

Then read the USB debug output and confirm the `ATI` block reports a Bluefruit
LE module (this is what distinguishes the Bluefruit LE variant from the Basic
Proto, which the USB PID alone cannot):

```bash
uv run python -c "
import serial, time
s = serial.Serial('/dev/cu.usbmodem2101', 115200, timeout=2.0)
time.sleep(2.0)
for _ in range(30):
    line = s.readline().decode('ascii', errors='replace').rstrip()
    if line: print(line)
s.close()
"
```

Expected: the `ATI` lines (module name + firmware version), then
`BLE ready — service 0xFFF0 / char 0xFFF1, charId=1`, then a stream of integers.

- [ ] **Step 5: Commit**

```bash
git add resources/arduino/ble_capacitive/ resources/arduino/single_capacitive_serial/
git commit -m "feat(ble): add BLE peripheral firmware for Feather 32u4 Bluefruit LE"
```

---

### Task 2: Latest-value cache with staleness (pure logic, TDD)

The one subtle behavior in this feature — stale data must silence the note, not
sustain it — is isolated here so it can be tested without any hardware.

**Files:**
- Create: `src/biomusic/ble_reader.py` (the `LatestValue` class only; `BLEReader` arrives in Task 3)
- Create: `tests/test_ble_reader.py`
- Modify: `pyproject.toml` (add the `pytest` dev dependency)

**Interfaces:**
- Consumes: nothing.
- Produces: `LatestValue(stale_timeout: float, clock: Callable[[], float] = time.monotonic)` with `update(payload: bytes) -> None`, `get() -> int`, and property `fresh: bool`. Task 3's `BLEReader` calls `update()` from its notification callback and `get()` from `read()`.

- [ ] **Step 1: Add the pytest dev dependency**

`[tool.uv] dev-dependencies` is deprecated (it emits a warning on every `uv run`);
use the standard `[dependency-groups]` table instead.

In `pyproject.toml`, replace:

```toml
[tool.uv]
dev-dependencies = []
```

with:

```toml
[dependency-groups]
dev = [
    "pytest>=8.3.0",
]
```

Then: `uv sync`

- [ ] **Step 2: Write the failing tests**

Create `tests/test_ble_reader.py`:

```python
"""Tests for the BLE latest-value cache (no hardware required)."""

from __future__ import annotations

import pytest

from biomusic.ble_reader import LatestValue


class FakeClock:
    """Manually advanced monotonic clock, for deterministic staleness tests."""

    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


def test_returns_zero_before_any_update():
    cache = LatestValue(stale_timeout=1.0, clock=FakeClock())
    assert cache.get() == 0
    assert cache.fresh is False


def test_decodes_uint16_little_endian():
    cache = LatestValue(stale_timeout=1.0, clock=FakeClock())
    cache.update(bytes([0x34, 0x12]))  # 0x1234 little-endian
    assert cache.get() == 0x1234


def test_decodes_full_range_value():
    cache = LatestValue(stale_timeout=1.0, clock=FakeClock())
    cache.update(bytes([0xFF, 0xFF]))
    assert cache.get() == 65535


def test_holds_value_while_fresh():
    clock = FakeClock()
    cache = LatestValue(stale_timeout=1.0, clock=clock)
    cache.update((2048).to_bytes(2, "little"))
    clock.advance(0.9)
    assert cache.get() == 2048
    assert cache.fresh is True


def test_returns_zero_once_stale():
    """A dropped BLE link must silence the note, not sustain it forever."""
    clock = FakeClock()
    cache = LatestValue(stale_timeout=1.0, clock=clock)
    cache.update((2048).to_bytes(2, "little"))
    clock.advance(1.5)
    assert cache.get() == 0
    assert cache.fresh is False


def test_recovers_after_new_update():
    clock = FakeClock()
    cache = LatestValue(stale_timeout=1.0, clock=clock)
    cache.update((2048).to_bytes(2, "little"))
    clock.advance(1.5)
    assert cache.get() == 0
    cache.update((100).to_bytes(2, "little"))
    assert cache.get() == 100


def test_ignores_short_payload():
    """A truncated notification must not corrupt the last good value."""
    cache = LatestValue(stale_timeout=1.0, clock=FakeClock())
    cache.update((500).to_bytes(2, "little"))
    cache.update(bytes([0x01]))  # 1 byte — malformed
    assert cache.get() == 500


def test_uses_first_two_bytes_of_longer_payload():
    cache = LatestValue(stale_timeout=1.0, clock=FakeClock())
    cache.update(bytes([0x34, 0x12, 0xAA, 0xBB]))
    assert cache.get() == 0x1234


def test_rejects_non_positive_stale_timeout():
    with pytest.raises(ValueError):
        LatestValue(stale_timeout=0.0)
```

- [ ] **Step 3: Run the tests to verify they fail**

```bash
uv run python -m pytest tests/test_ble_reader.py -v
```

Expected: collection error — `ModuleNotFoundError` / `ImportError: cannot import name 'LatestValue'`.

- [ ] **Step 4: Implement `LatestValue`**

Create `src/biomusic/ble_reader.py`:

```python
"""
BLE transport for the BioMusic capacitive sensor.

The sensor board (Adafruit Feather 32u4 Bluefruit LE) advertises a custom
service and notifies a uint16 little-endian reading. This module exposes that
stream behind the same synchronous interface as SerialReader
(.read() -> list[int]) so the bridge loop is transport-agnostic.
"""

from __future__ import annotations

import logging
import time
from typing import Callable

logger = logging.getLogger(__name__)

# Payload width of the 0xFFF1 characteristic
PAYLOAD_BYTES = 2


class LatestValue:
    """
    Thread-safe-enough cache of the most recent BLE reading, with staleness.

    Written by the BLE notification callback, read by the bridge loop. Single
    attribute assignments are atomic under CPython's GIL, which is the same
    assumption BridgeState already relies on.

    Staleness matters musically: if the link drops, returning the last value
    forever would leave a note sustaining indefinitely in the DAW. Returning 0
    instead maps to note_off downstream, so a failure degrades to silence.

    Parameters
    ----------
    stale_timeout : float
        Seconds without an update after which `get()` returns 0. Must be > 0.
    clock : Callable[[], float]
        Monotonic time source in seconds. Injectable for testing.

    Example
    -------
    >>> cache = LatestValue(stale_timeout=1.0)
    >>> cache.update((2048).to_bytes(2, "little"))
    >>> cache.get()
    2048
    """

    def __init__(
        self,
        stale_timeout: float,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if stale_timeout <= 0:
            raise ValueError(f"stale_timeout must be > 0, got {stale_timeout}")
        self._stale_timeout = stale_timeout
        self._clock = clock
        self._value: int = 0
        self._stamp: float | None = None

    def update(self, payload: bytes) -> None:
        """
        Store a value decoded from a BLE notification payload.

        Payloads shorter than 2 bytes are ignored (a truncated notification
        must not corrupt the last good reading). Extra bytes are ignored.

        Parameters
        ----------
        payload : bytes
            Raw characteristic value; first 2 bytes are uint16 little-endian.
        """
        if len(payload) < PAYLOAD_BYTES:
            logger.debug("Ignoring short BLE payload (%d bytes)", len(payload))
            return
        self._value = int.from_bytes(payload[:PAYLOAD_BYTES], "little")
        self._stamp = self._clock()

    @property
    def fresh(self) -> bool:
        """True if a value arrived within `stale_timeout`."""
        if self._stamp is None:
            return False
        return (self._clock() - self._stamp) < self._stale_timeout

    def get(self) -> int:
        """
        Current reading, or 0 if never set or stale.

        Returns
        -------
        int
            Sensor value in [0, 65535], or 0 when the link is stale.
        """
        return self._value if self.fresh else 0
```

- [ ] **Step 5: Run the tests to verify they pass**

```bash
uv run python -m pytest tests/test_ble_reader.py -v
```

Expected: 9 passed.

- [ ] **Step 6: Commit**

```bash
git add pyproject.toml uv.lock src/biomusic/ble_reader.py tests/test_ble_reader.py
git commit -m "feat(ble): add LatestValue cache with staleness-to-silence semantics"
```

---

### Task 3: `BLEReader` — bleak client in a daemon thread

**Files:**
- Modify: `src/biomusic/ble_reader.py` (append `BLEReader` below `LatestValue`)
- Modify: `pyproject.toml` (add the `bleak` runtime dependency)

**Interfaces:**
- Consumes: `LatestValue` from Task 2.
- Produces: `BLEReader(service_uuid, char_uuid, device_name=None, scan_timeout=10.0, stale_timeout=1.0, reconnect_delay=2.0, n_sensors=1)` with `read() -> list[int]`, `close() -> None`, property `connected: bool`. Task 4's `_create_source()` instantiates it.

- [ ] **Step 1: Add the bleak dependency**

In `pyproject.toml`, add to `[project] dependencies`:

```toml
    "bleak>=0.22.3",
```

Then: `uv sync`

- [ ] **Step 2: Implement `BLEReader`**

Append to `src/biomusic/ble_reader.py` (and add `asyncio` / `threading` to the imports at the top):

```python
class BLEReader:
    """
    Reads capacitive sensor values from a BLE peripheral.

    Same interface as SerialReader and SensorSimulator: call .read() to get a
    list of raw integer sensor values. A daemon thread runs its own asyncio
    event loop that scans, connects, subscribes, and reconnects on drop —
    mirroring the pattern web_server.py already uses for uvicorn.

    Parameters
    ----------
    service_uuid : str
        128-bit UUID of the sensor service (0xFFF0 expanded).
    char_uuid : str
        128-bit UUID of the notify characteristic (0xFFF1 expanded).
    device_name : str or None
        Fallback name filter when service-UUID filtering finds nothing.
    scan_timeout : float
        Seconds per scan attempt.
    stale_timeout : float
        Seconds without a notification after which read() returns 0.
    reconnect_delay : float
        Seconds to wait between connection attempts.
    n_sensors : int
        Length of the list returned by read() (default 1).

    Example
    -------
    >>> reader = BLEReader(
    ...     service_uuid="0000fff0-0000-1000-8000-00805f9b34fb",
    ...     char_uuid="0000fff1-0000-1000-8000-00805f9b34fb",
    ... )
    >>> reader.read()
    [0]
    """

    def __init__(
        self,
        service_uuid: str,
        char_uuid: str,
        device_name: str | None = None,
        scan_timeout: float = 10.0,
        stale_timeout: float = 1.0,
        reconnect_delay: float = 2.0,
        n_sensors: int = 1,
    ) -> None:
        self._service_uuid = service_uuid.lower()
        self._char_uuid = char_uuid.lower()
        self._device_name = device_name
        self._scan_timeout = scan_timeout
        self._reconnect_delay = reconnect_delay
        self._n_sensors = n_sensors

        self._cache = LatestValue(stale_timeout=stale_timeout)
        self._running = True
        self._connected = False

        self._thread = threading.Thread(
            target=self._thread_main, daemon=True, name="biomusic-ble"
        )
        self._thread.start()
        logger.info(
            "BLE reader started — looking for service %s", self._service_uuid
        )

    @property
    def connected(self) -> bool:
        """True while a BLE link is established."""
        return self._connected

    def read(self) -> list[int]:
        """
        Return the latest sensor value, or 0 if the link is stale.

        Never blocks: the BLE thread does the waiting, this only reads a cache.

        Returns
        -------
        list[int]
            One raw integer per sensor, in [0, 65535].
        """
        return [self._cache.get()] * self._n_sensors

    def close(self) -> None:
        """Stop the BLE thread and drop the connection."""
        self._running = False
        self._thread.join(timeout=self._reconnect_delay + 2.0)
        logger.info("BLE reader closed")

    # ── BLE thread internals ────────────────────────────────────────────

    def _thread_main(self) -> None:
        """Entry point for the daemon thread — owns its own event loop."""
        try:
            asyncio.run(self._run())
        except Exception:
            logger.exception("BLE thread terminated unexpectedly")

    async def _run(self) -> None:
        """Scan → connect → subscribe, reconnecting until close() is called."""
        from bleak import BleakClient

        while self._running:
            device = await self._discover()
            if device is None:
                logger.warning(
                    "No BioMusic peripheral found — retrying in %.1fs",
                    self._reconnect_delay,
                )
                await asyncio.sleep(self._reconnect_delay)
                continue

            try:
                async with BleakClient(device) as client:
                    await client.start_notify(self._char_uuid, self._on_notify)
                    self._connected = True
                    logger.info("Connected to %s", device.address)

                    # Poll the link rather than sleeping forever, so close()
                    # and disconnects are both noticed promptly.
                    while self._running and client.is_connected:
                        await asyncio.sleep(0.2)

                    if self._running:
                        await client.stop_notify(self._char_uuid)
            except Exception as exc:
                logger.warning("BLE connection lost: %s", exc)
            finally:
                self._connected = False

            if self._running:
                logger.info("Reconnecting in %.1fs…", self._reconnect_delay)
                await asyncio.sleep(self._reconnect_delay)

    async def _discover(self):
        """
        Find the peripheral, by service UUID first then by name.

        Returns
        -------
        BLEDevice or None
        """
        from bleak import BleakScanner

        def by_service(_device, adv) -> bool:
            return self._service_uuid in [u.lower() for u in adv.service_uuids]

        device = await BleakScanner.find_device_by_filter(
            by_service, timeout=self._scan_timeout
        )
        if device is not None:
            logger.info("Found peripheral by service UUID: %s", device.address)
            return device

        if self._device_name:
            logger.info(
                "Service-UUID scan found nothing — falling back to name %r "
                "(check AT+GAPSETADVDATA on the board)",
                self._device_name,
            )
            device = await BleakScanner.find_device_by_name(
                self._device_name, timeout=self._scan_timeout
            )
            if device is not None:
                logger.info("Found peripheral by name: %s", device.address)
        return device

    def _on_notify(self, _sender, data: bytearray) -> None:
        """BLE notification callback — decode and cache."""
        self._cache.update(bytes(data))
```

- [ ] **Step 3: Verify end-to-end against the real board with a throwaway probe**

Write to the scratchpad (not the repo) and run with the board powered:

```python
"""Throwaway BLE probe — validates discovery + notifications before touching launch.py."""
import logging, time
from biomusic.ble_reader import BLEReader

logging.basicConfig(level=logging.INFO, format="%(asctime)s — %(levelname)s — %(message)s")

reader = BLEReader(
    service_uuid="0000fff0-0000-1000-8000-00805f9b34fb",
    char_uuid="0000fff1-0000-1000-8000-00805f9b34fb",
    device_name="BioMusic",
)
seen = []
for _ in range(150):          # ~15 s at 10 Hz polling
    v = reader.read()[0]
    seen.append(v)
    print(f"\rconnected={reader.connected}  value={v:>6d}", end="", flush=True)
    time.sleep(0.1)
reader.close()

nonzero = [v for v in seen if v > 0]
print(f"\n\n{len(nonzero)}/{len(seen)} non-zero samples")
if nonzero:
    print(f"min={min(nonzero)} max={max(nonzero)}")
    print("PASS: discovery + notifications working")
else:
    print("FAIL: no data — check AT+GAPSETADVDATA and that the board is powered")
```

Expected: `connected=True` within a few seconds and a stream of plausible,
varying values that rise when the electrode is touched.

- [ ] **Step 4: Confirm the staleness path on real hardware**

With the probe running, unplug/power off the board. Expected: values drop to `0`
within `stale_timeout` (1 s) and `connected` becomes `False` — not a frozen
non-zero value.

- [ ] **Step 5: Commit**

```bash
git add pyproject.toml uv.lock src/biomusic/ble_reader.py
git commit -m "feat(ble): add BLEReader — bleak client in a daemon thread"
```

---

### Task 4: Wire BLE into the launcher

**Files:**
- Create: `config/ble.yaml`
- Modify: `scripts/launch.py` (`--source` choices and default, `_create_source()`, module docstring)
- Modify: `README.md`

**Interfaces:**
- Consumes: `BLEReader` from Task 3.
- Produces: `uv run python scripts/launch.py --source ble --ui` running the full sensor → note pipeline over BLE.

- [ ] **Step 1: Create the config file**

Create `config/ble.yaml`:

```yaml
# BioMusic BLE transport — Adafruit Feather 32u4 Bluefruit LE peripheral.
#
# The board advertises custom service 0xFFF0 and notifies a uint16
# little-endian reading on characteristic 0xFFF1. 16-bit UUIDs expand to the
# Bluetooth base UUID, which is the form bleak/CoreBluetooth expect.

ble:
  service_uuid: "0000fff0-0000-1000-8000-00805f9b34fb"   # 0xFFF0
  char_uuid: "0000fff1-0000-1000-8000-00805f9b34fb"      # 0xFFF1
  device_name: BioMusic       # fallback when service-UUID filtering finds nothing
  scan_timeout_s: 10.0        # per scan attempt
  stale_timeout_s: 1.0        # beyond this, read() returns 0 -> note off
  reconnect_delay_s: 2.0      # between connection attempts
```

- [ ] **Step 2: Add the config loader and BLE branch in `launch.py`**

Add the config path constant next to the existing ones:

```python
BLE_CONFIG_PATH = Path(__file__).resolve().parent.parent / "config" / "ble.yaml"
```

Add the loader beside `load_note_config()`:

```python
def load_ble_config() -> dict:
    """
    Load BLE transport settings from config/ble.yaml.

    Returns
    -------
    dict
        Keys: service_uuid, char_uuid, device_name, scan_timeout_s,
        stale_timeout_s, reconnect_delay_s.
    """
    with open(BLE_CONFIG_PATH) as f:
        config = yaml.safe_load(f)
    return config["ble"]
```

Extend `_create_source()` — replace its body's tail so all three sources are handled:

```python
    if source == "sim":
        from biomusic.sensor_sim import SensorSimulator
        logger.info("Using simulated sensors (Perlin noise)")
        return SensorSimulator(n_sensors=n_sensors)

    if source == "ble":
        from biomusic.ble_reader import BLEReader

        cfg = load_ble_config()
        logger.info("Using BLE sensor — scanning for service %s", cfg["service_uuid"])
        return BLEReader(
            service_uuid=cfg["service_uuid"],
            char_uuid=cfg["char_uuid"],
            device_name=cfg.get("device_name"),
            scan_timeout=float(cfg["scan_timeout_s"]),
            stale_timeout=float(cfg["stale_timeout_s"]),
            reconnect_delay=float(cfg["reconnect_delay_s"]),
            n_sensors=n_sensors,
        )

    from biomusic.serial_reader import SerialReader
    try:
        reader = SerialReader(port=port, baudrate=baudrate, n_sensors=n_sensors)
    except ConnectionError as exc:
        logger.error(str(exc))
        sys.exit(1)
    return reader
```

Also update `_create_source`'s docstring `source` parameter to mention `'ble'`.

- [ ] **Step 3: Make `ble` an option and the default**

In `main()`, change the `--source` argument:

```python
    parser.add_argument(
        "--source",
        choices=["ble", "sim", "serial"],
        default="ble",
        help="Data source: 'ble' for the wireless Feather, 'sim' for Perlin "
             "noise, 'serial' for USB Arduino. Default: ble.",
    )
```

In `run_bridge()`, update the source label so the terminal banner is accurate:

```python
    source_label = {"ble": "BLE", "serial": "Arduino serial", "sim": "simulated"}[source]
```

Update the module docstring's usage block to lead with BLE:

```
    # Wireless sensor over BLE (default)
    python scripts/launch.py --ui

    # Simulated sensor
    python scripts/launch.py --source sim --ui

    # Real Arduino over USB serial
    python scripts/launch.py --source serial --ui
```

- [ ] **Step 4: Verify the full pipeline end-to-end**

```bash
uv run ruff check src/biomusic/ble_reader.py scripts/launch.py
uv run python -m pytest tests/ -v
uv run python scripts/launch.py --ui
```

Expected: the board is discovered, the terminal bar and note name track the
electrode, and `http://localhost:8765` shows the waveform with a live note name.

Re-run the checks written for the serial version (they are transport-agnostic):
the MIDI monitor must show strict `note_off`/`note_on` alternation with velocity
from `note_mapping.yaml`, and the WebSocket state must carry one channel plus a
`note` field.

- [ ] **Step 5: Confirm link loss releases the note**

With Logic Pro (or the MIDI monitor) receiving and a note sounding, power the
board off. Expected: `note_off` within ~1 s (`stale_timeout_s`) — no stuck note.
This is the behavior Task 2's `test_returns_zero_once_stale` locks in.

- [ ] **Step 6: Update the README**

In `README.md`: retitle to note the BLE transport, replace the "PYTHON BRIDGE"
input arrow in the pipeline diagram (`USB Serial` → `BLE notify (FFF0/FFF1)`),
add the GATT contract table and `config/ble.yaml` to the config section, list
`ble_reader.py` in the project structure, and lead the Run section with
`--source ble`. Add a troubleshooting line: if the board is never found, the
first suspect is a missing `AT+GAPSETADVDATA` — the service UUID is then absent
from the advertisement and service-filtered scanning cannot see it.

- [ ] **Step 7: Commit**

```bash
git add config/ble.yaml scripts/launch.py README.md
git commit -m "feat(ble): add --source ble to the launcher and document the transport"
```

---

## Self-Review

**Spec coverage:**

| Spec section | Task |
|---|---|
| Hardware / pin layout | Task 1 (firmware header comments) |
| GATT contract (FFF0/FFF1, uint16 LE, name) | Task 1 steps 2, Task 4 step 1 |
| `AT+GAPSETADVDATA` mandatory | Task 1 step 2, Task 3 step 3 failure hint, Task 4 step 6 |
| Sampling 100 Hz / notify ≈33 Hz | Task 1 step 2 (`NOTIFY_EVERY`) |
| `BLEReader` interface + daemon thread | Task 3 step 2 |
| Approach A (thread + cache) | Task 2 (`LatestValue`) + Task 3 |
| Stale → 0 → note off | Task 2 (tests + impl), verified Task 3 step 4, Task 4 step 5 |
| `config/ble.yaml` | Task 4 step 1 |
| `--source ble` integration | Task 4 steps 2-3 |
| `bleak` dependency | Task 3 step 1 |
| README | Task 4 step 6 |
| Verification: `ATI` | Task 1 step 4 |
| Verification: compile | Task 1 step 3 |
| Verification: probe script | Task 3 step 3 |
| Verification: `--source ble --ui` + MIDI/WS checks | Task 4 step 4 |
| Verification: link loss | Task 3 step 4, Task 4 step 5 |

No gaps.

**Deviation from spec, deliberate:** the spec specified
`DATATYPE=3` (INTEGER); the plan uses `DATATYPE=2` (BYTEARRAY) with explicit
little-endian hex bytes. INTEGER packing depends on firmware interpretation,
whereas the byte form is what Adafruit's own examples use and is
unambiguous. The wire format the spec guarantees (uint16 little-endian) is
unchanged, so nothing downstream is affected. The spec is updated to match.

**Placeholder scan:** none — every code step carries complete code.

**Type consistency:** `LatestValue(stale_timeout, clock)` / `update(bytes)` /
`get() -> int` / `fresh: bool` are defined in Task 2 and used unchanged in
Task 3. `BLEReader(...)` keyword names in Task 3 step 2 match the call site in
Task 4 step 2 exactly (`service_uuid`, `char_uuid`, `device_name`,
`scan_timeout`, `stale_timeout`, `reconnect_delay`, `n_sensors`).
`read() -> list[int]` matches the `values = reader.read()[0]` use already in
`run_bridge()`.

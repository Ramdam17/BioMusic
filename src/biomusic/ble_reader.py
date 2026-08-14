"""
BLE transport for the BioMusic capacitive sensor.

The sensor board (Adafruit Feather 32u4 Bluefruit LE) advertises a custom
service and notifies a uint16 little-endian reading at ~30 Hz. This module
exposes that stream behind the same synchronous interface as SerialReader
(.read() -> list[int]) so the bridge loop stays transport-agnostic.

Architecture:
    daemon thread (own asyncio loop)          main thread
      scan by service UUID                      bridge loop @ 30 Hz
        -> connect -> start_notify                |
          -> LatestValue.update(payload)  ---->  read() -> [value]

Mirrors the pattern web_server.py already uses to run uvicorn alongside the
synchronous bridge loop.
"""

from __future__ import annotations

import asyncio
import logging
import threading
import time
from typing import Callable

logger = logging.getLogger(__name__)

# Payload width of the 0xFFF1 characteristic
PAYLOAD_BYTES = 2

# How often the BLE task re-checks the link, in seconds. Bounds how quickly
# close() and disconnections are noticed.
_LINK_POLL_INTERVAL = 0.2


class LatestValue:
    """
    Cache of the most recent BLE reading, with staleness handling.

    Written by the BLE notification callback, read by the bridge loop. Single
    attribute assignments are atomic under CPython's GIL — the same assumption
    BridgeState already relies on.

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

        Payloads shorter than 2 bytes are ignored — a truncated notification
        must not corrupt the last good reading. Extra bytes are ignored.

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


class BLEReader:
    """
    Reads capacitive sensor values from a BLE peripheral.

    Same interface as SerialReader and SensorSimulator: call .read() to get a
    list of raw integer sensor values. A daemon thread runs its own asyncio
    event loop that scans, connects, subscribes, and reconnects on drop.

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
        logger.info("BLE reader started — looking for service %s", self._service_uuid)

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
        """Scan, connect, subscribe; reconnect until close() is called."""
        from bleak import BleakClient

        while self._running:
            device = await self._discover()
            if device is None:
                logger.warning(
                    "No BLE peripheral found — retrying in %.1fs", self._reconnect_delay
                )
                await asyncio.sleep(self._reconnect_delay)
                continue

            try:
                async with BleakClient(device) as client:
                    await client.start_notify(self._char_uuid, self._on_notify)
                    self._connected = True
                    logger.info("Connected to %s", device.address)

                    # Poll the link rather than sleeping indefinitely, so both
                    # close() and disconnections are noticed promptly.
                    while self._running and client.is_connected:
                        await asyncio.sleep(_LINK_POLL_INTERVAL)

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
            The discovered device, or None if nothing matched.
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

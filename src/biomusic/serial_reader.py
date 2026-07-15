"""
Arduino serial reader for a capacitive biosensor.

Scans USB ports for Arduino boards, connects, and reads one
capacitive sensor value per line (EMA-smoothed on the Arduino).

Values are returned as raw integers with no normalization — the
Arduino may send any range (e.g. 0–1023 for standard ADC, or
larger values for capacitance sensors like MPR121 / FDC1004).

Provides the same interface as SensorSimulator (.read() -> list[int])
so the rest of the MIDI note pipeline works unchanged.

Expected Arduino serial format (one value per line):
    "val\n"   e.g. "512\n"
"""

from __future__ import annotations

import logging
from typing import Optional

import serial
import serial.tools.list_ports

logger = logging.getLogger(__name__)

# USB identifiers commonly used by Arduino boards and clones
ARDUINO_KEYWORDS = (
    "arduino",
    "ch340",
    "cp210",
    "usbmodem",
    "usbserial",
    "ftdi",
    "wchusb",
)


def find_arduino_port() -> Optional[str]:
    """
    Scan serial ports and return the first that looks like an Arduino.

    Checks port description, manufacturer, and device path against
    known Arduino-related keywords.

    Returns
    -------
    str or None
        Device path (e.g. '/dev/cu.usbmodem14101') if found, else None.
    """
    ports = serial.tools.list_ports.comports()
    for port in ports:
        searchable = " ".join(
            filter(None, [port.description, port.manufacturer, port.device])
        ).lower()
        if any(kw in searchable for kw in ARDUINO_KEYWORDS):
            logger.info("Found Arduino-like device: %s (%s)", port.device, port.description)
            return port.device

    logger.warning("No Arduino-like device found among %d serial ports", len(ports))
    return None


class SerialReader:
    """
    Reads capacitive sensor values from an Arduino over serial.

    Same interface as SensorSimulator: call .read() to get a
    list of raw integer sensor values.

    Parameters
    ----------
    port : str or None
        Serial port path. If None, auto-detects Arduino.
    baudrate : int
        Serial baudrate (default: 115200).
    n_sensors : int
        Number of expected sensor values per line (default: 1).

    Raises
    ------
    ConnectionError
        If no Arduino is found or the port cannot be opened.
    """

    def __init__(
        self,
        port: Optional[str] = None,
        baudrate: int = 115200,
        n_sensors: int = 1,
    ) -> None:
        if port is None:
            port = find_arduino_port()
        if port is None:
            raise ConnectionError(
                "No Arduino found. Connect a board or use --port to specify manually."
            )

        self._n_sensors = n_sensors
        self._last_values = [0] * n_sensors

        self._serial = serial.Serial(port, baudrate, timeout=1.0)
        logger.info("Connected to %s @ %d baud", port, baudrate)

        # Flush any partial line sitting in the buffer after connection
        self._serial.reset_input_buffer()

    def read(self) -> list[int]:
        """
        Read one line from Arduino and return raw sensor values.

        If the line is malformed or the serial read times out, returns
        the last known good values (holds steady rather than jumping).

        Returns
        -------
        list[int]
            One raw integer value per sensor, in whatever range the
            Arduino firmware produces (e.g. 0–1023 for ADC, or larger
            for capacitance sensors).
        """
        try:
            self._serial.reset_input_buffer()  # flush backlog — always read the freshest line
            raw_line = self._serial.readline().decode("ascii", errors="replace").strip()
        except serial.SerialException as exc:
            logger.error("Serial read error: %s", exc)
            return self._last_values

        if not raw_line:
            return self._last_values

        parts = raw_line.split(",")
        if len(parts) != self._n_sensors:
            logger.debug("Malformed line (expected %d values): %r", self._n_sensors, raw_line)
            return self._last_values

        try:
            values = [int(p.strip()) for p in parts]
        except ValueError:
            logger.debug("Non-integer value in line: %r", raw_line)
            return self._last_values

        self._last_values = values
        return values

    def close(self) -> None:
        """Close the serial connection."""
        if self._serial and self._serial.is_open:
            self._serial.close()
            logger.info("Serial port closed")

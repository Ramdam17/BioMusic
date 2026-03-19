"""
Piecewise sensor-to-MIDI-CC mapping with per-channel calibration.

Capacitive biosensors have two useful ranges — proximity (approach)
and touch — separated by a dead zone. This module maps raw Arduino
values (non-negative integers, range depends on sensor) to MIDI CC
(0–127) using a 5-segment piecewise function with per-channel
thresholds (a, b, c, d).

The mapping:
    signal < a           →  CC = 0           (idle)
    a ≤ signal < b       →  CC ∈ [0, 48]     (proximity, linear)
    b ≤ signal < c       →  CC = 48          (dead zone / transition)
    c ≤ signal < d       →  CC ∈ [48, 127]   (touch, linear)
    signal ≥ d           →  CC = 127         (saturated)

The split point at CC=48 is fixed. Thresholds a, b, c, d are
independently configurable per channel.

Reference:
    Inspired by standard capacitive sensor calibration practices
    for musical interfaces. See Miranda & Wanderley (2006),
    New Digital Musical Instruments, Chapter 3.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path

import yaml

logger = logging.getLogger(__name__)

# Fixed split point between proximity and touch zones
CC_SPLIT = 48
CC_MAX = 127
CC_TOUCH_RANGE = CC_MAX - CC_SPLIT  # 79


@dataclass
class ChannelCalibration:
    """Calibration thresholds for one sensor channel.

    Parameters
    ----------
    name : str
        Human-readable channel name (e.g., 'drone', 'texture').
    a : int
        Lower bound of proximity zone (non-negative integer).
    b : int
        Upper bound of proximity zone (non-negative integer).
    c : int
        Lower bound of touch zone (non-negative integer).
    d : int
        Upper bound of touch zone (non-negative integer).

    Invariant: 0 ≤ a < b < c < d.
    """

    name: str
    a: int = 100
    b: int = 400
    c: int = 500
    d: int = 900

    def to_dict(self) -> dict:
        """Serialize to a plain dict for YAML export."""
        return {"name": self.name, "a": self.a, "b": self.b, "c": self.c, "d": self.d}

    @classmethod
    def from_dict(cls, data: dict) -> ChannelCalibration:
        """Deserialize from a plain dict (YAML import)."""
        return cls(
            name=data["name"],
            a=int(data["a"]),
            b=int(data["b"]),
            c=int(data["c"]),
            d=int(data["d"]),
        )


def piecewise_map(raw_value: int, cal: ChannelCalibration) -> int:
    """
    Map a raw sensor value to MIDI CC (0–127) using piecewise calibration.

    Parameters
    ----------
    raw_value : int
        Raw reading from the Arduino (non-negative integer, range depends on sensor).
    cal : ChannelCalibration
        Per-channel thresholds defining the mapping zones.

    Returns
    -------
    int
        MIDI CC value in [0, 127].
    """
    if raw_value < cal.a:
        return 0
    if raw_value < cal.b:
        return round((raw_value - cal.a) / (cal.b - cal.a) * CC_SPLIT)
    if raw_value < cal.c:
        return CC_SPLIT
    if raw_value < cal.d:
        return round(CC_SPLIT + (raw_value - cal.c) / (cal.d - cal.c) * CC_TOUCH_RANGE)
    return CC_MAX


def default_calibrations() -> list[ChannelCalibration]:
    """Return 3 channels with sensible default thresholds."""
    return [
        ChannelCalibration(name="channel_1", a=100, b=400, c=500, d=900),
        ChannelCalibration(name="channel_2", a=100, b=400, c=500, d=900),
        ChannelCalibration(name="channel_3", a=100, b=400, c=500, d=900),
    ]


def load_calibration(path: Path) -> tuple[list[ChannelCalibration], int | None]:
    """
    Load calibration profiles from a YAML file.

    Parameters
    ----------
    path : Path
        Path to the calibration YAML file.

    Returns
    -------
    tuple[list[ChannelCalibration], int | None]
        Calibrations per channel and optional max_override value.
    """
    if not path.exists():
        logger.warning("Calibration file not found: %s — using defaults", path)
        return default_calibrations(), None

    with open(path) as f:
        data = yaml.safe_load(f)

    channels = data.get("channels", [])
    calibrations = [ChannelCalibration.from_dict(ch) for ch in channels]
    raw_max = data.get("max_override")
    max_override = int(raw_max) if raw_max is not None else None
    logger.info("Loaded %d calibration(s) from %s (max_override=%s)", len(calibrations), path, max_override)
    return calibrations, max_override


def save_calibration(
    calibrations: list[ChannelCalibration],
    path: Path,
    max_override: int | None = None,
) -> None:
    """
    Save calibration profiles to a YAML file.

    Parameters
    ----------
    calibrations : list[ChannelCalibration]
        One calibration per channel.
    path : Path
        Destination path for the YAML file.
    max_override : int | None
        Optional fixed Y-axis / slider max. None means dynamic auto-expand.
    """
    data = {
        "channels": [cal.to_dict() for cal in calibrations],
        "max_override": max_override,
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w") as f:
        yaml.dump(data, f, default_flow_style=False, sort_keys=False)
    logger.info("Saved %d calibration(s) to %s", len(calibrations), path)

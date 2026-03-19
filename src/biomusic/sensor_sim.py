"""
Simulated capacitive sensor input using 1D Perlin noise.

Generates smooth, organic signals (0.0–1.0) that mimic the slow
fluctuations of a capacitive touch sensor on plants or skin.

When the real Arduino is connected, replace this module with a
SerialReader that reads from the USB port.

Reference:
    Perlin, K. (1985). An image synthesizer. ACM SIGGRAPH Computer
    Graphics, 19(3), 287–296.
"""

from __future__ import annotations

import math
import random


def _fade(t: float) -> float:
    """Perlin smoothstep: 6t^5 - 15t^4 + 10t^3."""
    return t * t * t * (t * (t * 6.0 - 15.0) + 10.0)


def _lerp(a: float, b: float, t: float) -> float:
    """Linear interpolation."""
    return a + t * (b - a)


class PerlinNoise1D:
    """Simple 1D Perlin noise generator.

    Parameters
    ----------
    seed : int
        Random seed for reproducibility.
    n_grad : int
        Number of gradient points on the grid. More = longer before
        the pattern repeats.
    """

    def __init__(self, seed: int = 42, n_grad: int = 256) -> None:
        rng = random.Random(seed)
        self._gradients = [rng.uniform(-1.0, 1.0) for _ in range(n_grad)]
        self._n = n_grad

    def sample(self, x: float) -> float:
        """
        Sample noise at position x.

        Parameters
        ----------
        x : float
            Position along the 1D noise function.

        Returns
        -------
        float
            Noise value, roughly in [-0.5, 0.5] (clamped to [0, 1]
            by the caller if needed).
        """
        xi = int(math.floor(x)) % self._n
        xf = x - math.floor(x)

        g0 = self._gradients[xi]
        g1 = self._gradients[(xi + 1) % self._n]

        d0 = g0 * xf
        d1 = g1 * (xf - 1.0)

        return _lerp(d0, d1, _fade(xf))


class SensorSimulator:
    """
    Simulates 3 capacitive touch sensors with Perlin noise.

    Each sensor produces a smooth signal in [0.0, 1.0] that evolves
    independently at a slightly different speed, avoiding correlation
    between channels.

    Parameters
    ----------
    n_sensors : int
        Number of simulated sensors (default: 3).
    seed : int
        Base random seed. Each sensor uses seed + i.
    speeds : tuple[float, ...]
        Rate at which each sensor's noise position advances per tick.
        Different speeds prevent the sensors from moving in lockstep.

    Example
    -------
    >>> sim = SensorSimulator()
    >>> values = sim.read()
    >>> len(values)
    3
    >>> all(0.0 <= v <= 1.0 for v in values)
    True
    """

    def __init__(
        self,
        n_sensors: int = 3,
        seed: int = 42,
        speeds: tuple[float, ...] = (0.02, 0.015, 0.025),
    ) -> None:
        self._noises = [PerlinNoise1D(seed=seed + i) for i in range(n_sensors)]
        self._positions = [0.0] * n_sensors
        self._speeds = speeds[:n_sensors]

    def read(self) -> list[int]:
        """
        Read current simulated sensor values.

        Advances each sensor's noise position and returns values
        scaled to 0–1023 (classic Arduino ADC range), matching the
        integer interface used by SerialReader.

        Returns
        -------
        list[int]
            One value per sensor, in [0, 1023].
        """
        values: list[int] = []
        for i, noise in enumerate(self._noises):
            raw = noise.sample(self._positions[i])
            # Perlin output is roughly [-0.5, 0.5], map to [0, 1023]
            scaled = round(max(0.0, min(1.0, raw + 0.5)) * 1023)
            values.append(scaled)
            self._positions[i] += self._speeds[i]

        return values

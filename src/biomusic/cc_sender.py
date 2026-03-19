"""
MIDI CC sender with exponential moving average (EMA) smoothing.

Receives raw sensor values (0.0–1.0), applies EMA smoothing, and
sends MIDI CC messages only when the rounded value (0–127) changes.
This avoids flooding Logic Pro with redundant CC messages.

The EMA formula:
    smoothed = alpha * new_value + (1 - alpha) * smoothed

A lower alpha means more smoothing (slower response).
A higher alpha means less smoothing (faster, more reactive).
"""

from __future__ import annotations

import logging

import mido

from biomusic.calibration import ChannelCalibration, piecewise_map

logger = logging.getLogger(__name__)


class CCSender:
    """
    Sends smoothed MIDI CC messages on a specific channel.

    Parameters
    ----------
    port : mido.ports.BaseOutput
        An open mido output port (virtual or hardware).
    channel : int
        MIDI channel (0-indexed: 0 = Logic channel 1).
    cc_number : int
        MIDI CC number to send (e.g., 20, 21, 22).
    alpha : float
        EMA smoothing factor in (0, 1]. Lower = smoother.
        Default 0.15 gives a gentle, organic response.

    Example
    -------
    >>> port = mido.open_output("BioMusic", virtual=True)
    >>> sender = CCSender(port, channel=0, cc_number=20, alpha=0.15)
    >>> sender.send(0.7)  # sends CC if value changed
    """

    def __init__(
        self,
        port: mido.ports.BaseOutput,
        channel: int,
        cc_number: int,
        alpha: float = 0.15,
    ) -> None:
        self._port = port
        self._channel = channel
        self._cc_number = cc_number
        self._alpha = alpha
        self._smoothed: float = 0.0
        self._last_cc_value: int = -1  # force first send

    @property
    def cc_value(self) -> int:
        """Current smoothed CC value (0–127)."""
        return min(127, max(0, round(self._smoothed)))

    def send(self, raw_value: float) -> bool:
        """
        Apply EMA smoothing and send CC if the integer value changed.

        Parameters
        ----------
        raw_value : float
            New sensor reading in [0.0, 1.0].

        Returns
        -------
        bool
            True if a CC message was actually sent (value changed).
        """
        # EMA: smoothed = alpha * new + (1 - alpha) * old
        self._smoothed = self._alpha * (raw_value * 127) + (1 - self._alpha) * self._smoothed

        cc_int = self.cc_value

        if cc_int == self._last_cc_value:
            return False

        msg = mido.Message(
            "control_change",
            channel=self._channel,
            control=self._cc_number,
            value=cc_int,
        )
        self._port.send(msg)
        self._last_cc_value = cc_int
        return True

    def send_calibrated(self, raw_int: int, cal: ChannelCalibration) -> bool:
        """
        Map a raw sensor value through piecewise calibration, apply EMA, and send CC.

        Parameters
        ----------
        raw_int : int
            Raw ADC reading from the Arduino (0–1023).
        cal : ChannelCalibration
            Per-channel calibration thresholds.

        Returns
        -------
        bool
            True if a CC message was actually sent (value changed).
        """
        cc_target = piecewise_map(raw_int, cal)

        # EMA on the CC value (not the raw signal) — keeps threshold transitions sharp
        self._smoothed = self._alpha * cc_target + (1 - self._alpha) * self._smoothed

        cc_int = self.cc_value

        if cc_int == self._last_cc_value:
            return False

        msg = mido.Message(
            "control_change",
            channel=self._channel,
            control=self._cc_number,
            value=cc_int,
        )
        self._port.send(msg)
        self._last_cc_value = cc_int
        return True

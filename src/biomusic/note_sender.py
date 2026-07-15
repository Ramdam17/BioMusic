"""
MIDI note sender with exponential moving average (EMA) smoothing.

Receives raw sensor values, maps them through the piecewise calibration
(0–127), then quantizes the result to a pitch drawn from a pre-computed
note pool (a musical scale within a note range). Sends note_on/note_off
pairs only when the active pitch changes — never two overlapping notes.

Value semantics (same zones as the CC pipeline):
    calibrated value 0      →  silence (note_off, no active note)
    calibrated value 1–127  →  pitch index into the note pool (linear)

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

# All Notes Off — MIDI CC 123, safety net against stuck notes in the DAW
CC_ALL_NOTES_OFF = 123

_NOTE_NAMES = ("C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B")


def midi_to_note_name(note: int) -> str:
    """
    Convert a MIDI note number to a note name (C4 = 60 convention).

    Parameters
    ----------
    note : int
        MIDI note number (0–127).

    Returns
    -------
    str
        Note name with octave, e.g. 'E3', 'F#4'.

    Example
    -------
    >>> midi_to_note_name(60)
    'C4'
    >>> midi_to_note_name(38)
    'D2'
    """
    return f"{_NOTE_NAMES[note % 12]}{note // 12 - 1}"


class NoteSender:
    """
    Sends scale-quantized MIDI notes on a specific channel.

    Same smoothing/dedup pattern as CCSender, but the smoothed 0–127
    value selects a pitch from `note_pool` instead of a CC value.
    On pitch change: note_off(previous) then note_on(new, velocity).

    Parameters
    ----------
    port : mido.ports.BaseOutput
        An open mido output port (virtual or hardware).
    channel : int
        MIDI channel (0-indexed: 0 = Logic channel 1).
    note_pool : list[int]
        Sorted MIDI note numbers to quantize to (e.g. a pentatonic
        scale over C2–C6). Must be non-empty.
    velocity : int
        Fixed note_on velocity (1–127).
    alpha : float
        EMA smoothing factor in (0, 1]. Lower = smoother.
        Default 0.15 gives a gentle, organic response.

    Example
    -------
    >>> port = mido.open_output("BioMusic", virtual=True)
    >>> pool = [38, 41, 43, 45, 48]  # D minor pentatonic, one octave
    >>> sender = NoteSender(port, channel=0, note_pool=pool, velocity=100)
    >>> sender.send_calibrated(512, cal)  # sends note_on if pitch changed
    """

    def __init__(
        self,
        port: mido.ports.BaseOutput,
        channel: int,
        note_pool: list[int],
        velocity: int,
        alpha: float = 0.15,
    ) -> None:
        if not note_pool:
            raise ValueError("note_pool is empty — check note_min/note_max and scale in config")
        if not 1 <= velocity <= 127:
            raise ValueError(f"velocity must be in [1, 127], got {velocity}")

        self._port = port
        self._channel = channel
        self._note_pool = sorted(note_pool)
        self._velocity = velocity
        self._alpha = alpha
        self._smoothed: float = 0.0
        self._active_note: int | None = None

    @property
    def value(self) -> int:
        """Current smoothed calibrated value (0–127)."""
        return min(127, max(0, round(self._smoothed)))

    @property
    def note(self) -> int | None:
        """Currently sounding MIDI note number, or None if silent."""
        return self._active_note

    @property
    def note_name(self) -> str:
        """Name of the currently sounding note (e.g. 'E3'), or '—' if silent."""
        if self._active_note is None:
            return "—"
        return midi_to_note_name(self._active_note)

    def send_calibrated(self, raw_int: int, cal: ChannelCalibration) -> bool:
        """
        Map a raw sensor value to a pitch and send note events on change.

        Parameters
        ----------
        raw_int : int
            Raw reading from the Arduino (non-negative integer).
        cal : ChannelCalibration
            Calibration thresholds (a, b, c, d).

        Returns
        -------
        bool
            True if any MIDI message was actually sent (pitch changed
            or note released).
        """
        target = piecewise_map(raw_int, cal)

        # EMA on the calibrated value (not the raw signal) — keeps threshold transitions sharp
        self._smoothed = self._alpha * target + (1 - self._alpha) * self._smoothed

        v = self.value

        if v == 0:
            if self._active_note is None:
                return False
            self._note_off(self._active_note)
            self._active_note = None
            return True

        # Linear map 1–127 → pool index
        idx = round((v - 1) / 126 * (len(self._note_pool) - 1))
        new_note = self._note_pool[idx]

        if new_note == self._active_note:
            return False

        if self._active_note is not None:
            self._note_off(self._active_note)
        self._port.send(
            mido.Message(
                "note_on",
                channel=self._channel,
                note=new_note,
                velocity=self._velocity,
            )
        )
        self._active_note = new_note
        return True

    def all_notes_off(self) -> None:
        """Release the active note and send All Notes Off (CC 123).

        Call before closing the MIDI port — prevents stuck notes in
        Logic Pro when the bridge shuts down mid-note.
        """
        if self._active_note is not None:
            self._note_off(self._active_note)
            self._active_note = None
        self._port.send(
            mido.Message(
                "control_change",
                channel=self._channel,
                control=CC_ALL_NOTES_OFF,
                value=0,
            )
        )
        logger.info("All notes off sent on channel %d", self._channel + 1)

    def _note_off(self, note: int) -> None:
        """Send a note_off for the given note."""
        self._port.send(
            mido.Message("note_off", channel=self._channel, note=note, velocity=0)
        )

"""
MIDI file generator for BioMusic.

Converts TrackPattern objects into standard MIDI files (.mid) using mido.
Each pattern becomes a single-track Type 0 MIDI file that can be imported
into Logic Pro X and looped.

Reference:
    MIDI 1.0 Detailed Specification, Document Version 4.2.1,
    The MIDI Manufacturers Association (1996).
"""

from __future__ import annotations

import logging
from pathlib import Path

import mido

from biomusic.patterns import TrackPattern

logger = logging.getLogger(__name__)

TICKS_PER_BEAT: int = 480


def _beats_to_ticks(beats: float) -> int:
    """Convert a duration in beats to MIDI ticks.

    Parameters
    ----------
    beats : float
        Duration in beats (quarter notes).

    Returns
    -------
    int
        Duration in MIDI ticks (rounded to nearest integer).
    """
    return round(beats * TICKS_PER_BEAT)


def generate_midi_file(pattern: TrackPattern, output_path: Path) -> Path:
    """
    Generate a MIDI file from a TrackPattern.

    Creates a Type 0 (single-track) MIDI file with:
    - Tempo meta-event
    - Track name meta-event
    - All note_on/note_off pairs sorted by time
    - End-of-track marker at the exact loop boundary

    Parameters
    ----------
    pattern : TrackPattern
        The musical pattern to convert.
    output_path : Path
        Destination path for the .mid file.

    Returns
    -------
    Path
        The path to the generated file.

    Example
    -------
    >>> from biomusic.patterns import ambient_drone_pattern
    >>> generate_midi_file(ambient_drone_pattern(), Path("drone.mid"))
    PosixPath('drone.mid')
    """
    mid = mido.MidiFile(ticks_per_beat=TICKS_PER_BEAT)
    track = mido.MidiTrack()
    mid.tracks.append(track)

    # Meta events: tempo and track name
    tempo = mido.bpm2tempo(pattern.bpm)
    track.append(mido.MetaMessage("set_tempo", tempo=tempo, time=0))
    track.append(mido.MetaMessage("track_name", name=pattern.name, time=0))

    # Build a flat list of (absolute_tick, message) pairs
    events: list[tuple[int, mido.Message]] = []

    for note in pattern.events:
        on_tick = _beats_to_ticks(note.start_beat)
        off_tick = _beats_to_ticks(note.start_beat + note.duration_beats)

        events.append((on_tick, mido.Message(
            "note_on", channel=pattern.channel,
            note=note.pitch, velocity=note.velocity,
        )))
        events.append((off_tick, mido.Message(
            "note_off", channel=pattern.channel,
            note=note.pitch, velocity=0,
        )))

    # Sort by absolute tick; note_off before note_on at same tick
    # (ensures clean transitions at section boundaries)
    events.sort(key=lambda e: (e[0], 0 if e[1].type == "note_off" else 1))

    # Convert absolute ticks to delta times
    current_tick = 0
    for abs_tick, msg in events:
        delta = abs_tick - current_tick
        msg.time = delta
        track.append(msg)
        current_tick = abs_tick

    # End-of-track at the exact loop boundary
    total_ticks = _beats_to_ticks(pattern.loop_bars * 4)  # 4 beats per bar
    remaining = total_ticks - current_tick
    track.append(mido.MetaMessage("end_of_track", time=max(0, remaining)))

    # Write file
    output_path.parent.mkdir(parents=True, exist_ok=True)
    mid.save(str(output_path))
    logger.info("Generated %s (%d events, %d ticks)", output_path, len(events), total_ticks)

    return output_path

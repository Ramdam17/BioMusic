"""
Musical pattern definitions for BioMusic.

Patterns are described in musical time (beats) and converted to MIDI
ticks by the generator. Each factory function returns a TrackPattern
ready for MIDI export.
"""

from __future__ import annotations

import random
from dataclasses import dataclass, field

from biomusic.scales import note_to_midi


@dataclass
class NoteEvent:
    """A single note in musical time.

    Parameters
    ----------
    pitch : int
        MIDI note number (0–127).
    velocity : int
        Note velocity (0–127).
    start_beat : float
        Start position in beats from the beginning of the pattern.
    duration_beats : float
        Duration in beats.
    """

    pitch: int
    velocity: int
    start_beat: float
    duration_beats: float


@dataclass
class TrackPattern:
    """A named sequence of note events on a specific MIDI channel.

    Parameters
    ----------
    name : str
        Human-readable track name (used as MIDI track name meta-event).
    channel : int
        MIDI channel (0-indexed internally; channel 0 = Logic Pro channel 1).
    events : list[NoteEvent]
        All note events in the pattern, in any order (sorted during export).
    loop_bars : int
        Total length of the pattern in bars (4/4 time assumed).
    bpm : int
        Tempo in beats per minute.
    """

    name: str
    channel: int
    events: list[NoteEvent] = field(default_factory=list)
    loop_bars: int = 16
    bpm: int = 60


# ---------------------------------------------------------------------------
# Ambient pattern factories
# ---------------------------------------------------------------------------


def ambient_drone_pattern() -> TrackPattern:
    """
    Meditative drone pad pattern in D Dorian.

    Two-note sustained intervals (root+fifth, minor third+seventh, etc.)
    shifting every 4 bars over 16 bars. Returns to the root chord at the
    end for seamless looping.

    Reference:
        Inspired by Nils Frahm's layered drone approach and Brian Eno's
        ambient generative concepts (Music for Airports, 1978).
    """
    pattern = TrackPattern(name="Ambient Drone", channel=0, loop_bars=16, bpm=60)

    # Each chord is a pair of notes sustained for 4 bars (16 beats)
    chords: list[tuple[str, str, int]] = [
        # (note1, note2, velocity)
        ("D2", "A2", 65),   # bars 1-4: root + fifth
        ("F2", "C3", 60),   # bars 5-8: minor third + seventh
        ("G2", "D3", 63),   # bars 9-12: fourth + octave
        ("D2", "A2", 65),   # bars 13-16: return to root (seamless loop)
    ]

    beats_per_section = 16.0  # 4 bars × 4 beats

    for i, (n1, n2, vel) in enumerate(chords):
        start = i * beats_per_section
        # Legato: notes sustain the full 4 bars
        pattern.events.append(NoteEvent(
            pitch=note_to_midi(n1), velocity=vel,
            start_beat=start, duration_beats=beats_per_section,
        ))
        pattern.events.append(NoteEvent(
            pitch=note_to_midi(n2), velocity=vel,
            start_beat=start, duration_beats=beats_per_section,
        ))

    return pattern


def ambient_texture_pattern() -> TrackPattern:
    """
    Atmospheric texture layer — sparse, high-register notes in D Dorian.

    Single notes placed irregularly with varying velocities and durations,
    creating a breathing, shimmering layer above the drone.
    """
    pattern = TrackPattern(name="Ambient Texture", channel=1, loop_bars=16, bpm=60)

    rng = random.Random(42)  # fixed seed for reproducibility

    # Hand-crafted note placements (beat, note, duration, base_velocity)
    # Irregular spacing is intentional — avoids mechanical feel
    texture_notes: list[tuple[float, str, float, int]] = [
        (0.0,  "D4",  3.0, 55),
        (4.5,  "A4",  2.5, 45),
        (8.0,  "E4",  3.5, 60),
        (13.0, "G4",  2.0, 50),
        (17.5, "F4",  3.0, 65),
        (22.0, "A4",  2.5, 40),
        (25.0, "D5",  4.0, 70),
        (30.5, "C5",  2.0, 50),
        (34.0, "B4",  3.0, 55),
        (38.5, "G4",  2.5, 45),
        (42.0, "A4",  3.5, 60),
        (46.0, "E4",  2.0, 50),
        (50.5, "F4",  3.0, 55),
        (54.0, "D5",  2.5, 65),
        (58.0, "A4",  3.0, 45),
        (62.0, "D4",  2.0, 50),  # ends near loop point, resolves to root
    ]

    for start, note, dur, base_vel in texture_notes:
        # Humanize velocity slightly
        vel = max(30, min(127, base_vel + rng.randint(-8, 8)))
        pattern.events.append(NoteEvent(
            pitch=note_to_midi(note), velocity=vel,
            start_beat=start, duration_beats=dur,
        ))

    return pattern


def ambient_hang_pattern() -> TrackPattern:
    """
    Sparse hang drum pattern in D minor pentatonic.

    A 2-bar rhythmic cell repeated 8 times across 16 bars with humanized
    velocities. Short percussive notes (~0.25 beats) suit the resonant
    character of a hang drum.

    The pentatonic scale (D F G A C) is the natural tuning of most
    hang drums and handpans.
    """
    pattern = TrackPattern(name="Ambient Hang", channel=2, loop_bars=16, bpm=60)

    rng = random.Random(123)  # fixed seed for reproducibility

    # 2-bar cell: (beat_offset, note, base_velocity)
    # Beats 0–7 span 2 bars of 4/4
    cell: list[tuple[float, str, int]] = [
        (0.0,  "D4", 85),    # downbeat accent
        (1.5,  "A4", 55),    # offbeat ghost note
        (3.0,  "G4", 70),    # beat 4
        (5.0,  "F4", 60),    # bar 2, beat 2
        (6.5,  "C5", 50),    # bar 2, offbeat
        (7.0,  "D4", 65),    # bar 2, beat 4
    ]

    beats_per_cell = 8.0  # 2 bars

    for repetition in range(8):
        cell_start = repetition * beats_per_cell

        # Variation: bars 9-12 (repetitions 4-5) are sparser
        sparse = repetition in (4, 5)

        for beat_offset, note, base_vel in cell:
            # Skip some notes in sparse sections
            if sparse and rng.random() < 0.35:
                continue

            vel = max(30, min(127, base_vel + rng.randint(-10, 10)))
            pattern.events.append(NoteEvent(
                pitch=note_to_midi(note), velocity=vel,
                start_beat=cell_start + beat_offset,
                duration_beats=0.25,  # short percussive hit
            ))

    return pattern

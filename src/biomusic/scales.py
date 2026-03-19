"""
Musical scales and note-to-MIDI mappings for BioMusic.

MIDI note numbering follows the convention where C4 (Middle C) = 60.
Each semitone = +1, each octave = +12.

Reference:
    MIDI 1.0 Specification, MIDI Manufacturers Association (1983).
"""

# Semitone offsets from C for each note name
_NOTE_SEMITONES: dict[str, int] = {
    "C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11,
}

# Scale definitions as semitone intervals from root
SCALES: dict[str, tuple[int, ...]] = {
    "dorian": (0, 2, 3, 5, 7, 9, 10),          # D E F G A B C
    "minor_pentatonic": (0, 3, 5, 7, 10),       # D F G A C
    "natural_minor": (0, 2, 3, 5, 7, 8, 10),    # D E F G A Bb C
    "major": (0, 2, 4, 5, 7, 9, 11),            # C D E F G A B
}


def note_to_midi(name: str) -> int:
    """
    Convert a note name (e.g., 'D2', 'A4', 'C5') to a MIDI note number.

    Uses the convention C4 = 60 (Middle C).

    Parameters
    ----------
    name : str
        Note name with octave, e.g. 'D2', 'F#4', 'Bb3'.
        Sharps (#) and flats (b) are supported.

    Returns
    -------
    int
        MIDI note number (0–127).

    Example
    -------
    >>> note_to_midi("D2")
    38
    >>> note_to_midi("A4")
    69
    """
    # Parse note letter, accidental, and octave
    letter = name[0].upper()
    rest = name[1:]

    accidental = 0
    if rest and rest[0] == "#":
        accidental = 1
        rest = rest[1:]
    elif rest and rest[0] == "b":
        accidental = -1
        rest = rest[1:]

    octave = int(rest)
    return _NOTE_SEMITONES[letter] + accidental + (octave + 1) * 12


def scale_notes(root: str, scale_name: str, octave_range: tuple[int, int] = (2, 5)) -> list[int]:
    """
    Generate all MIDI note numbers for a scale across an octave range.

    Parameters
    ----------
    root : str
        Root note letter (e.g., 'D', 'C', 'A').
    scale_name : str
        Name of the scale (must be a key in SCALES).
    octave_range : tuple[int, int]
        Inclusive range of octaves to generate, default (2, 5).

    Returns
    -------
    list[int]
        Sorted list of MIDI note numbers within the range.

    Example
    -------
    >>> scale_notes("D", "minor_pentatonic", (4, 4))
    [62, 65, 67, 69, 72]
    """
    intervals = SCALES[scale_name]
    root_semitone = _NOTE_SEMITONES[root[0].upper()]

    notes = []
    for octave in range(octave_range[0], octave_range[1] + 1):
        for interval in intervals:
            midi_num = root_semitone + interval + (octave + 1) * 12
            if 0 <= midi_num <= 127:
                notes.append(midi_num)

    return sorted(notes)

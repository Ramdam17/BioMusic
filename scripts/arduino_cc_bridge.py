#!/usr/bin/env python3
"""
Arduino → MIDI CC Bridge — reads real biosensors and sends CC to Logic Pro X.

Scans USB ports for an Arduino, reads 3 capacitive sensor values
(0–1023 as comma-separated strings), normalizes to 0.0–1.0, and
sends MIDI CC messages via a virtual port named "BioMusic".

Usage:
    python scripts/arduino_cc_bridge.py --ambiance ambient
    python scripts/arduino_cc_bridge.py --ambiance techno --port /dev/cu.usbmodem14101
    python scripts/arduino_cc_bridge.py --ambiance ambient --alpha 0.2 --rate 60

In Logic Pro X:
    1. Go to Preferences → MIDI → Inputs
    2. Enable "BioMusic" as a MIDI input
    3. On each track, set the MIDI input to "BioMusic" and the correct channel
    4. Use Command+L (MIDI Learn) on any plugin parameter to bind it to the CC
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import signal
import sys
import time
from pathlib import Path

import mido
import yaml

from biomusic.calibration import load_calibration
from biomusic.cc_sender import CCSender
from biomusic.serial_reader import SerialReader

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s — %(name)s — %(levelname)s — %(message)s",
)
logger = logging.getLogger(__name__)

CONFIG_PATH = Path(__file__).resolve().parent.parent / "config" / "cc_mapping.yaml"
CALIBRATION_PATH = Path(__file__).resolve().parent.parent / "config" / "calibration.yaml"

# ANSI colors for terminal display
COLORS = ["\033[96m", "\033[93m", "\033[95m"]  # cyan, yellow, magenta
RESET = "\033[0m"


def load_cc_config(ambiance: str) -> list[dict]:
    """
    Load CC mapping for an ambiance from config/cc_mapping.yaml.

    Parameters
    ----------
    ambiance : str
        Ambiance name (e.g., 'ambient', 'techno').

    Returns
    -------
    list[dict]
        List of dicts with keys: name, midi_channel, cc_number.
    """
    with open(CONFIG_PATH) as f:
        config = yaml.safe_load(f)

    ambiance_config = config[ambiance]
    tracks = []
    for name, track_cfg in ambiance_config.items():
        tracks.append({
            "name": name,
            "midi_channel": track_cfg["midi_channel"] - 1,  # mido is 0-indexed
            "cc_number": track_cfg["cc_number"],
        })
    return tracks


def run_bridge(
    ambiance: str,
    alpha: float,
    rate: float,
    port: str | None,
    baudrate: int,
    ui: bool = False,
) -> None:
    """
    Main loop: read Arduino sensors → smooth → send CC → display.

    Parameters
    ----------
    ambiance : str
        Which ambiance config to load.
    alpha : float
        EMA smoothing factor (0, 1].
    rate : float
        Update frequency in Hz.
    port : str or None
        Serial port path, or None for auto-detect.
    baudrate : int
        Serial baudrate.
    ui : bool
        If True, start the web calibration UI server.
    """
    tracks = load_cc_config(ambiance)

    # Connect to Arduino
    try:
        reader = SerialReader(port=port, baudrate=baudrate, n_sensors=len(tracks))
    except ConnectionError as exc:
        logger.error(str(exc))
        sys.exit(1)

    interval = 1.0 / rate

    # Load calibration thresholds
    calibrations, max_override = load_calibration(CALIBRATION_PATH)

    # If needed, start the web UI server
    state = None
    if ui:
        from biomusic.web_server import BridgeState, start_server

        state = BridgeState(
            calibrations=calibrations,
            track_names=[t["name"] for t in tracks],
            max_override=max_override,
        )
        start_server(state)
        logger.info("Web calibration UI available at http://localhost:8765")

    # Open virtual MIDI port — appears as "BioMusic" in Logic Pro
    midi_port = mido.open_output("BioMusic", virtual=True)
    logger.info("Virtual MIDI port 'BioMusic' opened — visible in Logic Pro")

    # Create one CCSender per track
    senders = [
        CCSender(
            port=midi_port,
            channel=t["midi_channel"],
            cc_number=t["cc_number"],
            alpha=alpha,
        )
        for t in tracks
    ]

    # Graceful shutdown on Ctrl+C
    running = True

    def handle_sigint(signum, frame):
        nonlocal running
        running = False

    signal.signal(signal.SIGINT, handle_sigint)

    logger.info(
        "Arduino → MIDI CC for '%s' (%d tracks) at %d Hz, alpha=%.2f — Ctrl+C to stop",
        ambiance, len(tracks), rate, alpha,
    )

    # Header
    track_names = [t["name"] for t in tracks]
    header = "  |  ".join(
        f"{COLORS[i]}{name:>8s} (CC{tracks[i]['cc_number']:>3d} ch{tracks[i]['midi_channel']+1}){RESET}"
        for i, name in enumerate(track_names)
    )
    print(f"\n  {header}\n")

    while running:
        t_start = time.monotonic()

        values = reader.read()

        # Use calibration data (from state if UI is active, else local copy)
        cals = state.calibrations if state else calibrations

        for i, sender in enumerate(senders):
            # reader.read() returns 0.0–1.0 → scale to 0–1023 for piecewise mapping
            raw_int = round(values[i] * 1023)
            sender.send_calibrated(raw_int, cals[i])

        # Stream to WebSocket if UI is active
        if state:
            raw_ints = [round(v * 1023) for v in values]
            state.raw_values = raw_ints
            state.cc_values = [s.cc_value for s in senders]
            loop = getattr(state, "_server_loop", None)
            broadcast = getattr(state, "_broadcast", None)
            if loop and broadcast:
                asyncio.run_coroutine_threadsafe(broadcast(), loop)

        # Live display
        bar_width = 20
        parts = []
        for i, sender in enumerate(senders):
            v = sender.cc_value
            filled = round(v / 127 * bar_width)
            bar = "█" * filled + "░" * (bar_width - filled)
            parts.append(f"{COLORS[i]}{bar} {v:>3d}{RESET}")
        line = "  |  ".join(parts)
        print(f"\r  {line}", end="", flush=True)

        # Sleep to maintain target rate
        elapsed = time.monotonic() - t_start
        sleep_time = interval - elapsed
        if sleep_time > 0:
            time.sleep(sleep_time)

    # Cleanup
    print()
    reader.close()
    midi_port.close()
    logger.info("Serial & MIDI ports closed. Bye!")


def main() -> None:
    """CLI entry point."""
    parser = argparse.ArgumentParser(
        description="Arduino → BioMusic MIDI CC Bridge — real biosensors to Logic Pro X.",
    )
    parser.add_argument(
        "--ambiance",
        choices=["ambient", "techno"],
        required=True,
        help="Which ambiance CC mapping to use.",
    )
    parser.add_argument(
        "--port",
        type=str,
        default=None,
        help="Serial port path (e.g. /dev/cu.usbmodem14101). Auto-detects if omitted.",
    )
    parser.add_argument(
        "--baudrate",
        type=int,
        default=115200,
        help="Serial baudrate. Default: 115200.",
    )
    parser.add_argument(
        "--alpha",
        type=float,
        default=0.15,
        help="EMA smoothing factor (0–1]. Lower = smoother. Default: 0.15.",
    )
    parser.add_argument(
        "--rate",
        type=float,
        default=30.0,
        help="Update rate in Hz. Default: 30.",
    )
    parser.add_argument(
        "--ui",
        action="store_true",
        help="Start the web calibration UI at http://localhost:8765.",
    )
    args = parser.parse_args()
    run_bridge(args.ambiance, args.alpha, args.rate, args.port, args.baudrate, args.ui)


if __name__ == "__main__":
    main()

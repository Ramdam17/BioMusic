#!/usr/bin/env python3
"""
BioMusic Launcher — unified bridge from sensors (real or simulated) to Logic Pro X.

Replaces both midi_cc_bridge.py (simulator) and arduino_cc_bridge.py (serial).
On startup, kills any previously running BioMusic instance via PID file.

Usage:
    # Simulated sensors (default)
    python scripts/launch.py
    python scripts/launch.py --ambiance techno --ui

    # Real Arduino sensors
    python scripts/launch.py --source serial
    python scripts/launch.py --source serial --port /dev/cu.usbmodem14101

In Logic Pro X:
    1. Go to Preferences → MIDI → Inputs
    2. Enable "BioMusic" as a MIDI input
    3. On each track, set the MIDI input to "BioMusic" and the correct channel
    4. Use Command+L (MIDI Learn) on any plugin parameter to bind it to the CC
"""

from __future__ import annotations

import argparse
import asyncio
import atexit
import logging
import os
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path

import mido
import yaml

from biomusic.calibration import load_calibration
from biomusic.cc_sender import CCSender

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s — %(name)s — %(levelname)s — %(message)s",
)
logger = logging.getLogger(__name__)

PID_FILE = Path("/tmp/biomusic.pid")
UI_PORT = 8765
CONFIG_PATH = Path(__file__).resolve().parent.parent / "config" / "cc_mapping.yaml"
CALIBRATION_PATH = Path(__file__).resolve().parent.parent / "config" / "calibration.yaml"

# ANSI colors for terminal display
COLORS = ["\033[96m", "\033[93m", "\033[95m"]  # cyan, yellow, magenta
RESET = "\033[0m"


# ── PID management ──────────────────────────────────────────────────────


def _kill_existing_instance() -> None:
    """Kill a previously running BioMusic process if its PID file exists."""
    if not PID_FILE.exists():
        return

    try:
        old_pid = int(PID_FILE.read_text().strip())
    except (ValueError, OSError):
        PID_FILE.unlink(missing_ok=True)
        return

    # Check if that process is still alive
    try:
        os.kill(old_pid, 0)  # signal 0 = existence check
    except ProcessLookupError:
        logger.info("Stale PID file (process %d not running) — removing", old_pid)
        PID_FILE.unlink(missing_ok=True)
        return
    except PermissionError:
        # Process exists but we can't signal it — leave it alone
        logger.warning("Process %d exists but permission denied — skipping", old_pid)
        return

    logger.info("Killing previous BioMusic instance (PID %d)…", old_pid)
    os.kill(old_pid, signal.SIGTERM)

    # Wait up to 3 seconds for it to exit
    for _ in range(30):
        try:
            os.kill(old_pid, 0)
        except ProcessLookupError:
            break
        time.sleep(0.1)
    else:
        logger.warning("Process %d didn't exit after SIGTERM — sending SIGKILL", old_pid)
        try:
            os.kill(old_pid, signal.SIGKILL)
        except ProcessLookupError:
            pass

    PID_FILE.unlink(missing_ok=True)
    logger.info("Previous instance terminated")


def _free_port(port: int) -> None:
    """Kill any process holding the given TCP port."""
    # Quick check: can we bind?
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        try:
            sock.bind(("0.0.0.0", port))
            return  # port is free
        except OSError:
            pass

    # Find the PID holding the port via lsof (macOS)
    try:
        result = subprocess.run(
            ["lsof", "-ti", f"tcp:{port}"],
            capture_output=True, text=True, timeout=5,
        )
    except FileNotFoundError:
        logger.warning("lsof not found — cannot free port %d", port)
        return

    pids = result.stdout.strip().split()
    my_pid = str(os.getpid())
    for pid_str in pids:
        if not pid_str or pid_str == my_pid:
            continue
        pid = int(pid_str)
        logger.info("Killing process %d holding port %d", pid, port)
        try:
            os.kill(pid, signal.SIGTERM)
        except (ProcessLookupError, PermissionError):
            continue

    # Wait for port to become available
    for _ in range(30):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            try:
                sock.bind(("0.0.0.0", port))
                logger.info("Port %d is now free", port)
                return
            except OSError:
                time.sleep(0.1)

    logger.warning("Port %d still in use after cleanup attempt", port)


def _write_pid() -> None:
    """Write current PID to file."""
    PID_FILE.write_text(str(os.getpid()))


def _remove_pid() -> None:
    """Clean up PID file on exit."""
    PID_FILE.unlink(missing_ok=True)


# ── Config loading ──────────────────────────────────────────────────────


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


# ── Sensor source factory ──────────────────────────────────────────────


def _create_source(
    source: str,
    n_sensors: int,
    port: str | None,
    baudrate: int,
):
    """
    Create a sensor data source (simulator or serial reader).

    Both return objects with a .read() -> list[int] interface.

    Parameters
    ----------
    source : str
        'sim' for simulated Perlin noise, 'serial' for real Arduino.
    n_sensors : int
        Number of sensor channels.
    port : str or None
        Serial port path (serial mode). None = auto-detect.
    baudrate : int
        Serial baudrate (serial mode).

    Returns
    -------
    SensorSimulator or SerialReader
    """
    if source == "sim":
        from biomusic.sensor_sim import SensorSimulator
        logger.info("Using simulated sensors (Perlin noise)")
        return SensorSimulator(n_sensors=n_sensors)

    from biomusic.serial_reader import SerialReader
    try:
        reader = SerialReader(port=port, baudrate=baudrate, n_sensors=n_sensors)
    except ConnectionError as exc:
        logger.error(str(exc))
        sys.exit(1)
    return reader


# ── Main bridge loop ───────────────────────────────────────────────────


def run_bridge(
    ambiance: str,
    source: str,
    alpha: float,
    rate: float,
    port: str | None,
    baudrate: int,
    bpm: float,
    ui: bool,
) -> None:
    """
    Main loop: read sensors → calibrate → smooth → send CC → display.

    Parameters
    ----------
    ambiance : str
        Which ambiance config to load.
    source : str
        'sim' or 'serial'.
    alpha : float
        EMA smoothing factor (0, 1].
    rate : float
        Update frequency in Hz.
    port : str or None
        Serial port path, or None for auto-detect (serial mode only).
    baudrate : int
        Serial baudrate (serial mode only).
    bpm : float
        Tempo in beats per minute, sent to shaders as u_bpm.
    ui : bool
        If True, start the web calibration UI server.
    """
    tracks = load_cc_config(ambiance)
    reader = _create_source(source, len(tracks), port, baudrate)
    interval = 1.0 / rate

    # Load calibration thresholds
    calibrations, max_override = load_calibration(CALIBRATION_PATH)

    # Optionally start the web UI server
    state = None
    if ui:
        from biomusic.web_server import BridgeState, start_server

        state = BridgeState(
            calibrations=calibrations,
            track_names=[t["name"] for t in tracks],
            bpm=bpm,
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

    source_label = "Arduino serial" if source == "serial" else "simulated"
    logger.info(
        "BioMusic [%s] → '%s' (%d tracks) at %d Hz, alpha=%.2f — Ctrl+C to stop",
        source_label, ambiance, len(tracks), rate, alpha,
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
            sender.send_calibrated(values[i], cals[i])

        # Stream to WebSocket if UI is active
        if state:
            raw_ints = list(values)
            state.raw_values = raw_ints
            state.cc_values = [s.cc_value for s in senders]
            loop = getattr(state, "_server_loop", None)
            broadcast = getattr(state, "_broadcast", None)
            if loop and broadcast:
                asyncio.run_coroutine_threadsafe(broadcast(), loop)

        # Live terminal display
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
    if hasattr(reader, "close"):
        reader.close()
    midi_port.close()
    logger.info("Ports closed. Bye!")


# ── CLI ─────────────────────────────────────────────────────────────────


def main() -> None:
    """CLI entry point."""
    parser = argparse.ArgumentParser(
        description="BioMusic — biosensor → MIDI CC bridge for Logic Pro X.",
    )
    parser.add_argument(
        "--source",
        choices=["sim", "serial"],
        default="sim",
        help="Data source: 'sim' for Perlin noise, 'serial' for real Arduino. Default: sim.",
    )
    parser.add_argument(
        "--ambiance",
        choices=["ambient", "techno"],
        default="ambient",
        help="Which ambiance CC mapping to use. Default: ambient (CC 20, 21, 22).",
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
        "--bpm",
        type=float,
        default=130.0,
        help="Tempo in BPM, sent to shaders as u_bpm. Default: 130.",
    )
    parser.add_argument(
        "--ui",
        action="store_true",
        help="Start the web calibration UI at http://localhost:8765.",
    )

    args = parser.parse_args()

    # Instance management
    _kill_existing_instance()
    if args.ui:
        _free_port(UI_PORT)
    _write_pid()
    atexit.register(_remove_pid)

    run_bridge(
        ambiance=args.ambiance,
        source=args.source,
        alpha=args.alpha,
        rate=args.rate,
        port=args.port,
        baudrate=args.baudrate,
        bpm=args.bpm,
        ui=args.ui,
    )


if __name__ == "__main__":
    main()

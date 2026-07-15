"""
FastAPI web server for the BioMusic calibration UI.

Serves a single-page HTML interface and communicates with  the
MIDI CC bridge loop via WebSocket.  Runs in a background thread
so it doesn't block the real-time bridge loop.

Data flow:
    Bridge loop (30 Hz)
      → BridgeState (shared object, thread-safe via GIL)
        → WebSocket /ws pushes JSON to all connected clients
        ← WebSocket /ws receives threshold updates / save / load
"""

from __future__ import annotations

import asyncio
import json
import logging
import threading
from dataclasses import dataclass, field
from pathlib import Path

import uvicorn
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import HTMLResponse

from biomusic.calibration import (
    ChannelCalibration,
    load_calibration,
    save_calibration,
)

logger = logging.getLogger(__name__)

STATIC_DIR = Path(__file__).parent / "static"
CALIBRATION_PATH = Path(__file__).resolve().parent.parent.parent / "config" / "calibration.yaml"


@dataclass
class BridgeState:
    """Shared state between the bridge loop and the web server.

    Updated by the bridge loop at ~30 Hz, read by WebSocket handlers.
    Thread-safe for simple attribute assignments under CPython's GIL.
    """

    raw_values: list[int] = field(default_factory=lambda: [0])
    cc_values: list[int] = field(default_factory=lambda: [0])
    calibrations: list[ChannelCalibration] = field(default_factory=list)
    track_names: list[str] = field(default_factory=lambda: ["bio"])
    bpm: float = 130.0
    max_override: int | None = None
    note_number: int | None = None
    note_name: str = "—"

    def to_json(self) -> str:
        """Serialize current state for WebSocket push."""
        return json.dumps({
            "type": "state",
            "raw": self.raw_values,
            "cc": self.cc_values,
            "note": {"number": self.note_number, "name": self.note_name},
            "tracks": self.track_names,
            "bpm": self.bpm,
            "max_override": self.max_override,
            "calibrations": [cal.to_dict() for cal in self.calibrations],
        })


def create_app(state: BridgeState) -> FastAPI:
    """Create the FastAPI application with WebSocket endpoint.

    Parameters
    ----------
    state : BridgeState
        Shared state object — updated by the bridge loop, read here.

    Returns
    -------
    FastAPI
        Configured application instance.
    """
    app = FastAPI(title="BioMusic Calibration UI")
    connected_clients: list[WebSocket] = []

    @app.get("/", response_class=HTMLResponse)
    async def serve_ui() -> HTMLResponse:
        index_path = STATIC_DIR / "index.html"
        return HTMLResponse(content=index_path.read_text(encoding="utf-8"))

    @app.websocket("/ws")
    async def websocket_endpoint(ws: WebSocket) -> None:
        await ws.accept()
        connected_clients.append(ws)
        logger.info("WebSocket client connected (%d total)", len(connected_clients))

        # Send initial state with calibrations
        await ws.send_text(state.to_json())

        try:
            while True:
                raw_msg = await ws.receive_text()
                msg = json.loads(raw_msg)

                if msg.get("type") == "update_threshold":
                    ch = msg["channel"]
                    if 0 <= ch < len(state.calibrations):
                        cal = state.calibrations[ch]
                        cal.a = int(msg.get("a", cal.a))
                        cal.b = int(msg.get("b", cal.b))
                        cal.c = int(msg.get("c", cal.c))
                        cal.d = int(msg.get("d", cal.d))
                        logger.info(
                            "Updated calibration ch%d: a=%d b=%d c=%d d=%d",
                            ch, cal.a, cal.b, cal.c, cal.d,
                        )

                elif msg.get("type") == "update_max_override":
                    value = msg.get("value")
                    if value is None or (isinstance(value, int) and value > 0):
                        state.max_override = value
                        logger.info("Max override set to %s", value)

                elif msg.get("type") == "save":
                    save_calibration(state.calibrations, CALIBRATION_PATH, state.max_override)
                    await ws.send_text(json.dumps({"type": "saved", "path": str(CALIBRATION_PATH)}))

                elif msg.get("type") == "load":
                    state.calibrations, state.max_override = load_calibration(CALIBRATION_PATH)
                    await ws.send_text(state.to_json())

        except WebSocketDisconnect:
            pass
        finally:
            connected_clients.remove(ws)
            logger.info("WebSocket client disconnected (%d remaining)", len(connected_clients))

    async def broadcast_state() -> None:
        """Push current state to all connected WebSocket clients."""
        if not connected_clients:
            return
        payload = state.to_json()
        disconnected = []
        for client in connected_clients:
            try:
                await client.send_text(payload)
            except Exception:
                disconnected.append(client)
        for client in disconnected:
            connected_clients.remove(client)

    # Expose broadcast function on the app for the bridge loop to call
    app.broadcast_state = broadcast_state  # type: ignore[attr-defined]
    app.connected_clients = connected_clients  # type: ignore[attr-defined]

    return app


def start_server(state: BridgeState, host: str = "0.0.0.0", port: int = 8765) -> None:
    """Start the web server in a background daemon thread.

    Parameters
    ----------
    state : BridgeState
        Shared state object.
    host : str
        Bind address.
    port : int
        Bind port.
    """
    app = create_app(state)

    # Store the event loop so the bridge loop can schedule broadcasts
    loop: asyncio.AbstractEventLoop | None = None

    def _run() -> None:
        nonlocal loop
        config = uvicorn.Config(
            app,
            host=host,
            port=port,
            log_level="warning",
            access_log=False,
        )
        server = uvicorn.Server(config)
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        state._server_loop = loop  # type: ignore[attr-defined]
        state._broadcast = app.broadcast_state  # type: ignore[attr-defined]
        loop.run_until_complete(server.serve())

    thread = threading.Thread(target=_run, daemon=True, name="biomusic-web")
    thread.start()
    logger.info("Web UI started at http://%s:%d", host, port)

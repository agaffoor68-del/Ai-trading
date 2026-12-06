"""Grok AI Radar blueprint for OpenAlgo.

Serves the latest signal JSON written by ``ai_trading_strategy.py`` so the
React dashboard card can poll it.

Install
-------
1. Copy this file to ``<openalgo>/blueprints/grok_radar.py``.
2. In ``<openalgo>/app.py`` add the import (next to the other ``from blueprints...``
   imports) and register it (next to the other ``app.register_blueprint(...)``
   calls)::

       from blueprints.grok_radar import grok_radar_bp
       ...
       app.register_blueprint(grok_radar_bp)

Endpoint
--------
GET /grok-radar/signal            -> every symbol in the store
GET /grok-radar/signal?symbol=SBIN -> one symbol

The file is read from ``AI_SIGNAL_FILE`` (default ``db/grok_signal.json``,
relative to the OpenAlgo root). Nothing is cached in memory: the strategy
owns the file and writes it atomically, so a restart loses nothing.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

from flask import Blueprint, current_app, jsonify, request

from utils.session import check_session_validity

grok_radar_bp = Blueprint("grok_radar_bp", __name__, url_prefix="/grok-radar")


def _signal_path() -> Path:
    configured = os.getenv("AI_SIGNAL_FILE", "db/grok_signal.json")
    path = Path(configured).expanduser()
    if not path.is_absolute():
        path = Path(current_app.root_path) / path
    return path


@grok_radar_bp.route("/signal", methods=["GET"])
@check_session_validity
def latest_signal():
    """Return the most recent pipeline output per symbol."""
    path = _signal_path()

    if not path.exists():
        return jsonify(
            {
                "status": "empty",
                "message": "No signal yet. Start the AI strategy to populate the radar.",
                "updated_at": None,
                "signals": [],
            }
        )

    try:
        store = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        current_app.logger.error("grok radar: unreadable signal file %s: %s", path, exc)
        return (
            jsonify(
                {
                    "status": "error",
                    "message": "Signal file is unreadable. Check the strategy log.",
                    "detail": str(exc),
                    "updated_at": None,
                    "signals": [],
                }
            ),
            500,
        )

    if not isinstance(store, dict):
        store = {}
    signals = store.get("signals") if isinstance(store.get("signals"), dict) else {}

    requested = (request.args.get("symbol") or "").strip().upper()
    if requested:
        rows = [signals[requested]] if requested in signals else []
    else:
        rows = sorted(
            signals.values(),
            key=lambda row: str(row.get("generated_at") or ""),
            reverse=True,
        )

    response = jsonify(
        {
            "status": "ok",
            "updated_at": store.get("updated_at"),
            "count": len(rows),
            "signals": rows,
        }
    )
    # The card decides staleness from generated_at; never let a proxy cache it.
    response.headers["Cache-Control"] = "no-store, max-age=0"
    return response


@grok_radar_bp.route("/health", methods=["GET"])
@check_session_validity
def radar_health():
    """Lightweight check used while wiring the card: is a signal file present?"""
    path = _signal_path()
    return jsonify(
        {
            "status": "ok" if path.exists() else "empty",
            "path": str(path),
            "exists": path.exists(),
            "size_bytes": path.stat().st_size if path.exists() else 0,
        }
    )

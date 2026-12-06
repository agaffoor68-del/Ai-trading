"""AI Radar: standalone server-rendered page + signal API.

Why a separate page instead of a dashboard card: OpenAlgo's UI is a compiled
React SPA, so adding a card requires the full Node toolchain. This blueprint
adds one Flask route and two static assets instead, and survives `git pull`.

Routes
------
GET /ai-radar/            -> templates/ai_radar.html
GET /ai-radar/signal      -> JSON written by ai_core/strategy/ai_trading_strategy.py
GET /ai-radar/health      -> diagnostics (does the signal file exist?)

The strategy owns the file and replaces it atomically; this blueprint only
reads. Nothing here imports ai_core, so OpenAlgo's SQLAlchemy models and
DATABASE_URL are never touched.

Register in app.py:

    from blueprints.ai_radar import ai_radar_bp
    ...
    app.register_blueprint(ai_radar_bp)
"""

from __future__ import annotations

import json
import os
from pathlib import Path

from flask import Blueprint, jsonify, render_template, request

from utils.session import check_session_validity

ai_radar_bp = Blueprint("ai_radar_bp", __name__, url_prefix="/ai-radar")


def _root() -> Path:
    # blueprints/ai_radar.py -> project root
    return Path(__file__).resolve().parent.parent


def _signal_path() -> Path:
    configured = os.getenv("AI_SIGNAL_FILE", "db/grok_signal.json")
    path = Path(configured).expanduser()
    return path if path.is_absolute() else _root() / path


def _load_store() -> dict:
    path = _signal_path()
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


@ai_radar_bp.route("/", strict_slashes=False)
@check_session_validity
def page():
    """Server-rendered shell; the card contents come from /signal."""
    return render_template(
        "ai_radar.html",
        signal_url="/ai-radar/signal",
        refresh_seconds=int(os.getenv("AI_UI_REFRESH_SECONDS", "900")),
        signal_file=str(_signal_path()),
    )


@ai_radar_bp.route("/signal", methods=["GET"])
@check_session_validity
def signal():
    """Latest pipeline output per symbol, newest first."""
    path = _signal_path()
    if not path.exists():
        return jsonify(
            {
                "status": "empty",
                "message": (
                    "No signal yet. Start the strategy with "
                    "`python ai_core/strategy/ai_trading_strategy.py` "
                    "(AI_DRY_RUN=true by default)."
                ),
                "updated_at": None,
                "count": 0,
                "signals": [],
            }
        )

    store = _load_store()
    if not store:
        return (
            jsonify(
                {
                    "status": "error",
                    "message": "Signal file exists but is not readable JSON.",
                    "updated_at": None,
                    "count": 0,
                    "signals": [],
                }
            ),
            500,
        )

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
    response.headers["Cache-Control"] = "no-store, max-age=0"
    return response


@ai_radar_bp.route("/health", methods=["GET"])
@check_session_validity
def health():
    """Quick wiring check: path, existence and size of the signal file."""
    path = _signal_path()
    exists = path.exists()
    return jsonify(
        {
            "status": "ok" if exists else "empty",
            "path": str(path),
            "exists": exists,
            "size_bytes": path.stat().st_size if exists else 0,
            "symbols": sorted((_load_store().get("signals") or {}).keys()),
        }
    )

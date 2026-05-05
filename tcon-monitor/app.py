"""
TCOn Monitoring Dashboard — Flask app.

Start:
    pip install -r requirements.txt
    cp .env.example .env          # fill in your credentials
    python app.py

Then open http://localhost:5000 in your browser.
"""

import os
import logging
import threading
import time
from datetime import datetime, timezone
from collections import deque

from dotenv import load_dotenv
from flask import Flask, jsonify, render_template

load_dotenv()

from tcon_client import TCOnClient

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logger = logging.getLogger(__name__)

app = Flask(__name__)

# ------------------------------------------------------------------ state

client = TCOnClient()

# In-memory alert ring buffer (last 50 alerts)
_alerts: deque[dict] = deque(maxlen=50)
_prev_device_states: dict[str, str] = {}   # device_id -> last known status
_lock = threading.Lock()

POLL_INTERVAL = int(os.getenv("POLL_INTERVAL_SECONDS", "30"))


# ------------------------------------------------------------ background poll

def _poll_loop():
    """Background thread: polls TCOn every POLL_INTERVAL seconds and generates alerts."""
    while True:
        try:
            devices = client.get_devices()
            with _lock:
                for dev in devices:
                    did   = dev["id"]
                    dname = dev["name"]
                    state = dev["status"]
                    prev  = _prev_device_states.get(did)
                    if prev is not None and prev != state:
                        alert = {
                            "timestamp":   datetime.now(timezone.utc).isoformat(),
                            "device_name": dname,
                            "device_id":   did,
                            "from_state":  prev,
                            "to_state":    state,
                            "message":     f"{dname} changed from {prev.upper()} to {state.upper()}",
                        }
                        _alerts.appendleft(alert)
                        logger.info("ALERT: %s", alert["message"])
                    _prev_device_states[did] = state
        except Exception as exc:
            logger.error("Poll loop error: %s", exc)
        time.sleep(POLL_INTERVAL)


threading.Thread(target=_poll_loop, daemon=True, name="tcon-poller").start()


# ------------------------------------------------------------------ routes

@app.get("/")
def index():
    return render_template("dashboard.html", poll_interval=POLL_INTERVAL)


@app.get("/api/status")
def api_status():
    """Returns all devices with their current status."""
    devices = client.get_devices()
    on_count  = sum(1 for d in devices if d["status"] == "on")
    off_count = sum(1 for d in devices if d["status"] == "off")
    return jsonify({
        "devices":   devices,
        "summary": {"total": len(devices), "on": on_count, "off": off_count},
        "fetched_at": datetime.now(timezone.utc).isoformat(),
    })


@app.get("/api/history")
def api_history():
    limit = min(int(_query_param("limit", 50)), 200)
    events = client.get_history(limit=limit)
    return jsonify({"events": events, "count": len(events)})


@app.get("/api/schedules")
def api_schedules():
    schedules = client.get_schedules()
    active   = [s for s in schedules if s["enabled"]]
    inactive = [s for s in schedules if not s["enabled"]]
    return jsonify({
        "schedules": schedules,
        "summary": {"total": len(schedules), "active": len(active), "inactive": len(inactive)},
    })


@app.get("/api/alerts")
def api_alerts():
    with _lock:
        alerts = list(_alerts)
    return jsonify({"alerts": alerts, "count": len(alerts)})


@app.get("/api/health")
def api_health():
    return jsonify({"status": "ok", "timestamp": datetime.now(timezone.utc).isoformat()})


# ------------------------------------------------------------------ helpers

def _query_param(name: str, default):
    from flask import request
    try:
        return type(default)(request.args.get(name, default))
    except (TypeError, ValueError):
        return default


if __name__ == "__main__":
    port = int(os.getenv("PORT", "5000"))
    debug = os.getenv("FLASK_DEBUG", "false").lower() == "true"
    logger.info("Starting TCOn Monitor on http://localhost:%d", port)
    app.run(host="0.0.0.0", port=port, debug=debug)

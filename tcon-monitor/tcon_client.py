"""
TCOn Mobitech API client.

Set credentials via environment variables:
  TCON_BASE_URL  - e.g. https://portal.mobitech.solutions
  TCON_USERNAME  - your TCOn login email
  TCON_PASSWORD  - your TCOn login password

If Mobitech changes endpoint paths, update the ENDPOINTS dict below.
"""

import os
import time
import logging
import requests

logger = logging.getLogger(__name__)

BASE_URL = os.getenv("TCON_BASE_URL", "https://portal.mobitech.solutions").rstrip("/")

ENDPOINTS = {
    "login":    "/api/auth/login",
    "devices":  "/api/devices",
    "history":  "/api/activity-log",
    "schedules":"/api/schedules",
    "status":   "/api/devices/{id}/status",
}


class TCOnClient:
    def __init__(self):
        self.session = requests.Session()
        self.session.headers.update({"Content-Type": "application/json"})
        self._token: str | None = None
        self._token_expiry: float = 0

    # ------------------------------------------------------------------ auth

    def login(self, username: str, password: str) -> bool:
        url = BASE_URL + ENDPOINTS["login"]
        try:
            resp = self.session.post(url, json={"username": username, "password": password}, timeout=10)
            resp.raise_for_status()
            data = resp.json()
            # Accept both {"token": "..."} and {"data": {"token": "..."}} shapes
            token = data.get("token") or (data.get("data") or {}).get("token")
            if not token:
                logger.error("Login response contained no token: %s", data)
                return False
            self._token = token
            # Default expiry 8 h; use server value if provided
            self._token_expiry = time.time() + data.get("expires_in", 28800)
            self.session.headers["Authorization"] = f"Bearer {token}"
            logger.info("TCOn login successful.")
            return True
        except requests.HTTPError as exc:
            logger.error("Login HTTP error: %s", exc)
        except requests.RequestException as exc:
            logger.error("Login request failed: %s", exc)
        return False

    def _ensure_auth(self) -> bool:
        if self._token and time.time() < self._token_expiry - 60:
            return True
        username = os.getenv("TCON_USERNAME", "")
        password = os.getenv("TCON_PASSWORD", "")
        if not username or not password:
            logger.error("TCON_USERNAME / TCON_PASSWORD not set in environment.")
            return False
        return self.login(username, password)

    def _get(self, path: str, **kwargs) -> dict | list | None:
        if not self._ensure_auth():
            return None
        url = BASE_URL + path
        try:
            resp = self.session.get(url, timeout=10, **kwargs)
            resp.raise_for_status()
            return resp.json()
        except requests.HTTPError as exc:
            logger.error("GET %s HTTP error: %s", path, exc)
        except requests.RequestException as exc:
            logger.error("GET %s failed: %s", path, exc)
        return None

    # --------------------------------------------------------------- devices

    def get_devices(self) -> list[dict]:
        """Return list of motors/valves with their current status."""
        data = self._get(ENDPOINTS["devices"])
        if data is None:
            return []
        # Normalise both list and {"data": [...]} shapes
        items = data if isinstance(data, list) else data.get("data", [])
        return [self._normalise_device(d) for d in items]

    def _normalise_device(self, raw: dict) -> dict:
        return {
            "id":     raw.get("id") or raw.get("device_id") or raw.get("_id", ""),
            "name":   raw.get("name") or raw.get("device_name", "Unknown"),
            "type":   raw.get("type") or raw.get("device_type", "motor"),
            "status": (raw.get("status") or raw.get("state") or "unknown").lower(),
            "online": raw.get("online", raw.get("is_online", None)),
            "raw":    raw,
        }

    def get_device_status(self, device_id: str) -> dict | None:
        path = ENDPOINTS["status"].format(id=device_id)
        data = self._get(path)
        if data is None:
            return None
        return data.get("data", data)

    # --------------------------------------------------------------- history

    def get_history(self, limit: int = 50) -> list[dict]:
        data = self._get(ENDPOINTS["history"], params={"limit": limit})
        if data is None:
            return []
        items = data if isinstance(data, list) else data.get("data", [])
        return [self._normalise_event(e) for e in items]

    def _normalise_event(self, raw: dict) -> dict:
        return {
            "timestamp":   raw.get("timestamp") or raw.get("created_at") or raw.get("time", ""),
            "device_name": raw.get("device_name") or raw.get("name", ""),
            "action":      raw.get("action") or raw.get("event") or raw.get("type", ""),
            "status":      (raw.get("status") or raw.get("state") or "").lower(),
            "triggered_by":raw.get("triggered_by") or raw.get("source", ""),
            "raw":         raw,
        }

    # ------------------------------------------------------------- schedules

    def get_schedules(self) -> list[dict]:
        data = self._get(ENDPOINTS["schedules"])
        if data is None:
            return []
        items = data if isinstance(data, list) else data.get("data", [])
        return [self._normalise_schedule(s) for s in items]

    def _normalise_schedule(self, raw: dict) -> dict:
        return {
            "id":          raw.get("id") or raw.get("schedule_id", ""),
            "name":        raw.get("name") or raw.get("schedule_name", ""),
            "device_name": raw.get("device_name") or raw.get("device", ""),
            "type":        raw.get("type") or raw.get("timer_type", ""),   # cyclic / clock
            "enabled":     raw.get("enabled", raw.get("is_active", True)),
            "next_run":    raw.get("next_run") or raw.get("next_execution", ""),
            "raw":         raw,
        }

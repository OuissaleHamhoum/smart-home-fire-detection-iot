"""
Connecteur Firebase Realtime Database pour Projet 14.
Bascule automatiquement sur un stockage JSON local si les identifiants Firebase
(serviceAccountKey.json + FIREBASE_DB_URL) ne sont pas encore configures.
"""

import json
import logging
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)


class FirebaseStore:
    def __init__(
        self,
        credentials_path: str = "",
        database_url: str = "",
        local_cache_path: Optional[Path] = None,
        max_memory_items: int = 200,
    ):
        self._lock = threading.RLock()
        self._max_items = max_memory_items
        self._local_path = local_cache_path
        self._firebase_db = None
        self.mode = "local_fallback"

        self._telemetry: List[Dict[str, Any]] = []
        self._alerts: List[Dict[str, Any]] = []
        self._system_state: Dict[str, Any] = {}

        self._init_firebase(credentials_path, database_url)
        if self.mode == "local_fallback":
            self._load_local_cache()

    def _init_firebase(self, credentials_path: str, database_url: str) -> None:
        if not credentials_path or not database_url:
            return
        cred_file = Path(credentials_path)
        if not cred_file.exists():
            logger.info("Fichier Firebase absent (%s), mode local actif.", cred_file)
            return
        try:
            import firebase_admin
            from firebase_admin import credentials, db

            if not firebase_admin._apps:
                cred = credentials.Certificate(str(cred_file))
                firebase_admin.initialize_app(cred, {"databaseURL": database_url})
            self._firebase_db = db
            self.mode = "firebase_rtdb"
            logger.info("Connecte a Firebase Realtime Database: %s", database_url)
        except Exception as exc:
            logger.warning("Initialisation Firebase impossible (%s), mode local actif.", exc)
            self._firebase_db = None
            self.mode = "local_fallback"

    def _load_local_cache(self) -> None:
        if not self._local_path or not self._local_path.exists():
            return
        try:
            data = json.loads(self._local_path.read_text(encoding="utf-8"))
            self._telemetry = data.get("telemetry", [])[-self._max_items :]
            self._alerts = data.get("alerts", [])[-self._max_items :]
            self._system_state = data.get("system_state", {})
        except Exception:
            pass

    def _persist_local_cache(self) -> None:
        if not self._local_path:
            return
        try:
            payload = {
                "telemetry": self._telemetry[-self._max_items :],
                "alerts": self._alerts[-self._max_items :],
                "system_state": self._system_state,
            }
            self._local_path.parent.mkdir(parents=True, exist_ok=True)
            self._local_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        except Exception as exc:
            logger.debug("Erreur sauvegarde cache local: %s", exc)

    def save_telemetry(self, record: Dict[str, Any]) -> Dict[str, Any]:
        entry = {
            "id": uuid.uuid4().hex[:10],
            "timestamp": record.get("timestamp") or datetime.now(timezone.utc).isoformat(),
            **record,
        }
        with self._lock:
            self._telemetry.append(entry)
            if len(self._telemetry) > self._max_items:
                self._telemetry = self._telemetry[-self._max_items :]

            if self._firebase_db is not None:
                try:
                    self._firebase_db.reference("telemetry").push(entry)
                except Exception as exc:
                    logger.warning("Echec ecriture Firebase telemetry: %s", exc)
            else:
                self._persist_local_cache()
        return entry

    def save_alert(self, alert: Dict[str, Any]) -> Dict[str, Any]:
        entry = {
            "id": uuid.uuid4().hex[:10],
            "timestamp": alert.get("timestamp") or datetime.now(timezone.utc).isoformat(),
            "acknowledged": False,
            **alert,
        }
        with self._lock:
            self._alerts.append(entry)
            if len(self._alerts) > self._max_items:
                self._alerts = self._alerts[-self._max_items :]

            if self._firebase_db is not None:
                try:
                    self._firebase_db.reference("alerts").push(entry)
                except Exception as exc:
                    logger.warning("Echec ecriture Firebase alert: %s", exc)
            else:
                self._persist_local_cache()
        return entry

    def update_system_state(self, state: Dict[str, Any]) -> None:
        with self._lock:
            self._system_state = dict(state)
            if self._firebase_db is not None:
                try:
                    self._firebase_db.reference("system_state").set(self._system_state)
                except Exception as exc:
                    logger.warning("Echec mise a jour Firebase system_state: %s", exc)
            else:
                self._persist_local_cache()

    def acknowledge_all_alerts(self) -> int:
        count = 0
        with self._lock:
            for item in self._alerts:
                if not item.get("acknowledged"):
                    item["acknowledged"] = True
                    count += 1
            if self._firebase_db is not None:
                try:
                    ref = self._firebase_db.reference("alerts")
                    snapshot = ref.get() or {}
                    for key, val in snapshot.items():
                        if isinstance(val, dict) and not val.get("acknowledged"):
                            ref.child(key).update({"acknowledged": True})
                except Exception as exc:
                    logger.warning("Echec acquittement Firebase: %s", exc)
            else:
                self._persist_local_cache()
        return count

    def get_recent_telemetry(self, limit: int = 40) -> List[Dict[str, Any]]:
        with self._lock:
            if self._firebase_db is not None and not self._telemetry:
                try:
                    snap = (
                        self._firebase_db.reference("telemetry")
                        .order_by_key()
                        .limit_to_last(limit)
                        .get()
                    )
                    if isinstance(snap, dict):
                        return list(snap.values())[-limit:]
                except Exception:
                    pass
            return list(self._telemetry[-limit:])

    def get_recent_alerts(self, limit: int = 25) -> List[Dict[str, Any]]:
        with self._lock:
            if self._firebase_db is not None and not self._alerts:
                try:
                    snap = (
                        self._firebase_db.reference("alerts")
                        .order_by_key()
                        .limit_to_last(limit)
                        .get()
                    )
                    if isinstance(snap, dict):
                        return list(reversed(list(snap.values())))[:limit]
                except Exception:
                    pass
            return list(reversed(self._alerts[-limit:]))

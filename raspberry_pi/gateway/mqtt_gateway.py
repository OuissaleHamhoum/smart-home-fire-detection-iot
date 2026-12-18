"""
Passerelle centrale Raspberry Pi :
- Client MQTT (Mosquitto) entre ESP32 Node 1 (capteurs) et ESP32 Node 2 (actionneurs)
- Execution du moteur d'alerte + IA
- Persistance Firebase / cache local
"""

import json
import logging
import threading
from datetime import datetime, timezone
from typing import Any, Dict, Optional

import paho.mqtt.client as mqtt

from ai_model.predictor import FireRiskPredictor
from raspberry_pi.gateway.alert_engine import AlertEngine
from raspberry_pi.gateway.config import Settings
from raspberry_pi.gateway.firebase_client import FirebaseStore

logger = logging.getLogger(__name__)

DEFAULT_ZONES = ["cuisine", "salon", "chambre", "garage"]


class FireGateway:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.predictor = FireRiskPredictor()
        self.engine = AlertEngine(settings, self.predictor)
        self.store = FirebaseStore(
            credentials_path=settings.firebase_credentials_path,
            database_url=settings.firebase_db_url,
            local_cache_path=settings.local_cache_path,
        )
        self._lock = threading.RLock()
        self._mqtt_connected = False
        self._client: Optional[mqtt.Client] = None

        self.zones: Dict[str, Dict[str, Any]] = {
            z: {
                "zone": z,
                "temperature": 23.0,
                "humidity": 48.0,
                "smoke_ppm": 45.0,
                "alert_level": "NORMAL",
                "ai_confidence": 0.95,
                "is_anomaly": False,
                "updated_at": None,
            }
            for z in DEFAULT_ZONES
        }
        self.actuators: Dict[str, Any] = {
            "alert_level": "NORMAL",
            "buzzer": False,
            "extinguisher": False,
            "control_mode": self.engine.control_mode,
            "reason": "Systeme pret",
            "node1_online": False,
            "node2_online": False,
            "mqtt_connected": False,
            "db_mode": self.store.mode,
        }
        self._last_alert_level_by_zone: Dict[str, str] = {}

    def start_mqtt(self) -> None:
        client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="rpi-fire-gateway")
        client.on_connect = self._on_connect
        client.on_disconnect = self._on_disconnect
        client.on_message = self._on_message
        self._client = client
        try:
            client.connect_async(self.settings.mqtt_host, self.settings.mqtt_port, keepalive=30)
            client.loop_start()
        except Exception as exc:
            logger.warning("Broker MQTT non joignable (%s). Mode API/simulation actif.", exc)

    def stop_mqtt(self) -> None:
        if self._client is not None:
            try:
                self._client.loop_stop()
                self._client.disconnect()
            except Exception:
                pass

    def _on_connect(self, client, userdata, flags, reason_code, properties=None) -> None:
        self._mqtt_connected = True
        with self._lock:
            self.actuators["mqtt_connected"] = True
        client.subscribe(self.settings.topic_sensors)
        client.subscribe(self.settings.topic_ack)
        client.subscribe(self.settings.topic_actuators_status)
        client.subscribe("home/fire/+/status")
        logger.info("Passerelle connectee au broker MQTT %s:%s", self.settings.mqtt_host, self.settings.mqtt_port)

    def _on_disconnect(self, client, userdata, flags, reason_code, properties=None) -> None:
        self._mqtt_connected = False
        with self._lock:
            self.actuators["mqtt_connected"] = False

    def _on_message(self, client, userdata, msg) -> None:
        topic = msg.topic
        raw = msg.payload.decode("utf-8", errors="ignore")
        if topic == "home/fire/node1/status":
            with self._lock:
                self.actuators["node1_online"] = raw.strip().lower() == "online"
            return
        if topic == "home/fire/node2/status":
            with self._lock:
                self.actuators["node2_online"] = raw.strip().lower() == "online"
            return

        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            logger.warning("Message MQTT JSON invalide sur %s: %s", topic, raw)
            return

        if topic == self.settings.topic_sensors:
            self.process_sensor_reading(data)
        elif topic == self.settings.topic_ack:
            self.acknowledge_alert(data.get("zone", "cuisine"), source="esp32_button")
        elif topic == self.settings.topic_actuators_status:
            with self._lock:
                self.actuators["node2_online"] = True

    def process_sensor_reading(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        zone = str(payload.get("zone", "cuisine")).strip().lower() or "cuisine"
        temperature = float(payload.get("temperature", 24.0))
        humidity = float(payload.get("humidity", 50.0))
        smoke_ppm = float(payload.get("smoke_ppm", 40.0))
        now_iso = datetime.now(timezone.utc).isoformat()

        decision = self.engine.evaluate(zone, temperature, humidity, smoke_ppm)

        record = {
            "zone": zone,
            "node_id": payload.get("node_id", "esp32_node1"),
            "temperature": round(temperature, 1),
            "humidity": round(humidity, 1),
            "smoke_ppm": round(smoke_ppm, 1),
            "alert_level": decision.alert_level,
            "buzzer": decision.buzzer,
            "extinguisher": decision.extinguisher,
            "control_mode": self.engine.control_mode,
            "reason": decision.reason,
            "ai_prediction": decision.ai_result.predicted_level,
            "ai_confidence": decision.ai_result.confidence,
            "is_anomaly": decision.ai_result.is_anomaly,
            "anomaly_score": decision.ai_result.anomaly_score,
            "ai_backend": decision.ai_result.backend,
            "buffered": bool(payload.get("buffered", False)),
            "timestamp": now_iso,
        }

        with self._lock:
            self.zones[zone] = {
                "zone": zone,
                "temperature": record["temperature"],
                "humidity": record["humidity"],
                "smoke_ppm": record["smoke_ppm"],
                "alert_level": decision.alert_level,
                "ai_confidence": decision.ai_result.confidence,
                "is_anomaly": decision.ai_result.is_anomaly,
                "updated_at": now_iso,
            }
            self.actuators.update(
                {
                    "alert_level": decision.alert_level,
                    "buzzer": decision.buzzer,
                    "extinguisher": decision.extinguisher,
                    "control_mode": self.engine.control_mode,
                    "reason": decision.reason,
                    "db_mode": self.store.mode,
                }
            )
            prev_level = self._last_alert_level_by_zone.get(zone, "NORMAL")
            self._last_alert_level_by_zone[zone] = decision.alert_level

        self.store.save_telemetry(record)
        if decision.alert_level != "NORMAL" and decision.alert_level != prev_level:
            self.store.save_alert(
                {
                    "zone": zone,
                    "alert_level": decision.alert_level,
                    "temperature": record["temperature"],
                    "smoke_ppm": record["smoke_ppm"],
                    "reason": decision.reason,
                    "extinguisher_triggered": decision.extinguisher,
                }
            )

        self.store.update_system_state(self.get_status_snapshot())
        self._publish_actuator_command(
            zone=zone,
            alert_level=decision.alert_level,
            buzzer=decision.buzzer,
            extinguisher=decision.extinguisher,
            temperature=record["temperature"],
            smoke_ppm=record["smoke_ppm"],
        )
        return record

    def _publish_actuator_command(
        self,
        zone: str,
        alert_level: str,
        buzzer: bool,
        extinguisher: bool,
        temperature: float,
        smoke_ppm: float,
    ) -> None:
        if self._client is None or not self._mqtt_connected:
            return
        cmd = {
            "zone": zone,
            "alert_level": alert_level,
            "buzzer": buzzer,
            "extinguisher": extinguisher,
            "temperature": temperature,
            "smoke_ppm": smoke_ppm,
            "control_mode": self.engine.control_mode,
        }
        self._client.publish(self.settings.topic_commands, json.dumps(cmd), qos=1)

    def set_control_mode(self, mode: str) -> Dict[str, Any]:
        new_mode = self.engine.set_mode(mode)
        return self._recompute_active_zone_command(f"Mode change -> {new_mode}")

    def set_manual_pump(self, active: bool) -> Dict[str, Any]:
        self.engine.set_manual_pump(active)
        return self._recompute_active_zone_command(
            f"Pompe d'extinction -> {'ON' if active else 'OFF'}"
        )

    def acknowledge_alert(self, zone: str = "cuisine", source: str = "dashboard") -> Dict[str, Any]:
        self.engine.acknowledge()
        acked = self.store.acknowledge_all_alerts()
        snapshot = self._recompute_active_zone_command(f"Alerte acquittee ({source})")
        snapshot["acknowledged_count"] = acked
        return snapshot

    def _recompute_active_zone_command(self, reason_note: str) -> Dict[str, Any]:
        with self._lock:
            # Zone la plus critique ou cuisine par defaut
            target = max(
                self.zones.values(),
                key=lambda z: (z["smoke_ppm"], z["temperature"]),
            )
            zone = target["zone"]
            temp = target["temperature"]
            hum = target["humidity"]
            smoke = target["smoke_ppm"]

        self.process_sensor_reading(
            {
                "zone": zone,
                "node_id": "gateway_control",
                "temperature": temp,
                "humidity": hum,
                "smoke_ppm": smoke,
            }
        )
        with self._lock:
            self.actuators["reason"] = reason_note
        return self.get_status_snapshot()

    def get_status_snapshot(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "actuators": dict(self.actuators),
                "zones": list(self.zones.values()),
            }

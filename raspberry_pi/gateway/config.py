import os
from dataclasses import dataclass
from pathlib import Path
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parents[2]
load_dotenv(BASE_DIR / "raspberry_pi" / ".env")


@dataclass(frozen=True)
class Settings:
    mqtt_host: str = os.getenv("MQTT_BROKER_HOST", "127.0.0.1")
    mqtt_port: int = int(os.getenv("MQTT_BROKER_PORT", "1883"))
    api_host: str = os.getenv("API_HOST", "0.0.0.0")
    api_port: int = int(os.getenv("API_PORT", "8000"))

    topic_sensors: str = "home/fire/sensors"
    topic_commands: str = "home/fire/commands"
    topic_ack: str = "home/fire/ack"
    topic_actuators_status: str = "home/fire/actuators/status"

    firebase_credentials_path: str = os.getenv(
        "FIREBASE_CREDENTIALS_PATH",
        str(BASE_DIR / "raspberry_pi" / "serviceAccountKey.json"),
    )
    firebase_db_url: str = os.getenv("FIREBASE_DB_URL", "")
    local_cache_path: Path = BASE_DIR / "raspberry_pi" / "local_firebase_cache.json"

    temp_critical_c: float = float(os.getenv("TEMP_CRITICAL_C", "45.0"))
    temp_high_c: float = float(os.getenv("TEMP_HIGH_C", "38.0"))
    smoke_pre_alert_ppm: float = float(os.getenv("SMOKE_PRE_ALERT_PPM", "220.0"))
    smoke_critical_ppm: float = float(os.getenv("SMOKE_CRITICAL_PPM", "350.0"))


settings = Settings()

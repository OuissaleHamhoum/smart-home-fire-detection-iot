from pathlib import Path
from fastapi.testclient import TestClient

from ai_model.predictor import FireRiskPredictor
from raspberry_pi.gateway.alert_engine import AlertEngine
from raspberry_pi.gateway.api_server import create_app
from raspberry_pi.gateway.config import Settings
from raspberry_pi.gateway.firebase_client import FirebaseStore
from raspberry_pi.gateway.mqtt_gateway import FireGateway


def make_test_gateway(tmp_path: Path) -> FireGateway:
    test_settings = Settings(
        local_cache_path=tmp_path / "cache.json",
        firebase_credentials_path="",
        firebase_db_url="",
    )
    gw = FireGateway(test_settings)
    gw.store = FirebaseStore(local_cache_path=tmp_path / "cache.json")
    return gw


def test_ai_predictor_scenarios():
    predictor = FireRiskPredictor()

    normal = predictor.predict(temperature=24.0, humidity=50.0, smoke_ppm=60.0)
    assert normal.predicted_level == "NORMAL"

    smoke_only = predictor.predict(temperature=30.0, humidity=42.0, smoke_ppm=300.0)
    assert smoke_only.predicted_level == "PRE_ALERT"

    fire = predictor.predict(temperature=58.0, humidity=18.0, smoke_ppm=550.0, temp_delta=1.5)
    assert fire.predicted_level == "CRITICAL"


def test_alert_engine_three_scenarios_and_control_modes():
    engine = AlertEngine(Settings(), FireRiskPredictor())

    # Scenario 1: Normal
    d1 = engine.evaluate("cuisine", temperature=23.5, humidity=52.0, smoke_ppm=55.0)
    assert d1.alert_level == "NORMAL"
    assert d1.buzzer is False
    assert d1.extinguisher is False

    # Scenario 2: Fumee seule -> PRE_ALERT sans extinction
    d2 = engine.evaluate("cuisine", temperature=29.0, humidity=45.0, smoke_ppm=280.0)
    assert d2.alert_level == "PRE_ALERT"
    assert d2.buzzer is True
    assert d2.extinguisher is False

    # Scenario 3: Fumee + temperature elevee -> CRITICAL + extinction auto
    d3 = engine.evaluate("cuisine", temperature=52.0, humidity=22.0, smoke_ppm=480.0)
    assert d3.alert_level == "CRITICAL"
    assert d3.buzzer is True
    assert d3.extinguisher is True

    # Mode manuel : commande pompe forcee OFF meme si condition chaude
    engine.set_mode("MANUAL")
    engine.set_manual_pump(False)
    d_manual = engine.evaluate("cuisine", temperature=52.0, humidity=22.0, smoke_ppm=480.0)
    assert d_manual.extinguisher is False

    # Mode urgence : pompe forcee ON
    engine.set_mode("EMERGENCY")
    engine.set_manual_pump(True)
    d_emerg = engine.evaluate("cuisine", temperature=24.0, humidity=50.0, smoke_ppm=40.0)
    assert d_emerg.extinguisher is True


def test_rest_api_end_to_end(tmp_path: Path):
    gw = make_test_gateway(tmp_path)
    app = create_app(gw)
    client = TestClient(app)

    res = client.get("/api/health")
    assert res.status_code == 200
    assert res.json()["db_mode"] == "local_fallback"

    # Injecte un incendie critique via API
    sim_res = client.post(
        "/api/simulate/reading",
        json={"zone": "cuisine", "temperature": 55.0, "humidity": 20.0, "smoke_ppm": 520.0},
    )
    assert sim_res.status_code == 200
    body = sim_res.json()
    assert body["record"]["alert_level"] == "CRITICAL"
    assert body["status"]["actuators"]["extinguisher"] is True

    # Verifie historique + alertes enregistres
    hist = client.get("/api/history").json()["items"]
    alerts = client.get("/api/alerts").json()["items"]
    assert len(hist) >= 1
    assert len(alerts) >= 1
    assert alerts[0]["alert_level"] == "CRITICAL"

    # Acquittement alerte
    ack_res = client.post("/api/control/ack", json={"zone": "cuisine"})
    assert ack_res.status_code == 200
    assert ack_res.json()["actuators"]["extinguisher"] is False

    # Commande manuelle pompe ON
    pump_res = client.post("/api/control/pump", json={"extinguisher": True})
    assert pump_res.status_code == 200
    assert pump_res.json()["actuators"]["control_mode"] == "MANUAL"
    assert pump_res.json()["actuators"]["extinguisher"] is True

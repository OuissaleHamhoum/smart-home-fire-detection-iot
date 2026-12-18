"""
API REST FastAPI pour le tableau de bord HTML et la supervision distante.
"""

from pathlib import Path
from typing import Optional

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from raspberry_pi.gateway.mqtt_gateway import FireGateway

DASHBOARD_DIR = Path(__file__).resolve().parents[2] / "dashboard"


class ModeRequest(BaseModel):
    mode: str = Field(..., description="AUTO | MANUAL | EMERGENCY")


class PumpRequest(BaseModel):
    extinguisher: bool


class AckRequest(BaseModel):
    zone: str = "cuisine"


class SimulatedReadingRequest(BaseModel):
    zone: str = "cuisine"
    temperature: float = 25.0
    humidity: float = 48.0
    smoke_ppm: float = 50.0


def create_app(gateway: FireGateway) -> FastAPI:
    app = FastAPI(
        title="Projet 14 - Systeme IoT Prevention Incendie",
        version="1.0.0",
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.get("/api/health")
    def health():
        return {
            "status": "ok",
            "db_mode": gateway.store.mode,
            "mqtt_connected": gateway.actuators.get("mqtt_connected", False),
        }

    @app.get("/api/status")
    def get_status():
        return gateway.get_status_snapshot()

    @app.get("/api/history")
    def get_history(limit: int = Query(default=40, ge=1, le=200)):
        return {"items": gateway.store.get_recent_telemetry(limit=limit)}

    @app.get("/api/alerts")
    def get_alerts(limit: int = Query(default=25, ge=1, le=200)):
        return {"items": gateway.store.get_recent_alerts(limit=limit)}

    @app.post("/api/control/mode")
    def set_mode(body: ModeRequest):
        try:
            return gateway.set_control_mode(body.mode)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))

    @app.post("/api/control/pump")
    def control_pump(body: PumpRequest):
        return gateway.set_manual_pump(body.extinguisher)

    @app.post("/api/control/ack")
    def acknowledge(body: Optional[AckRequest] = None):
        zone = body.zone if body else "cuisine"
        return gateway.acknowledge_alert(zone=zone, source="dashboard")

    @app.post("/api/simulate/reading")
    def simulate_reading(body: SimulatedReadingRequest):
        record = gateway.process_sensor_reading(body.model_dump())
        return {"record": record, "status": gateway.get_status_snapshot()}

    if DASHBOARD_DIR.exists():
        app.mount("/", StaticFiles(directory=str(DASHBOARD_DIR), html=True), name="dashboard")

    return app

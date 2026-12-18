"""
Point d'entree principal de la Raspberry Pi (Passerelle MQTT + IA + Firebase + Serveur Web/API).
Lancement normal :
    python -m raspberry_pi.main
Lancement avec simulateur de capteurs (sans materiel ESP32 branche) :
    python -m raspberry_pi.main --simulate
"""

import argparse
import logging
import random
import threading
import time
from contextlib import asynccontextmanager

import uvicorn

from raspberry_pi.gateway.api_server import create_app
from raspberry_pi.gateway.config import settings
from raspberry_pi.gateway.mqtt_gateway import DEFAULT_ZONES, FireGateway

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)


def _simulation_loop(gateway: FireGateway, stop_event: threading.Event) -> None:
    tick = 0
    while not stop_event.is_set():
        zone = DEFAULT_ZONES[tick % len(DEFAULT_ZONES)]
        # Simulation réaliste : normal la plupart du temps, pic ponctuel sur cuisine
        if zone == "cuisine" and tick % 12 == 8:
            temp, hum, smoke = 31.0, 40.0, 275.0  # Pre-alerte fumee
        elif zone == "cuisine" and tick % 12 == 11:
            temp, hum, smoke = 54.0, 22.0, 520.0  # Incendie critique
        else:
            temp = round(random.uniform(21.5, 26.5), 1)
            hum = round(random.uniform(42.0, 58.0), 1)
            smoke = round(random.uniform(35.0, 110.0), 1)

        gateway.process_sensor_reading(
            {
                "zone": zone,
                "node_id": "sim_esp32_node1",
                "temperature": temp,
                "humidity": hum,
                "smoke_ppm": smoke,
            }
        )
        tick += 1
        stop_event.wait(2.5)


def build_runtime(simulate: bool = False):
    gateway = FireGateway(settings)
    stop_event = threading.Event()

    app = create_app(gateway)

    @app.on_event("startup")
    def _on_startup():
        gateway.start_mqtt()
        if simulate:
            t = threading.Thread(
                target=_simulation_loop, args=(gateway, stop_event), daemon=True
            )
            t.start()

    @app.on_event("shutdown")
    def _on_shutdown():
        stop_event.set()
        gateway.stop_mqtt()

    return app, gateway


def main():
    parser = argparse.ArgumentParser(description="Raspberry Pi Fire Prevention Gateway")
    parser.add_argument("--simulate", action="store_true", help="Genere des mesures simulees")
    parser.add_argument("--host", default=settings.api_host)
    parser.add_argument("--port", type=int, default=settings.api_port)
    args = parser.parse_args()

    app, _ = build_runtime(simulate=args.simulate)
    uvicorn.run(app, host=args.host, port=args.port)


if __name__ == "__main__":
    main()

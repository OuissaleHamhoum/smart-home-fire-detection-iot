"""
Module d'inference IA (Classification + Detection d'anomalie).
Utilise scikit-learn si disponible et le modele entraine, sinon bascule sur un
modele heuristique deterministe afin de garantir la continuite de service.
"""

from dataclasses import dataclass
from pathlib import Path
from typing import Optional

MODEL_PATH = Path(__file__).resolve().parent / "fire_ai_bundle.joblib"


@dataclass
class PredictionResult:
    predicted_level: str
    confidence: float
    is_anomaly: bool
    anomaly_score: float
    backend: str


class FireRiskPredictor:
    def __init__(self, model_path: Optional[Path] = None):
        self.model_path = Path(model_path) if model_path else MODEL_PATH
        self._bundle = None
        self._load_model()

    def _load_model(self) -> None:
        if not self.model_path.exists():
            return
        try:
            import joblib

            self._bundle = joblib.load(self.model_path)
        except Exception:
            self._bundle = None

    def predict(
        self,
        temperature: float,
        humidity: float,
        smoke_ppm: float,
        temp_delta: float = 0.0,
    ) -> PredictionResult:
        if self._bundle is not None:
            try:
                import numpy as np

                features = np.array([[temperature, humidity, smoke_ppm, temp_delta]], dtype=float)
                clf = self._bundle["classifier"]
                iso = self._bundle["anomaly_detector"]
                labels = self._bundle["labels"]

                probs = clf.predict_proba(features)[0]
                cls_idx = int(np.argmax(probs))
                confidence = float(probs[cls_idx])

                iso_pred = int(iso.predict(features)[0])  # -1 = anomalie, 1 = normal
                iso_score = float(iso.decision_function(features)[0])

                return PredictionResult(
                    predicted_level=labels[cls_idx],
                    confidence=round(confidence, 3),
                    is_anomaly=(iso_pred == -1),
                    anomaly_score=round(iso_score, 4),
                    backend="sklearn_rf_iforest",
                )
            except Exception:
                pass

        return self._heuristic_predict(temperature, humidity, smoke_ppm, temp_delta)

    @staticmethod
    def _heuristic_predict(
        temperature: float,
        humidity: float,
        smoke_ppm: float,
        temp_delta: float,
    ) -> PredictionResult:
        if (smoke_ppm >= 350.0 and temperature >= 45.0) or temperature >= 60.0:
            level = "CRITICAL"
            conf = 0.94
        elif smoke_ppm >= 220.0 or temp_delta >= 1.2:
            level = "PRE_ALERT"
            conf = 0.85
        else:
            level = "NORMAL"
            conf = 0.92

        is_anomaly = level != "NORMAL" or temperature > 38.0 or humidity < 20.0
        anomaly_score = -0.25 if is_anomaly else 0.15
        return PredictionResult(
            predicted_level=level,
            confidence=conf,
            is_anomaly=is_anomaly,
            anomaly_score=anomaly_score,
            backend="heuristic_fallback",
        )

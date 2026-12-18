"""
Entrainement du modele IA (Classification + Isolement d'anomalie) pour Projet 14.
Classes :
  0 -> NORMAL
  1 -> PRE_ALERT (fumee/gaz detecte)
  2 -> CRITICAL  (incendie confirme : fumee + temperature elevee / hausse rapide)
"""

from pathlib import Path
import numpy as np
import joblib
from sklearn.ensemble import IsolationForest, RandomForestClassifier
from sklearn.metrics import classification_report
from sklearn.model_selection import train_test_split

MODEL_PATH = Path(__file__).resolve().parent / "fire_ai_bundle.joblib"
LABELS = {0: "NORMAL", 1: "PRE_ALERT", 2: "CRITICAL"}


def generate_synthetic_dataset(samples_per_class: int = 500, seed: int = 42):
    rng = np.random.default_rng(seed)

    # 0: NORMAL (T: 18-32 C, H: 35-70 %, Smoke: 20-160 ppm, dT: -0.2..0.3 C/s)
    n_temp = rng.uniform(18.0, 32.0, samples_per_class)
    n_hum = rng.uniform(35.0, 70.0, samples_per_class)
    n_smoke = rng.uniform(20.0, 160.0, samples_per_class)
    n_dt = rng.normal(0.0, 0.15, samples_per_class)
    x_normal = np.column_stack([n_temp, n_hum, n_smoke, n_dt])
    y_normal = np.zeros(samples_per_class, dtype=int)

    # 1: PRE_ALERT (fumee seule ou debut de chaleur : Smoke 220-520 ppm, T: 22-42 C)
    p_temp = rng.uniform(22.0, 42.0, samples_per_class)
    p_hum = rng.uniform(25.0, 60.0, samples_per_class)
    p_smoke = rng.uniform(220.0, 520.0, samples_per_class)
    p_dt = rng.uniform(0.05, 0.6, samples_per_class)
    x_pre = np.column_stack([p_temp, p_hum, p_smoke, p_dt])
    y_pre = np.ones(samples_per_class, dtype=int)

    # 2: CRITICAL (incendie : T >= 45 C et fumee >= 350 ppm, ou T >= 60 C)
    c_temp = rng.uniform(45.0, 95.0, samples_per_class)
    c_hum = rng.uniform(10.0, 40.0, samples_per_class)
    c_smoke = rng.uniform(350.0, 980.0, samples_per_class)
    c_dt = rng.uniform(0.5, 3.0, samples_per_class)
    x_crit = np.column_stack([c_temp, c_hum, c_smoke, c_dt])
    y_crit = np.full(samples_per_class, 2, dtype=int)

    X = np.vstack([x_normal, x_pre, x_crit])
    y = np.concatenate([y_normal, y_pre, y_crit])
    return X, y, x_normal


def train_and_save(output_path: Path = MODEL_PATH) -> dict:
    X, y, x_normal = generate_synthetic_dataset()
    X_train, X_test, y_train, y_test = train_test_split(
        X, y, test_size=0.2, random_state=42, stratify=y
    )

    classifier = RandomForestClassifier(
        n_estimators=120,
        max_depth=8,
        random_state=42,
    )
    classifier.fit(X_train, y_train)

    anomaly_detector = IsolationForest(
        n_estimators=100,
        contamination=0.03,
        random_state=42,
    )
    anomaly_detector.fit(x_normal)

    preds = classifier.predict(X_test)
    accuracy = float(np.mean(preds == y_test))
    report = classification_report(
        y_test,
        preds,
        target_names=[LABELS[0], LABELS[1], LABELS[2]],
        digits=3,
    )

    bundle = {
        "classifier": classifier,
        "anomaly_detector": anomaly_detector,
        "labels": LABELS,
        "features": ["temperature", "humidity", "smoke_ppm", "temp_delta"],
    }
    joblib.dump(bundle, output_path)
    return {"model_path": str(output_path), "accuracy": accuracy, "report": report}


if __name__ == "__main__":
    metrics = train_and_save()
    print(f"Modele sauvegarde: {metrics['model_path']}")
    print(f"Accuracy test: {metrics['accuracy']:.4f}")
    print(metrics["report"])

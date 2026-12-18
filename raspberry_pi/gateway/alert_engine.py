"""
Moteur d'analyse et de decision (Seuils Projet 14 + IA + 3 methodes de controle).
Methodes de controle :
  - AUTO      : declenchement automatique selon seuils + classification IA
  - MANUAL    : commande ON/OFF manuelle de la pompe d'extinction depuis le dashboard
  - EMERGENCY : mode d'urgence (extinction forcee ON ou arret/acquittement prioritaire)
"""

from dataclasses import dataclass
from typing import Dict

from ai_model.predictor import FireRiskPredictor, PredictionResult
from raspberry_pi.gateway.config import Settings

LEVEL_RANK = {"NORMAL": 0, "PRE_ALERT": 1, "CRITICAL": 2}
VALID_MODES = {"AUTO", "MANUAL", "EMERGENCY"}


@dataclass
class Decision:
    alert_level: str
    buzzer: bool
    extinguisher: bool
    reason: str
    ai_result: PredictionResult


class AlertEngine:
    def __init__(self, settings: Settings, predictor: FireRiskPredictor):
        self.settings = settings
        self.predictor = predictor
        self.control_mode: str = "AUTO"
        self.manual_extinguisher: bool = False
        self.emergency_extinguisher: bool = False
        self.latched_ack: bool = False
        self._last_temp_by_zone: Dict[str, float] = {}

    def set_mode(self, mode: str) -> str:
        normalized = mode.strip().upper()
        if normalized not in VALID_MODES:
            raise ValueError(f"Mode invalide: {mode}. Attendu: {sorted(VALID_MODES)}")
        self.control_mode = normalized
        if normalized == "AUTO":
            self.latched_ack = False
        return self.control_mode

    def set_manual_pump(self, active: bool) -> bool:
        self.manual_extinguisher = bool(active)
        if self.control_mode == "EMERGENCY":
            self.emergency_extinguisher = bool(active)
        elif self.control_mode != "MANUAL":
            self.control_mode = "MANUAL"
        return self.manual_extinguisher

    def acknowledge(self) -> None:
        self.latched_ack = True
        self.manual_extinguisher = False
        self.emergency_extinguisher = False

    def evaluate(
        self,
        zone: str,
        temperature: float,
        humidity: float,
        smoke_ppm: float,
    ) -> Decision:
        prev_temp = self._last_temp_by_zone.get(zone, temperature)
        temp_delta = round(temperature - prev_temp, 2)
        self._last_temp_by_zone[zone] = temperature

        ai_res = self.predictor.predict(temperature, humidity, smoke_ppm, temp_delta)

        # Regles deterministes Projet 14
        smoke_pre = smoke_ppm >= self.settings.smoke_pre_alert_ppm
        smoke_crit = smoke_ppm >= self.settings.smoke_critical_ppm
        temp_crit = temperature >= self.settings.temp_critical_c
        temp_high = temperature >= self.settings.temp_high_c

        if (smoke_pre and temp_crit) or (smoke_crit and temp_high) or temperature >= 60.0:
            rule_level = "CRITICAL"
            reason = "Fumee + temperature elevee (incendie confirme)"
        elif smoke_pre:
            rule_level = "PRE_ALERT"
            reason = "Fumee/gaz detecte (pre-alerte)"
        else:
            rule_level = "NORMAL"
            reason = "Conditions normales"

        # Fusion prudente : on retient le niveau le plus eleve entre regles et IA fiable
        if LEVEL_RANK[ai_res.predicted_level] > LEVEL_RANK[rule_level] and ai_res.confidence >= 0.70:
            final_level = ai_res.predicted_level
            reason = f"IA ({ai_res.predicted_level}, conf={ai_res.confidence:.0%})"
        else:
            final_level = rule_level

        # Si l'alerte a ete acquittee manuellement, on coupe le buzzer/extinction auto
        # tant qu'il n'y a pas de retour a la normale puis nouvelle hausse, ou nouveau CRITICAL.
        if final_level == "NORMAL":
            self.latched_ack = False

        if self.control_mode == "MANUAL":
            extinguisher = self.manual_extinguisher
            buzzer = (final_level != "NORMAL") and not self.latched_ack
            reason = f"{reason} [Mode MANUEL: pompe={'ON' if extinguisher else 'OFF'}]"
        elif self.control_mode == "EMERGENCY":
            extinguisher = self.emergency_extinguisher or (final_level == "CRITICAL" and not self.latched_ack)
            buzzer = extinguisher or (final_level != "NORMAL" and not self.latched_ack)
            reason = f"{reason} [Mode URGENCE]"
        else:  # AUTO
            if self.latched_ack:
                buzzer = False
                extinguisher = False
                reason = f"{reason} [Acquitte]"
            else:
                buzzer = final_level in ("PRE_ALERT", "CRITICAL")
                extinguisher = final_level == "CRITICAL"

        return Decision(
            alert_level=final_level,
            buzzer=buzzer,
            extinguisher=extinguisher,
            reason=reason,
            ai_result=ai_res,
        )

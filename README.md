# Projet 14 : Système IoT de Prévention d'Incendie Domestique

Architecture IoT complète avec **2 cartes ESP32 séparées**, une passerelle centrale **Raspberry Pi** (Mosquitto MQTT + API FastAPI), un module **IA (Classification + Détection d'anomalie)**, une base de données **Firebase Realtime Database**, et un **Dashboard HTML** temps réel.

## Structure du Projet

```text
smart-home-fire-detection-iot/
├── esp32_node1_sensors/          # Code séparé ESP32 #1 (MQ2, DHT22, Bouton Reset, WiFiManager, Buffer hors-ligne)
│   ├── esp32_node1_sensors.ino
│   └── platformio.ini
├── esp32_node2_actuators/        # Code séparé ESP32 #2 (Buzzer, LED RGB, Servomoteur, OLED SSD1306, WiFiManager)
│   ├── esp32_node2_actuators.ino
│   └── platformio.ini
├── raspberry_pi/                 # Nœud central Raspberry Pi (MQTT Gateway + Alert Engine + Firebase + API REST)
│   ├── gateway/
│   │   ├── alert_engine.py       # 3 scénarios + 3 méthodes de contrôle (AUTO, MANUAL, EMERGENCY)
│   │   ├── api_server.py         # API REST FastAPI + serveur du dashboard HTML
│   │   ├── config.py
│   │   ├── firebase_client.py    # Connecteur Firebase Realtime DB (+ repli JSON local)
│   │   └── mqtt_gateway.py
│   ├── mosquitto/mosquitto.conf
│   ├── main.py
│   ├── requirements.txt
│   └── .env.example
├── ai_model/                     # Module IA (RandomForest + IsolationForest)
│   ├── train_model.py
│   ├── predictor.py
│   └── fire_ai_bundle.joblib
├── dashboard/                    # Interface HTML (Graphiques temps réel, Carte thermique, Contrôle Pompe)
│   ├── index.html
│   ├── styles.css
│   └── app.js
└── tests/
    └── test_system.py
```

## Câblage Matériel (GPIO)

### ESP32 Node 1 — Capteurs
| Composant | Broche ESP32 | Note |
|---|---|---|
| MQ2 (AOUT) | GPIO 34 | ADC1 |
| DHT22 (DATA) | GPIO 4 | Pull-up 10kΩ recommandé |
| Bouton Reset | GPIO 14 | `INPUT_PULLUP` vers GND |

### ESP32 Node 2 — Actionneurs
| Composant | Broche ESP32 | Note |
|---|---|---|
| Buzzer | GPIO 25 | Signal PWM / `tone()` |
| LED RGB (R / G / B) | GPIO 26 / 27 / 14 | Rouge=Incendie, Jaune=Fumée, Vert=Normal |
| Servomoteur | GPIO 13 | 0° = OFF, 90° = Micro-extinction ON |
| OLED SSD1306 (SDA / SCL) | GPIO 21 / 22 | I2C (`0x3C`) |

## Démarrage Rapide

### 1. Entraîner le modèle IA (déjà généré dans `ai_model/fire_ai_bundle.joblib`)
```bash
python ai_model/train_model.py
```

### 2. Configurer Firebase
1. Créez une base **Firebase Realtime Database** dans la console Firebase.
2. Téléchargez la clé de compte de service (`serviceAccountKey.json`) et placez-la dans `raspberry_pi/serviceAccountKey.json`.
3. Copiez `raspberry_pi/.env.example` vers `raspberry_pi/.env` et renseignez `FIREBASE_DB_URL`.
*(Sans clé Firebase, le système fonctionne automatiquement avec un cache JSON local pour le développement.)*

### 3. Lancer la Raspberry Pi (ou tester en simulation sur PC)
```bash
pip install -r raspberry_pi/requirements.txt
# Mode normal (avec Mosquitto + ESP32 réels) :
python -m raspberry_pi.main

# Mode simulation (sans matériel ESP32 branché) :
python -m raspberry_pi.main --simulate
```
Ouvrez ensuite le tableau de bord sur **http://localhost:8000**.

### 4. Flasher les ESP32
Chaque carte dispose de son propre dossier (`esp32_node1_sensors/` et `esp32_node2_actuators/`) ouvrable avec **PlatformIO** ou **Arduino IDE**. Au premier démarrage, connectez-vous au point d'accès WiFi `ESP32-Fire-Node1` / `ESP32-Fire-Node2` (mot de passe `12345678`) pour configurer le WiFi et l'IP de la Raspberry Pi.

## Tests
```bash
pytest -v
```

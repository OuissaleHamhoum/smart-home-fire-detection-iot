/*
 * Projet 14 : Systeme IoT de prevention d'incendie domestique
 * ESP32 Node 1 - Capteurs (MQ2, DHT22, Bouton Reset)
 * Fonctionnalites :
 *   - Configuration reseau et broker MQTT via WiFiManager + Preferences (NVS)
 *   - Lecture MQ2 (gaz/fumee) et DHT22 (temperature + humidite)
 *   - Bouton Reset avec anti-rebond pour acquitter une alerte
 *   - Stockage intermediaire (buffer circulaire RAM) si WiFi/MQTT est deconnecte
 */

#include <WiFi.h>
#include <Preferences.h>
#include <WiFiManager.h>
#include <PubSubClient.h>
#include <ArduinoJson.h>
#include <DHT.h>

// -------------------- Broches (GPIO) --------------------
#define MQ2_PIN         34   // Entree analogique ADC1 (MQ2)
#define DHT_PIN         4    // Broche DATA du DHT22
#define DHT_TYPE        DHT22
#define RESET_BTN_PIN   14   // Bouton poussoir Reset (INPUT_PULLUP -> GND)
#define STATUS_LED_PIN  2    // LED integree ESP32

// -------------------- Topics MQTT -----------------------
#define TOPIC_SENSORS   "home/fire/sensors"
#define TOPIC_ACK       "home/fire/ack"
#define TOPIC_STATUS    "home/fire/node1/status"

// -------------------- Constantes ------------------------
#define PUBLISH_INTERVAL_MS   2000
#define BUFFER_CAPACITY       60    // ~2 minutes d'historique local hors-ligne
#define DEBOUNCE_DELAY_MS     60

struct SensorReading {
    float temperature;
    float humidity;
    int smokeRaw;
    float smokePpm;
    unsigned long uptimeSec;
};

// -------------------- Objets globaux --------------------
DHT dht(DHT_PIN, DHT_TYPE);
WiFiClient wifiClient;
PubSubClient mqttClient(wifiClient);
Preferences prefs;

char mqttHost[64] = "192.168.1.100";
char mqttPort[8]  = "1883";
char zoneId[32]   = "cuisine";
bool shouldSaveConfig = false;

SensorReading localBuffer[BUFFER_CAPACITY];
int bufHead = 0;
int bufCount = 0;

unsigned long lastPublishMs = 0;
unsigned long lastReconnectAttemptMs = 0;

bool lastBtnState = HIGH;
bool stableBtnState = HIGH;
unsigned long lastDebounceMs = 0;

void saveConfigCallback() {
    shouldSaveConfig = true;
}

void loadStoredConfig() {
    prefs.begin("fire_node1", true);
    String host = prefs.getString("mqtt_host", mqttHost);
    String port = prefs.getString("mqtt_port", mqttPort);
    String zone = prefs.getString("zone_id", zoneId);
    prefs.end();

    host.toCharArray(mqttHost, sizeof(mqttHost));
    port.toCharArray(mqttPort, sizeof(mqttPort));
    zone.toCharArray(zoneId, sizeof(zoneId));
}

void persistConfig() {
    prefs.begin("fire_node1", false);
    prefs.putString("mqtt_host", mqttHost);
    prefs.putString("mqtt_port", mqttPort);
    prefs.putString("zone_id", zoneId);
    prefs.end();
}

void setupWiFiManager() {
    loadStoredConfig();

    WiFiManager wm;
    wm.setSaveConfigCallback(saveConfigCallback);
    wm.setConfigPortalTimeout(180);

    WiFiManagerParameter customHost("mqtt_host", "Broker MQTT (IP Raspberry Pi)", mqttHost, sizeof(mqttHost));
    WiFiManagerParameter customPort("mqtt_port", "Port MQTT", mqttPort, sizeof(mqttPort));
    WiFiManagerParameter customZone("zone_id", "Zone (ex: cuisine, salon)", zoneId, sizeof(zoneId));

    wm.addParameter(&customHost);
    wm.addParameter(&customPort);
    wm.addParameter(&customZone);

    if (!wm.autoConnect("ESP32-Fire-Node1", "12345678")) {
        Serial.println("[WiFi] Echec connexion, redemarrage...");
        delay(2000);
        ESP.restart();
    }

    if (shouldSaveConfig) {
        strncpy(mqttHost, customHost.getValue(), sizeof(mqttHost) - 1);
        strncpy(mqttPort, customPort.getValue(), sizeof(mqttPort) - 1);
        strncpy(zoneId, customZone.getValue(), sizeof(zoneId) - 1);
        persistConfig();
    }

    Serial.print("[WiFi] Connecte, IP: ");
    Serial.println(WiFi.localIP());
}

float estimateSmokePpm(int rawAdc) {
    // Conversion lineaire simplifiee ADC 12 bits (0..4095) -> PPM (0..1000)
    // A calibrer selon le potentiometre/resistance RL du module MQ2.
    float ppm = (rawAdc / 4095.0f) * 1000.0f;
    return ppm < 0.0f ? 0.0f : ppm;
}

void pushToLocalBuffer(const SensorReading& r) {
    int idx = (bufHead + bufCount) % BUFFER_CAPACITY;
    if (bufCount < BUFFER_CAPACITY) {
        bufCount++;
    } else {
        bufHead = (bufHead + 1) % BUFFER_CAPACITY;
    }
    localBuffer[idx] = r;
    Serial.printf("[Buffer] Hors-ligne: mesure stockee (%d/%d)\n", bufCount, BUFFER_CAPACITY);
}

bool publishReading(const SensorReading& r, bool buffered) {
    JsonDocument doc;
    doc["node_id"] = "esp32_node1";
    doc["zone"] = zoneId;
    doc["temperature"] = roundf(r.temperature * 10.0f) / 10.0f;
    doc["humidity"] = roundf(r.humidity * 10.0f) / 10.0f;
    doc["smoke_raw"] = r.smokeRaw;
    doc["smoke_ppm"] = roundf(r.smokePpm * 10.0f) / 10.0f;
    doc["uptime_s"] = r.uptimeSec;
    doc["buffered"] = buffered;

    char payload[256];
    size_t len = serializeJson(doc, payload, sizeof(payload));
    return mqttClient.publish(TOPIC_SENSORS, payload, len);
}

void flushLocalBuffer() {
    while (bufCount > 0 && mqttClient.connected()) {
        SensorReading r = localBuffer[bufHead];
        if (!publishReading(r, true)) {
            break;
        }
        bufHead = (bufHead + 1) % BUFFER_CAPACITY;
        bufCount--;
        delay(20);
    }
}

bool ensureMqttConnected() {
    if (mqttClient.connected()) {
        return true;
    }
    unsigned long now = millis();
    if (now - lastReconnectAttemptMs < 4000) {
        return false;
    }
    lastReconnectAttemptMs = now;

    String clientId = "esp32-node1-" + String((uint32_t)ESP.getEfuseMac(), HEX);
    Serial.printf("[MQTT] Connexion a %s:%s...\n", mqttHost, mqttPort);
    if (mqttClient.connect(clientId.c_str(), nullptr, nullptr, TOPIC_STATUS, 0, true, "offline")) {
        mqttClient.publish(TOPIC_STATUS, "online", true);
        Serial.println("[MQTT] Connecte !");
        flushLocalBuffer();
        return true;
    }
    Serial.printf("[MQTT] Echec rc=%d\n", mqttClient.state());
    return false;
}

void handleResetButton() {
    bool reading = digitalRead(RESET_BTN_PIN);
    if (reading != lastBtnState) {
        lastDebounceMs = millis();
    }
    if ((millis() - lastDebounceMs) > DEBOUNCE_DELAY_MS) {
        if (reading != stableBtnState) {
            stableBtnState = reading;
            if (stableBtnState == LOW) {
                Serial.println("[Bouton] Acquittement alerte demande !");
                if (mqttClient.connected()) {
                    JsonDocument doc;
                    doc["node_id"] = "esp32_node1";
                    doc["zone"] = zoneId;
                    doc["action"] = "ACK_RESET";
                    char payload[128];
                    serializeJson(doc, payload, sizeof(payload));
                    mqttClient.publish(TOPIC_ACK, payload);
                }
            }
        }
    }
    lastBtnState = reading;
}

void setup() {
    Serial.begin(115200);
    pinMode(RESET_BTN_PIN, INPUT_PULLUP);
    pinMode(STATUS_LED_PIN, OUTPUT);
    digitalWrite(STATUS_LED_PIN, LOW);

    dht.begin();
    analogReadResolution(12);

    setupWiFiManager();
    mqttClient.setServer(mqttHost, atoi(mqttPort));
    mqttClient.setBufferSize(512);
}

void loop() {
    if (WiFi.status() == WL_CONNECTED) {
        ensureMqttConnected();
        mqttClient.loop();
    }

    handleResetButton();

    unsigned long now = millis();
    if (now - lastPublishMs >= PUBLISH_INTERVAL_MS) {
        lastPublishMs = now;

        float temp = dht.readTemperature();
        float hum = dht.readHumidity();
        int smokeRaw = analogRead(MQ2_PIN);

        if (isnan(temp) || isnan(hum)) {
            Serial.println("[DHT22] Erreur lecture capteur, nouvelle tentative au prochain cycle.");
            return;
        }

        SensorReading r{
            temp,
            hum,
            smokeRaw,
            estimateSmokePpm(smokeRaw),
            now / 1000UL
        };

        if (mqttClient.connected()) {
            flushLocalBuffer();
            if (publishReading(r, false)) {
                digitalWrite(STATUS_LED_PIN, HIGH);
                delay(40);
                digitalWrite(STATUS_LED_PIN, LOW);
                Serial.printf("[MQTT] Temp=%.1fC Hum=%.1f%% Smoke=%.1f ppm (raw=%d)\n",
                              r.temperature, r.humidity, r.smokePpm, r.smokeRaw);
            } else {
                pushToLocalBuffer(r);
            }
        } else {
            pushToLocalBuffer(r);
        }
    }
}

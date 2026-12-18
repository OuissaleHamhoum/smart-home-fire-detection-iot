/*
 * Projet 14 : Systeme IoT de prevention d'incendie domestique
 * ESP32 Node 2 - Actionneurs (Buzzer, LED RGB, Servomoteur, Ecran OLED)
 * Fonctionnalites :
 *   - Configuration reseau et broker MQTT via WiFiManager + Preferences (NVS)
 *   - Reception des commandes Raspberry Pi sur "home/fire/commands"
 *   - LED RGB : Rouge (CRITICAL), Jaune (PRE_ALERT), Vert (NORMAL)
 *   - Buzzer : signal intermittent (PRE_ALERT) ou continu/rapide (CRITICAL)
 *   - Servomoteur : declenchement micro-extinction / brouillard (0 deg = OFF, 90 deg = ON)
 *   - Ecran OLED SSD1306 (I2C) : temperature, fumee, niveau d'alerte et etat pompe
 */

#include <WiFi.h>
#include <Preferences.h>
#include <WiFiManager.h>
#include <PubSubClient.h>
#include <ArduinoJson.h>
#include <ESP32Servo.h>
#include <Wire.h>
#include <Adafruit_GFX.h>
#include <Adafruit_SSD1306.h>

// -------------------- Broches (GPIO) --------------------
#define BUZZER_PIN      25
#define LED_RED_PIN     26
#define LED_GREEN_PIN   27
#define LED_BLUE_PIN    14
#define SERVO_PIN       13
#define OLED_SDA        21
#define OLED_SCL        22

// Mettre true si votre LED RGB est a anode commune (VCC), false si cathode commune (GND)
#define RGB_COMMON_ANODE false

// -------------------- OLED ------------------------------
#define SCREEN_WIDTH    128
#define SCREEN_HEIGHT   64
#define OLED_ADDR       0x3C

// -------------------- Topics MQTT -----------------------
#define TOPIC_COMMANDS  "home/fire/commands"
#define TOPIC_ACTUATORS "home/fire/actuators/status"
#define TOPIC_STATUS    "home/fire/node2/status"

// -------------------- Etat systeme ----------------------
WiFiClient wifiClient;
PubSubClient mqttClient(wifiClient);
Preferences prefs;
Servo extinguisherServo;
Adafruit_SSD1306 display(SCREEN_WIDTH, SCREEN_HEIGHT, &Wire, -1);

char mqttHost[64] = "192.168.1.100";
char mqttPort[8]  = "1883";
bool shouldSaveConfig = false;
bool oledReady = false;

String currentAlertLevel = "NORMAL"; // NORMAL | PRE_ALERT | CRITICAL
String currentZone = "cuisine";
bool buzzerActive = false;
bool extinguisherActive = false;
float lastTemp = 0.0f;
float lastSmokePpm = 0.0f;

unsigned long lastReconnectAttemptMs = 0;
unsigned long lastBuzzerToggleMs = 0;
bool buzzerToneState = false;

void saveConfigCallback() {
    shouldSaveConfig = true;
}

void loadStoredConfig() {
    prefs.begin("fire_node2", true);
    String host = prefs.getString("mqtt_host", mqttHost);
    String port = prefs.getString("mqtt_port", mqttPort);
    prefs.end();

    host.toCharArray(mqttHost, sizeof(mqttHost));
    port.toCharArray(mqttPort, sizeof(mqttPort));
}

void persistConfig() {
    prefs.begin("fire_node2", false);
    prefs.putString("mqtt_host", mqttHost);
    prefs.putString("mqtt_port", mqttPort);
    prefs.end();
}

void setRgbColor(uint8_t r, uint8_t g, uint8_t b) {
    if (RGB_COMMON_ANODE) {
        r = 255 - r;
        g = 255 - g;
        b = 255 - b;
    }
    analogWrite(LED_RED_PIN, r);
    analogWrite(LED_GREEN_PIN, g);
    analogWrite(LED_BLUE_PIN, b);
}

void applyAlertVisuals() {
    if (currentAlertLevel == "CRITICAL") {
        setRgbColor(255, 0, 0);     // Rouge : incendie confirme
    } else if (currentAlertLevel == "PRE_ALERT") {
        setRgbColor(255, 180, 0);   // Jaune : fumee detectee
    } else {
        setRgbColor(0, 255, 0);     // Vert : normal
    }

    int targetAngle = extinguisherActive ? 90 : 0;
    extinguisherServo.write(targetAngle);
}

void updateOled() {
    if (!oledReady) return;

    display.clearDisplay();
    display.setTextSize(1);
    display.setTextColor(SSD1306_WHITE);

    display.setCursor(0, 0);
    display.println("PROJET 14 - INCENDIE");
    display.drawLine(0, 10, 127, 10, SSD1306_WHITE);

    display.setCursor(0, 14);
    display.printf("Etat : %s\n", currentAlertLevel.c_str());

    display.setCursor(0, 26);
    display.printf("Temp : %.1f C\n", lastTemp);

    display.setCursor(0, 38);
    display.printf("Fumee: %.0f ppm\n", lastSmokePpm);

    display.setCursor(0, 50);
    display.printf("Extinc: %s | %s", extinguisherActive ? "ON" : "OFF", currentZone.c_str());

    display.display();
}

void publishActuatorState() {
    if (!mqttClient.connected()) return;
    JsonDocument doc;
    doc["node_id"] = "esp32_node2";
    doc["alert_level"] = currentAlertLevel;
    doc["buzzer"] = buzzerActive;
    doc["extinguisher"] = extinguisherActive;
    doc["servo_angle"] = extinguisherActive ? 90 : 0;

    char payload[192];
    size_t len = serializeJson(doc, payload, sizeof(payload));
    mqttClient.publish(TOPIC_ACTUATORS, payload, len);
}

void mqttCallback(char* topic, byte* payload, unsigned int length) {
    JsonDocument doc;
    DeserializationError err = deserializeJson(doc, payload, length);
    if (err) {
        Serial.printf("[MQTT] JSON invalide: %s\n", err.c_str());
        return;
    }

    if (doc["alert_level"].is<const char*>()) {
        currentAlertLevel = doc["alert_level"].as<const char*>();
    }
    if (doc["zone"].is<const char*>()) {
        currentZone = doc["zone"].as<const char*>();
    }
    if (doc["buzzer"].is<bool>()) {
        buzzerActive = doc["buzzer"].as<bool>();
    }
    if (doc["extinguisher"].is<bool>()) {
        extinguisherActive = doc["extinguisher"].as<bool>();
    }
    if (doc["temperature"].is<float>() || doc["temperature"].is<int>()) {
        lastTemp = doc["temperature"].as<float>();
    }
    if (doc["smoke_ppm"].is<float>() || doc["smoke_ppm"].is<int>()) {
        lastSmokePpm = doc["smoke_ppm"].as<float>();
    }

    Serial.printf("[CMD] Alerte=%s Buzzer=%d Extinc=%d Temp=%.1f Fumee=%.1f\n",
                  currentAlertLevel.c_str(), buzzerActive, extinguisherActive, lastTemp, lastSmokePpm);

    applyAlertVisuals();
    updateOled();
    publishActuatorState();
}

void setupWiFiManager() {
    loadStoredConfig();

    WiFiManager wm;
    wm.setSaveConfigCallback(saveConfigCallback);
    wm.setConfigPortalTimeout(180);

    WiFiManagerParameter customHost("mqtt_host", "Broker MQTT (IP Raspberry Pi)", mqttHost, sizeof(mqttHost));
    WiFiManagerParameter customPort("mqtt_port", "Port MQTT", mqttPort, sizeof(mqttPort));

    wm.addParameter(&customHost);
    wm.addParameter(&customPort);

    if (!wm.autoConnect("ESP32-Fire-Node2", "12345678")) {
        Serial.println("[WiFi] Echec connexion, redemarrage...");
        delay(2000);
        ESP.restart();
    }

    if (shouldSaveConfig) {
        strncpy(mqttHost, customHost.getValue(), sizeof(mqttHost) - 1);
        strncpy(mqttPort, customPort.getValue(), sizeof(mqttPort) - 1);
        persistConfig();
    }

    Serial.print("[WiFi] Connecte, IP: ");
    Serial.println(WiFi.localIP());
}

bool ensureMqttConnected() {
    if (mqttClient.connected()) return true;

    unsigned long now = millis();
    if (now - lastReconnectAttemptMs < 4000) return false;
    lastReconnectAttemptMs = now;

    String clientId = "esp32-node2-" + String((uint32_t)ESP.getEfuseMac(), HEX);
    Serial.printf("[MQTT] Connexion a %s:%s...\n", mqttHost, mqttPort);
    if (mqttClient.connect(clientId.c_str(), nullptr, nullptr, TOPIC_STATUS, 0, true, "offline")) {
        mqttClient.publish(TOPIC_STATUS, "online", true);
        mqttClient.subscribe(TOPIC_COMMANDS);
        Serial.println("[MQTT] Connecte et abonne aux commandes !");
        publishActuatorState();
        return true;
    }
    return false;
}

void updateBuzzer() {
    if (!buzzerActive) {
        noTone(BUZZER_PIN);
        buzzerToneState = false;
        return;
    }

    unsigned long now = millis();
    unsigned long interval = (currentAlertLevel == "CRITICAL") ? 180 : 700;
    if (now - lastBuzzerToggleMs >= interval) {
        lastBuzzerToggleMs = now;
        buzzerToneState = !buzzerToneState;
        if (buzzerToneState) {
            tone(BUZZER_PIN, currentAlertLevel == "CRITICAL" ? 2600 : 1400);
        } else {
            noTone(BUZZER_PIN);
        }
    }
}

void setup() {
    Serial.begin(115200);

    pinMode(LED_RED_PIN, OUTPUT);
    pinMode(LED_GREEN_PIN, OUTPUT);
    pinMode(LED_BLUE_PIN, OUTPUT);
    pinMode(BUZZER_PIN, OUTPUT);

    extinguisherServo.attach(SERVO_PIN);
    extinguisherServo.write(0);

    Wire.begin(OLED_SDA, OLED_SCL);
    oledReady = display.begin(SSD1306_SWITCHCAPVCC, OLED_ADDR);
    if (!oledReady) {
        Serial.println("[OLED] Ecran SSD1306 non detecte.");
    }

    applyAlertVisuals();
    updateOled();

    setupWiFiManager();
    mqttClient.setServer(mqttHost, atoi(mqttPort));
    mqttClient.setBufferSize(512);
    mqttClient.setCallback(mqttCallback);
}

void loop() {
    if (WiFi.status() == WL_CONNECTED) {
        ensureMqttConnected();
        mqttClient.loop();
    }
    updateBuzzer();
}

// ===== DONGLE (Seeed XIAO ESP32-S3) =====
// Va conectado a un puerto USB del CPU. Detecta si el USB pierde energía
// (CPU desconectado) y se lo avisa al cerebro por ESP-NOW.
//
// Conexiones:
//   VUSB --[10k]--+--[20k]-- GND    (divisor de voltaje, en la fila VUSB/GND/3V3/D10)
//                 |
//                 +-- D10 (GPIO9)   -> ~3.3 V con USB, 0 V sin USB
//   (20k da margen aunque el USB entregue 5.25 V: máximo 3.5 V en el pin)
//   Batería LiPo 3.7 V      -> pads BAT+ / BAT- de la parte de abajo
//   Antena externa          -> conector U.FL de la XIAO (OBLIGATORIA)
//
// Arduino IDE: Placa "XIAO_ESP32S3", "USB CDC On Boot: Enabled".

#include <esp_now.h>
#include <WiFi.h>
#include <esp_wifi.h>
#include <esp_sleep.h>

// ---------- Configuración ----------
#define ID_DONGLE "DONGLE_ESTACION_PC_01"     // único por dongle; se relaciona con la PC en node_sensor/.env
constexpr gpio_num_t PIN_USB_SENSE = GPIO_NUM_9;   // D10 de la XIAO ESP32-S3 (mismo lado que 5V y GND)
constexpr uint8_t CANAL_WIFI = 1;                  // igual en el cerebro
constexpr bool USAR_LONG_RANGE = true;             // igual en el cerebro (más alcance)
constexpr unsigned long DEBOUNCE_MS = 50;
constexpr unsigned long RETRY_RAPIDO_MS = 200;
constexpr int REINTENTOS_RAPIDOS = 5;
constexpr unsigned long RETRY_LENTO_MS = 2000;
constexpr unsigned long HEARTBEAT_MS = 10000;
constexpr unsigned long DORMIR_SIN_CEREBRO_MS = 3UL * 60UL * 1000UL;  // modo ahorro
constexpr bool DEBUG_PIN = true;

// MAC del cerebro: la imprime el cerebro al arrancar. Cópiala aquí.
uint8_t receptorMAC[] = {0x00, 0x00, 0x00, 0x00, 0x00, 0x00};

typedef struct struct_message {
  char id_dispositivo[32];
  int estado_alerta;   // 1 = USB sin energía (alerta), 0 = con energía
} struct_message;

struct_message mensaje;

bool estadoEstableUSB = true;
bool ultimaLecturaUSB = true;
unsigned long ultimoCambioMs = 0;

volatile bool confirmado = true;
volatile bool fallo = false;
volatile unsigned long ultimoAckMs = 0;

bool avisarConfirmacion = false;
int intentos = 0;
unsigned long ultimoIntentoMs = 0;
unsigned long ultimoDebugMs = 0;

// Firma del callback para el core ESP32 de Arduino 3.3 o más nuevo.
// En 3.0–3.2 usa: void alEnviarDatos(const uint8_t *mac, esp_now_send_status_t status)
void alEnviarDatos(const wifi_tx_info_t *info, esp_now_send_status_t status) {
  if (status == ESP_NOW_SEND_SUCCESS) {
    confirmado = true;
    ultimoAckMs = millis();
  } else {
    fallo = true;
  }
}

void dormir() {
  Serial.println("[AHORRO] Sin energía USB y sin cerebro: durmiendo hasta que regrese la energía...");
  Serial.flush();
  esp_now_deinit();
  WiFi.mode(WIFI_OFF);
  esp_sleep_enable_ext0_wakeup(PIN_USB_SENSE, 1);   // despierta cuando D10 vuelve a HIGH
  esp_deep_sleep_start();                           // al despertar empieza otra vez en setup()
}

void enviarEstado() {
  esp_err_t res = esp_now_send(receptorMAC, (uint8_t *)&mensaje, sizeof(mensaje));
  intentos++;
  ultimoIntentoMs = millis();
  if (res != ESP_OK) {
    Serial.printf("[ESP-NOW] Error al encolar (%s), intento %d\n", esp_err_to_name(res), intentos);
  }
}

void nuevoEstado(int estado) {
  mensaje.estado_alerta = estado;
  confirmado = false;
  avisarConfirmacion = true;
  intentos = 0;
  enviarEstado();
}

void setup() {
  Serial.begin(115200);
  delay(1500);
  pinMode(PIN_USB_SENSE, INPUT);   // el divisor ya hace de pull-down

  snprintf(mensaje.id_dispositivo, sizeof(mensaje.id_dispositivo), "%s", ID_DONGLE);

  WiFi.mode(WIFI_STA);
  WiFi.disconnect();
  if (USAR_LONG_RANGE) {
    esp_wifi_set_protocol(WIFI_IF_STA, WIFI_PROTOCOL_LR);
  }
  esp_wifi_set_channel(CANAL_WIFI, WIFI_SECOND_CHAN_NONE);
  WiFi.setSleep(false);

  if (esp_now_init() != ESP_OK) {
    Serial.println("[ERROR] Fallo al iniciar ESP-NOW, reiniciando...");
    delay(2000);
    ESP.restart();
  }
  esp_now_register_send_cb(alEnviarDatos);

  esp_now_peer_info_t peer = {};
  memcpy(peer.peer_addr, receptorMAC, 6);
  peer.channel = CANAL_WIFI;
  peer.encrypt = false;
  if (esp_now_add_peer(&peer) != ESP_OK) {
    Serial.println("[ERROR] No se pudo registrar al cerebro como peer");
  }

  bool inicial = (digitalRead(PIN_USB_SENSE) == HIGH);
  ultimaLecturaUSB = inicial;
  estadoEstableUSB = inicial;
  Serial.printf("[LISTO] %s | USB: %s\n", ID_DONGLE, inicial ? "CON ENERGÍA (0)" : "SIN ENERGÍA (1)");

  ultimoAckMs = millis();
  nuevoEstado(inicial ? 0 : 1);
}

void loop() {
  unsigned long ahora = millis();
  bool lectura = (digitalRead(PIN_USB_SENSE) == HIGH);

  if (lectura != ultimaLecturaUSB) {
    ultimaLecturaUSB = lectura;
    ultimoCambioMs = ahora;
  }
  if ((ahora - ultimoCambioMs) >= DEBOUNCE_MS && estadoEstableUSB != ultimaLecturaUSB) {
    estadoEstableUSB = ultimaLecturaUSB;
    Serial.println(estadoEstableUSB ? "[EVENTO] USB con energía -> estado 0"
                                    : "[EVENTO] USB SIN ENERGÍA -> estado 1");
    nuevoEstado(estadoEstableUSB ? 0 : 1);
  }

  if (fallo) {
    fallo = false;
    Serial.printf("[ESP-NOW] Sin confirmación del cerebro (intento %d)\n", intentos);
  }

  if (!confirmado) {
    unsigned long espera = (intentos < REINTENTOS_RAPIDOS) ? RETRY_RAPIDO_MS : RETRY_LENTO_MS;
    if ((ahora - ultimoIntentoMs) >= espera) enviarEstado();
  } else {
    if (avisarConfirmacion) {
      Serial.printf("[ESP-NOW] Estado %d confirmado por el cerebro\n", mensaje.estado_alerta);
      avisarConfirmacion = false;
    }
    if ((ahora - ultimoIntentoMs) >= HEARTBEAT_MS) {   // latido
      confirmado = false;
      intentos = 0;
      enviarEstado();
    }
  }

  // Modo ahorro: laboratorio cerrado (sin energía y sin cerebro)
  if (!estadoEstableUSB &&
      (ahora - ultimoAckMs) > DORMIR_SIN_CEREBRO_MS &&
      (ahora - ultimoCambioMs) > DORMIR_SIN_CEREBRO_MS) {
    dormir();
  }

  if (DEBUG_PIN && (ahora - ultimoDebugMs) >= 1000) {
    ultimoDebugMs = ahora;
    int milivolts = analogReadMilliVolts(PIN_USB_SENSE);
    pinMode(PIN_USB_SENSE, INPUT);   // el ADC deja el pin en modo analógico: regresarlo a digital
    Serial.printf("[DEBUG] Pin=%d  Voltaje=%d mV\n", digitalRead(PIN_USB_SENSE), milivolts);
  }

  delay(2);
}

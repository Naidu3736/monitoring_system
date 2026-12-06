// ===== CEREBRO (Seeed XIAO ESP32-S3) =====
// Va conectado por USB a la computadora donde corre node_sensor (normalmente la
// misma del hub). Recibe a todos los dongles por ESP-NOW y reenvía cada mensaje
// por USB como una línea de texto que lee node_sensor/main.py:
//
//   @D,<id_dongle>,<estado>,<rssi>      ej: @D,DONGLE_ESTACION_PC_01,1,-58
//
// No se conecta al WiFi del laboratorio: así se queda fijo en CANAL_WIFI y la
// comunicación con los dongles no depende del router.
//
// Arduino IDE: Placa "XIAO_ESP32S3", "USB CDC On Boot: Enabled".
// Antena externa en el conector U.FL (OBLIGATORIA).

#include <esp_now.h>
#include <WiFi.h>
#include <esp_wifi.h>
#include <esp_mac.h>

constexpr uint8_t CANAL_WIFI = 1;        // igual en los dongles
constexpr bool USAR_LONG_RANGE = true;   // igual en los dongles

typedef struct struct_message {
  char id_dispositivo[32];
  int estado_alerta;   // 1 = USB sin energía (alerta), 0 = con energía
} struct_message;

typedef struct {
  struct_message m;
  int rssi;
} paquete_t;

QueueHandle_t cola;

void onDataRecv(const esp_now_recv_info_t *info, const uint8_t *data, int len) {
  if (len != sizeof(struct_message)) return;
  paquete_t p;
  memcpy(&p.m, data, len);
  p.rssi = (info && info->rx_ctrl) ? info->rx_ctrl->rssi : 0;
  xQueueSend(cola, &p, 0);
}

void imprimirMAC() {
  uint8_t mac[6];
  esp_read_mac(mac, ESP_MAC_WIFI_STA);
  Serial.printf("[CEREBRO LISTO] MAC: %02X:%02X:%02X:%02X:%02X:%02X\n",
                mac[0], mac[1], mac[2], mac[3], mac[4], mac[5]);
  Serial.printf("[CEREBRO LISTO] Pega esto en el dongle: uint8_t receptorMAC[] = {0x%02X, 0x%02X, 0x%02X, 0x%02X, 0x%02X, 0x%02X};\n",
                mac[0], mac[1], mac[2], mac[3], mac[4], mac[5]);
  Serial.printf("[CEREBRO LISTO] Canal: %d | Long Range: %s\n", CANAL_WIFI, USAR_LONG_RANGE ? "sí" : "no");
}

void setup() {
  Serial.begin(115200);
  delay(1500);

  cola = xQueueCreate(32, sizeof(paquete_t));

  WiFi.mode(WIFI_STA);
  WiFi.disconnect();
  if (USAR_LONG_RANGE) {
    esp_wifi_set_protocol(WIFI_IF_STA, WIFI_PROTOCOL_LR);
  }
  esp_wifi_set_channel(CANAL_WIFI, WIFI_SECOND_CHAN_NONE);

  if (esp_now_init() != ESP_OK) {
    Serial.println("[ERROR] No se pudo iniciar ESP-NOW, reiniciando...");
    delay(2000);
    ESP.restart();
  }
  esp_now_register_recv_cb(onDataRecv);
  imprimirMAC();
}

unsigned long ultimoAvisoMac = 0;

void loop() {
  paquete_t p;
  while (xQueueReceive(cola, &p, 0) == pdTRUE) {
    p.m.id_dispositivo[sizeof(p.m.id_dispositivo) - 1] = '\0';
    Serial.printf("@D,%s,%d,%d\n", p.m.id_dispositivo, p.m.estado_alerta, p.rssi);
  }
  // Repite la MAC cada minuto, por si el Monitor Serie se abrió tarde
  if (millis() - ultimoAvisoMac > 60000) {
    ultimoAvisoMac = millis();
    imprimirMAC();
  }
  delay(5);
}

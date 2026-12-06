# node_sensor — Dongles de energía + cerebro ESP32

Conecta los **dongles** (uno por PC) con el **hub**, usando el mismo formato JSON
que ya usa `pc_monitoring`. El hub no necesita ningún cambio.

```
Dongle (XIAO ESP32-S3, en el USB de cada PC)
   │  ESP-NOW (radio directa, no usa el WiFi del laboratorio)
   ▼
Cerebro (XIAO ESP32-S3, por USB en la PC del hub)
   │  Serial USB:  @D,<id_dongle>,<estado>,<rssi>
   ▼
node_sensor/main.py  (puente)
   │  TCP + JSON por línea:  {"pc_name","device_name","action","sys_name"}
   ▼
hub (server.py → AlertManager → Telegram / correo)
```

## ¿Por qué hay un puente en Python y el ESP32 no manda el JSON directo?

El ESP32 sí puede armar JSON. Se hizo así por dos razones:

1. **El cerebro no se conecta al WiFi.** ESP-NOW y el WiFi tienen que usar el
   mismo canal de radio. Si el cerebro se conectara al router, todos los dongles
   tendrían que seguir el canal del router, y la red de la escuela podría
   bloquear la conexión al hub. Por USB no hay ese problema.
2. **Los dongles mandan un "latido" cada 10 s** y repiten su estado. El hub
   manda una alerta por cada mensaje que recibe, así que alguien tiene que
   filtrar. El puente solo reenvía los **cambios** y además detecta:
   - Dongle que deja de responder (fuera de alcance, dañado o sin batería).
   - Varios dongles sin energía a la vez → **un** aviso de "posible corte de
     luz" en lugar de una alerta por PC. En horario de cierre no se avisa.
   - Si el hub se reinicia, los reportes se guardan y se reenvían al reconectar.

## Reportes que manda al hub

| Situación | pc_name | action | device_name |
|---|---|---|---|
| Desconectan el CPU (el USB pierde energía) | PC del dongle | `remove` | Dongle de energía: CPU desconectado |
| Lo reconectan | PC del dongle | `add` | Dongle de energía: CPU reconectado |
| El dongle deja de mandar latidos | PC del dongle | `remove` | Dongle sin señal (…) |
| Vuelve a responder | PC del dongle | `add` | Dongle volvió a responder |
| ≥3 dongles sin energía a la vez | `LAB_NAME` | `change` | Posible corte de luz: N equipos… |
| Se desconecta / conecta el cerebro | `LAB_NAME` | `remove` / `add` | Cerebro (ESP32 receptor)… |

`pc_name` sale de `DONGLES` en el `.env`; usa el mismo nombre que `PC_NAME` en
`pc_monitoring/.env` para que en Telegram las alertas de la misma PC coincidan.

## Instalación (en la PC del hub)

```bash
pip install -r node_sensor/requirements.txt
cp node_sensor/.env.example node_sensor/.env     # en Windows: copy
# editar node_sensor/.env
python -m node_sensor.main                        # desde la raíz del repositorio
```

## Probar sin cerebro (modo simulación)

No necesita pyserial ni ningún ESP32. Con el hub corriendo en otra terminal:

```bash
python -m node_sensor.main --demo      # reproduce sola una desconexión y reconexión
python -m node_sensor.main --simular   # tú escribes lo que mandaría el cerebro
```

En modo `--simular` escribe, por ejemplo, `@D,DONGLE_ESTACION_PC_01,1,-50` (CPU
desconectado) y luego `@D,DONGLE_ESTACION_PC_01,0,-50` (reconectado). Si el hub
tiene Telegram configurado, las alertas llegan al celular.

## Firmware (Arduino IDE)

Placa **XIAO_ESP32S3**, **USB CDC On Boot: Enabled**, antena externa conectada.

1. Subir `firmware/cerebro/cerebro.ino` y copiar la línea `uint8_t receptorMAC[] = …`
   que imprime en el Monitor Serie.
2. En `firmware/dongle/dongle.ino`, pegar esa línea y cambiar `ID_DONGLE`
   (uno distinto por dongle). Subirlo.
3. Cerrar el Monitor Serie antes de correr `node_sensor` (solo un programa puede
   usar el puerto a la vez).

Conexiones del dongle: `VUSB —[10k]— D10 —[20k]— GND` y batería LiPo 3.7 V en los
pads BAT+/BAT− de la XIAO. Con el multímetro, D10 debe marcar ~3.3 V con USB y
~0 V sin USB (con la batería conectada).

## Notas para el equipo (observaciones sobre el código actual, sin cambios hechos)

- `pc_monitoring/windows_monitoring.py` vigila **cualquier** dispositivo USB, así que
  conectar una memoria USB también genera una alerta; y cada `add` llega a Telegram.
  Tal vez convenga alertar solo `remove`, o filtrar teclado / mouse / monitor.
- Si el hub se reinicia, `ClientPC.send_report` lanza un error en el hilo del
  watcher y esa PC deja de reportar sin avisar. `node_sensor/client/node_client.py`
  tiene una versión con reconexión y cola que se podría reutilizar.
- `pc_monitoring` no manda latidos: si alguien cierra el programa, el hub no se
  entera. El dongle cubre que desconecten el CPU, pero no que cierren el programa.

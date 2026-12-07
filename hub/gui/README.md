# Interfaz de monitoreo

Aplicación de escritorio PyQt6 integrada con el backend actual de `hub/`. El
servidor TCP se ejecuta por separado con `python -m hub.main`; la interfaz no
recibe conexiones de agentes y consulta en SQLite los eventos y el estado de
los equipos. También permite administrar la topología, operadores,
credenciales de alerta y listas de destinatarios.

## Requisitos

- Python 3.10 o posterior.
- Las dependencias del Hub y de la interfaz:

```powershell
python -m pip install -r hub\requirements.txt -r hub\gui\requirements.txt
```

En Linux, usa las mismas rutas relativas con `/`.

## Iniciar la aplicación

Desde la raíz del repositorio:

```powershell
Copy-Item hub\.env.example hub\.env
python -m hub.main
```

En otra terminal, inicia la interfaz:

```powershell
python -m hub.gui
```

Edita `hub/.env` o usa **Configuración del Sistema → Alertas y Hub** para
configurar la dirección y el puerto del Hub, el token de Telegram y las
credenciales SMTP. El Hub escucha por defecto en `0.0.0.0:5050`. Reinicia el
proceso `python -m hub.main` después de cambiar su host o puerto.

La primera ejecución crea la configuración local de la interfaz en
`hub/gui/config/`. Si no existe un usuario, se crea `admin` con contraseña
`admin123`; cámbiala desde **Operadores y Acceso**.

## Destinatarios de alertas

Los correos y chat IDs se agregan o quitan desde la pestaña **Alertas y Hub**.
La interfaz y el comando `hub.manage_recipients` comparten el archivo
la base de datos SQLite compartida, por lo que los cambios hechos con cualquiera
de los dos métodos se reflejan al pulsar **Recargar valores**. La interfaz
actualiza los canales activos después de cada cambio hecho desde la propia UI.

También se pueden administrar desde la raíz del repositorio:

```powershell
python -m hub.manage_recipients add seguridad@example.com
python -m hub.manage_recipients add 123456789 --channel telegram
python -m hub.manage_recipients list
python -m hub.manage_recipients list --channel telegram
```

Para quitar destinatarios, reemplaza `add` por `remove`. Los chat IDs no son
credenciales; el token del bot y las credenciales SMTP permanecen en
`hub/.env`.

## Conectar agentes

En cada equipo supervisado, instala las dependencias del agente y configura
`pc_monitoring/.env` a partir de `pc_monitoring/.env.example`. `SERVER_HOST`
debe ser la dirección IP del equipo que ejecuta el Hub y `SERVER_PORT`
debe coincidir con `HUB_PORT`:

```powershell
python -m pip install -r pc_monitoring\requirements.txt
Copy-Item pc_monitoring\.env.example pc_monitoring\.env
python -m pc_monitoring.main
```

En Windows, el cliente escucha el fin de sesión del sistema y notifica el
apagado al Hub antes de cerrar; el Hub debe estar accesible para registrar el
evento.

El historial consultable se guarda en `monitoring.db`. Los archivos `.log`
son opcionales: `ALERT_LOG_FILE=logs/alerts.log` mantiene una copia técnica
legible; si se deja vacío, no se crea el archivo de respaldo.

## Dependencias

- `hub/requirements.txt`: dependencias del Hub y del envío de alertas.
- `hub/gui/requirements.txt`: toolkit de escritorio PyQt6.
- `pc_monitoring/requirements.txt`: dependencias del agente de estaciones.

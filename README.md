## monitoring_system ##

### Destinatarios de correo en ejecución

Administra los destinatarios desde la raíz del proyecto; los cambios se aplican
en la siguiente alerta, sin reiniciar el hub:

```shell
manage-recipients list
manage-recipients add persona@ejemplo.com
manage-recipients remove persona@ejemplo.com
manage-recipients list --channel telegram
manage-recipients add 123456789 --channel telegram
manage-recipients remove 123456789 --channel telegram
```

En Windows, agrega la carpeta del proyecto al `PATH` de usuario para ejecutar
`manage-recipients` desde cualquier ubicación. Sin modificar el `PATH`, ejecuta
`.\manage-recipients.cmd` desde la carpeta del proyecto.

Las listas se guardan juntas en `hub/.alert_recipients.json`, que no se sube a
Git. Los archivos separados anteriores se combinan automáticamente al ejecutar
el comando o al enviar la siguiente alerta. El token de Telegram se mantiene en
`hub/.env`; los chat IDs se administran con el comando.

### Desarrollo

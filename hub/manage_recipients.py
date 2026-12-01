import argparse

from hub.alerts.alert_recipients import (
    load_chat_ids,
    load_recipients,
    parse_chat_ids,
    parse_recipients,
    save_chat_ids,
    save_recipients,
)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Administra destinatarios de alertas sin reiniciar el hub."
    )
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("list", help="Muestra los destinatarios actuales")
    add_command = commands.add_parser("add", help="Agrega un destinatario")
    add_command.add_argument("recipient")
    remove_command = commands.add_parser("remove", help="Quita un destinatario")
    remove_command.add_argument("recipient")
    for command in (commands.choices["list"], add_command, remove_command):
        command.add_argument(
            "--channel",
            choices=("email", "telegram"),
            default="email",
            help="Canal que se va a administrar (por defecto: email)",
        )
    args = parser.parse_args()

    try:
        is_telegram = args.channel == "telegram"
        parse_values = parse_chat_ids if is_telegram else parse_recipients
        load_values = load_chat_ids if is_telegram else load_recipients
        save_values = save_chat_ids if is_telegram else save_recipients
        recipients = list(load_values())

        if args.command == "list":
            if recipients:
                print("\n".join(recipients))
            else:
                print("No hay destinatarios configurados.")
            return

        parsed = parse_values(args.recipient)
        if len(parsed) != 1:
            parser.error("Indica un solo destinatario.")
        address = parsed[0]

        if args.command == "add":
            if address.casefold() in {item.casefold() for item in recipients}:
                print(f"Ya estaba agregado: {address}")
                return
            recipients.append(address)
        elif args.command == "remove":
            updated = [
                item for item in recipients if item.casefold() != address.casefold()
            ]
            if len(updated) == len(recipients):
                parser.error(f"El destinatario no está configurado: {address}")
            recipients = updated

        save_values(recipients)
        print(f"Destinatarios actualizados ({len(recipients)}).")
    except (OSError, RuntimeError, ValueError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()

import sys

from PyQt6.QtWidgets import QApplication

from .ui.ui_main_window import DashboardPrincipal


def main() -> None:
    app = QApplication(sys.argv)
    ventana = DashboardPrincipal()
    ventana.showMaximized()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()

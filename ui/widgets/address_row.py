# -*- coding: utf-8 -*-
"""An address to open by hand, on one line with its « Copy »: the page of the sign-in to FilterMate Cloud where QGIS has
no browser to open (a container, a remote session). Under the account in the settings and in the welcome of AGENT."""
from qgis.PyQt.QtCore import QCoreApplication
from qgis.PyQt.QtWidgets import QApplication, QHBoxLayout, QLineEdit, QPushButton, QWidget


def _tr(text: str) -> str:
    return QCoreApplication.translate("AgentPanel", text)


class AddressRow(QWidget):
    """Hidden while there is no address to show."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.line = QLineEdit(self)
        self.line.setReadOnly(True)
        self.line.setAccessibleName(_tr("Address"))
        self.copy_button = QPushButton(_tr("Copy"), self)
        self.copy_button.clicked.connect(self._copy)
        layout.addWidget(self.line, 1)
        layout.addWidget(self.copy_button)
        self.hide()

    def set_address(self, address: str) -> None:
        self.line.setText(address)
        self.line.setCursorPosition(0)  # its beginning: the host it leads to
        self.setVisible(bool(address))

    def _copy(self) -> None:
        self.line.selectAll()  # shows that the whole of it went
        QApplication.clipboard().setText(self.line.text())

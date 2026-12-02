"""Lekkie okienko dopytywania (follow-up) z pełną obsługą fokusu klawiatury."""

from __future__ import annotations

from typing import Optional

from PyQt6.QtCore import QPoint, Qt, pyqtSignal
from PyQt6.QtGui import QKeyEvent
from PyQt6.QtWidgets import (
    QHBoxLayout,
    QLineEdit,
    QPushButton,
    QWidget,
)

from screenlens.i18n import tr


class FollowUpPopup(QWidget):
    """Bezramkowy pasek dopytywania kontekstowego otwierany pod ramką ScreenLens."""

    submitted = pyqtSignal(str)

    def __init__(self, parent: Optional[QWidget] = None, language: str = "auto") -> None:
        super().__init__(parent)
        self._language = language
        self.setWindowFlags(
            Qt.WindowType.Tool
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
        )
        # Zamknięcie tego paska NIE może zamykać całej aplikacji
        self.setAttribute(Qt.WidgetAttribute.WA_QuitOnClose, False)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)

        self.container = QWidget(self)
        self.container.setObjectName("followupContainer")
        self.container.setStyleSheet(
            """
            #followupContainer {
                background-color: rgba(22, 24, 30, 245);
                border: 1px solid #30363D;
                border-radius: 6px;
            }
            QLineEdit {
                background-color: rgba(255, 255, 255, 16);
                color: #F0F6FC;
                border: 1px solid #3D444D;
                border-radius: 4px;
                padding: 4px 8px;
                font-size: 12px;
            }
            QLineEdit:focus {
                border: 1px solid #58A6FF;
            }
            QPushButton {
                background-color: #238636;
                color: #FFFFFF;
                border: none;
                border-radius: 4px;
                padding: 4px 10px;
                font-size: 11px;
                font-weight: 600;
            }
            QPushButton:hover {
                background-color: #2EA043;
            }
            QPushButton#closeBtn {
                background-color: rgba(255, 255, 255, 22);
                color: #C9D1D9;
                padding: 4px 7px;
            }
            QPushButton#closeBtn:hover {
                background-color: rgba(255, 85, 85, 160);
                color: #FFFFFF;
            }
            """
        )

        outer = QHBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(self.container)

        row = QHBoxLayout(self.container)
        row.setContentsMargins(8, 6, 8, 6)
        row.setSpacing(6)

        self.input_edit = QLineEdit()
        self.input_edit.returnPressed.connect(self._on_submit)
        row.addWidget(self.input_edit, stretch=1)

        self.btn_send = QPushButton()
        self.btn_send.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_send.clicked.connect(self._on_submit)
        row.addWidget(self.btn_send)

        self.btn_close = QPushButton("×")
        self.btn_close.setObjectName("closeBtn")
        self.btn_close.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_close.clicked.connect(self.hide)
        row.addWidget(self.btn_close)

        self.retranslate_ui(self._language)

    def retranslate_ui(self, language: str) -> None:
        self._language = language
        self.input_edit.setPlaceholderText(tr(language, "followup_placeholder"))
        self.btn_send.setText(tr(language, "followup_send"))

    def open_anchored(self, anchor_global_bottom_left: QPoint, width: int) -> None:
        w = max(320, width)
        self.setGeometry(anchor_global_bottom_left.x(), anchor_global_bottom_left.y() + 4, w, 40)
        self.show()
        self.raise_()
        self.activateWindow()
        self.input_edit.setFocus(Qt.FocusReason.PopupFocusReason)
        self.input_edit.selectAll()

    def _on_submit(self) -> None:
        text = self.input_edit.text().strip()
        if not text:
            return
        self.input_edit.clear()
        self.hide()
        self.submitted.emit(text)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self.hide()
            event.accept()
            return
        super().keyPressEvent(event)

"""Themed, compact progress dialog for in-app update downloads."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QToolButton,
    QVBoxLayout,
)

from .branding import APP_DISPLAY_NAME


class UpdateDownloadDialog(QDialog):
    """Frameless update progress window styled with the active app theme."""

    cancelRequested = Signal()

    def __init__(self, version: str, parent=None) -> None:  # noqa: ANN001
        super().__init__(parent)
        self.setObjectName("UpdateDownloadDialog")
        self.setWindowTitle("Téléchargement de la mise à jour")
        self.setWindowFlags(Qt.Dialog | Qt.FramelessWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setWindowModality(Qt.WindowModal)
        self.setFixedWidth(440)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(1, 1, 1, 1)
        outer.setSpacing(0)

        self.panel = QFrame(self)
        self.panel.setObjectName("UpdateProgressPanel")
        panel_layout = QVBoxLayout(self.panel)
        panel_layout.setContentsMargins(20, 16, 20, 18)
        panel_layout.setSpacing(10)
        outer.addWidget(self.panel)

        heading_row = QHBoxLayout()
        heading_row.setContentsMargins(0, 0, 0, 0)
        heading_row.setSpacing(10)
        self.title_label = QLabel("Téléchargement de la mise à jour", self.panel)
        self.title_label.setObjectName("UpdateProgressTitle")
        heading_row.addWidget(self.title_label, 1)

        self.close_button = QToolButton(self.panel)
        self.close_button.setObjectName("UpdateDialogCloseButton")
        self.close_button.setText("×")
        self.close_button.setToolTip("Annuler le téléchargement")
        self.close_button.setAccessibleName("Annuler le téléchargement")
        self.close_button.setFixedSize(28, 28)
        self.close_button.clicked.connect(self._request_cancel)
        heading_row.addWidget(self.close_button, 0, Qt.AlignTop)
        panel_layout.addLayout(heading_row)

        self.description_label = QLabel(
            f"Version {version}  ·  {APP_DISPLAY_NAME}", self.panel,
        )
        self.description_label.setObjectName("UpdateProgressDescription")
        panel_layout.addWidget(self.description_label)

        self.progress_bar = QProgressBar(self.panel)
        self.progress_bar.setObjectName("UpdateDownloadProgress")
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.setTextVisible(True)
        self.progress_bar.setFormat("%p%")
        self.progress_bar.setMinimumSize(150, 18)
        self.progress_bar.setAccessibleName(
            "Progression du téléchargement de la mise à jour",
        )
        self.progress_bar.setProperty("progressLabelOnChunk", False)
        self.progress_bar.valueChanged.connect(self._update_progress_contrast)
        panel_layout.addWidget(self.progress_bar)

        self.status_label = QLabel(
            "Le fichier sera vérifié avant l’installation.", self.panel,
        )
        self.status_label.setObjectName("UpdateProgressStatus")
        self.status_label.setWordWrap(True)
        panel_layout.addWidget(self.status_label)

        button_row = QHBoxLayout()
        button_row.addStretch(1)
        self.cancel_button = QPushButton("Annuler", self.panel)
        self.cancel_button.setObjectName("UpdateCancelButton")
        self.cancel_button.setMinimumWidth(96)
        self.cancel_button.setMinimumHeight(34)
        self.cancel_button.clicked.connect(self._request_cancel)
        button_row.addWidget(self.cancel_button)
        panel_layout.addLayout(button_row)
        self.adjustSize()

    def setValue(self, value: int) -> None:  # noqa: N802 - Qt-compatible API
        """Update progress, then show activity while final verification completes."""
        percent = max(0, min(100, int(value)))
        self.progress_bar.setValue(percent)
        if percent >= 99 and percent < 100:
            self.status_label.setText("Vérification et finalisation du téléchargement…")
            self.progress_bar.setAccessibleName("Finalisation de la mise à jour")
        elif percent == 100:
            self.status_label.setText("Téléchargement terminé et vérifié.")

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802 - Qt naming
        """Treat Escape like Cancel without hiding an active download."""
        if event.key() == Qt.Key_Escape:
            self._request_cancel()
            event.accept()
            return
        super().keyPressEvent(event)

    def _update_progress_contrast(self, value: int) -> None:
        on_filled_chunk = value >= 65
        if self.progress_bar.property("progressLabelOnChunk") == on_filled_chunk:
            return
        self.progress_bar.setProperty("progressLabelOnChunk", on_filled_chunk)
        style = self.progress_bar.style()
        style.unpolish(self.progress_bar)
        style.polish(self.progress_bar)
        self.progress_bar.update()

    def _request_cancel(self) -> None:
        if not self.cancel_button.isEnabled():
            return
        self.cancel_button.setEnabled(False)
        self.cancel_button.setText("Annulation…")
        self.close_button.setEnabled(False)
        self.status_label.setText("Annulation du téléchargement en cours…")
        self.cancelRequested.emit()

    def showEvent(self, event) -> None:  # noqa: ANN001
        super().showEvent(event)
        parent = self.parentWidget()
        if parent is not None and parent.isVisible():
            self.move(parent.frameGeometry().center() - self.rect().center())

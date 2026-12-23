from __future__ import annotations

import os
from unittest.mock import patch

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPoint, QRect, Qt  # noqa: E402
from PySide6.QtWidgets import QApplication, QMainWindow  # noqa: E402

from cove_video_editor import theme  # noqa: E402
from cove_video_editor.app import MainWindow  # noqa: E402
from cove_video_editor.titlebar import TitleBar  # noqa: E402
from cove_video_editor.update_dialog import UpdateDownloadDialog  # noqa: E402


@pytest.fixture(scope="module")
def qt_app():
    return QApplication.instance() or QApplication([])


def test_titlebar_theme_segments_fit_both_french_labels(qt_app):
    original_mode = theme.current_theme_mode()
    theme.apply_theme(qt_app, theme.LIGHT_THEME)
    window = QMainWindow()
    bar = TitleBar(window, title="Boitier Video Tool", version="2.6.1")
    window.setMenuWidget(bar)
    window.resize(900, 480)
    window.show()
    qt_app.processEvents()
    try:
        assert bar.theme_switch.width() >= 132
        for button in (bar.light_theme_btn, bar.dark_theme_btn):
            text_width = button.fontMetrics().horizontalAdvance(button.text())
            assert button.width() >= text_width + 4
    finally:
        window.close()
        window.deleteLater()
        qt_app.processEvents()
        theme.apply_theme(qt_app, original_mode)


def test_update_progress_dialog_uses_a_frameless_themed_card(qt_app):
    dialog = UpdateDownloadDialog("2.6.2")
    try:
        assert dialog.objectName() == "UpdateDownloadDialog"
        assert dialog.windowFlags() & Qt.FramelessWindowHint
        assert dialog.progress_bar.objectName() == "UpdateDownloadProgress"
        assert dialog.progress_bar.format() == "%p%"
        qss = theme.build_qss()
        assert "QFrame#UpdateProgressPanel" in qss
        assert "border-radius: 14px;" in qss
        assert "QProgressBar#UpdateDownloadProgress::chunk" in qss
        assert "color: #ffffff;" in qss
        assert "text-align: right;" in qss
        assert "text-align: center;" in qss

        dialog.setValue(64)
        assert dialog.progress_bar.property("progressLabelOnChunk") is False
        dialog.setValue(65)
        assert dialog.progress_bar.property("progressLabelOnChunk") is True
        dialog.setValue(99)
        assert dialog.progress_bar.maximum() == 100
        assert dialog.progress_bar.isTextVisible()
        assert dialog.status_label.text() == (
            "Vérification et finalisation du téléchargement…"
        )
        dialog.setValue(100)
        assert dialog.progress_bar.value() == 100
        assert dialog.status_label.text() == "Téléchargement terminé et vérifié."

        cancelled: list[bool] = []
        dialog.cancelRequested.connect(lambda: cancelled.append(True))
        dialog.cancel_button.click()
        assert cancelled == [True]
        assert not dialog.cancel_button.isEnabled()
        assert dialog.status_label.text() == "Annulation du téléchargement en cours…"
    finally:
        dialog.close()
        dialog.deleteLater()


def test_export_eta_is_displayed_separately_from_percent(qt_app, tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))
    with patch.object(MainWindow, "_check_ffmpeg", lambda self: None), \
            patch.object(MainWindow, "_start_encoder_probe", lambda self: None):
        window = MainWindow()
    try:
        window._on_progress(42)
        window._on_eta(83)
        assert window.progress.format() == "%p%"
        assert window.export_eta.text() == "Temps restant 1:23"
        assert window.export_eta.minimumWidth() >= 142
        assert window.export_progress_row.isHidden()
        window.export_progress_row.show()
        assert not window.export_progress_row.isHidden()
        window._reset_after_export()
        assert not window.export_progress_row.isHidden()
    finally:
        window.close()
        window.deleteLater()
        qt_app.processEvents()


def test_export_controls_fit_and_live_progress_has_a_separate_action_row(
    qt_app, tmp_path, monkeypatch,
):
    original_mode = theme.current_theme_mode()
    theme.apply_theme(qt_app, theme.LIGHT_THEME)
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))
    with patch.object(MainWindow, "_check_ffmpeg", lambda self: None), \
            patch.object(MainWindow, "_start_encoder_probe", lambda self: None):
        window = MainWindow()
    window.resize(1100, 720)
    window.show()
    qt_app.processEvents()
    try:
        controls = (
            window.export_type_combo, window.format_combo,
            window.resolution_combo, window.encoder_combo,
        )
        rects = [
            QRect(combo.mapTo(window, QPoint(0, 0)), combo.size())
            for combo in controls
        ]
        for combo in controls:
            text_width = combo.fontMetrics().horizontalAdvance(combo.currentText())
            assert combo.width() >= text_width + 40
        for index, rect in enumerate(rects):
            for other in rects[index + 1:]:
                assert not rect.intersects(other)

        assert window.export_actions_row.y() > window.export_controls_row.y()
        controls_bottom = window.export_controls_row.geometry().bottom()
        assert window.export_actions_row.y() >= controls_bottom
        window.export_progress_row.show()
        window.show_folder_btn.show()
        qt_app.processEvents()
        action_widgets = (
            window.export_progress_row, window.show_folder_btn,
            window.cancel_btn, window.details_btn, window.export_btn,
        )
        action_rects = [
            QRect(widget.mapTo(window, QPoint(0, 0)), widget.size())
            for widget in action_widgets
        ]
        for index, rect in enumerate(action_rects):
            for other in action_rects[index + 1:]:
                assert not rect.intersects(other)

        window._on_progress(100)
        assert window.progress.property("progressLabelOnChunk") is True
    finally:
        window.close()
        window.deleteLater()
        qt_app.processEvents()
        theme.apply_theme(qt_app, original_mode)

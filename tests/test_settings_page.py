from __future__ import annotations

import os
from types import SimpleNamespace
from unittest.mock import patch

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QMainWindow  # noqa: E402

from cove_video_editor.app import MainWindow  # noqa: E402
from cove_video_editor.settings_page import SettingsPage  # noqa: E402
from cove_video_editor.titlebar import TitleBar  # noqa: E402


@pytest.fixture(scope="module")
def qt_app():
    return QApplication.instance() or QApplication([])


def test_settings_categories_start_on_appearance_and_switch(qt_app):
    page = SettingsPage(version="2.6.0", update_mode="portable")

    assert page.current_section == "appearance"
    assert set(page._nav_buttons) == {"appearance", "updates", "about"}

    page._nav_buttons["updates"].click()
    assert page.current_section == "updates"
    assert page.page_description.text() == page._SECTION_DESCRIPTIONS["updates"]

    page.select_section("about")
    assert page.current_section == "about"

    with pytest.raises(KeyError, match="unknown settings section"):
        page.select_section("missing")

    page.deleteLater()


def test_settings_actions_emit_and_update_availability_matches_distribution(qt_app):
    portable = SettingsPage(version="2.6.0", update_mode="portable")
    events: list[str] = []
    portable.backRequested.connect(lambda: events.append("back"))
    portable.updateCheckRequested.connect(lambda: events.append("updates"))

    assert portable.update_check_button.isEnabled()
    portable.update_check_button.click()
    portable.back_button.click()
    assert events == ["updates", "back"]

    development = SettingsPage(version="2.6.0", update_mode="development")
    assert not development.update_check_button.isEnabled()

    portable.deleteLater()
    development.deleteLater()


def test_titlebar_settings_button_emits_request(qt_app):
    window = QMainWindow()
    titlebar = TitleBar(window, title="BOITIER VIDEO TOOL", version="2.6.0")
    requests: list[bool] = []
    titlebar.settingsRequested.connect(lambda: requests.append(True))

    titlebar.settings_btn.click()

    assert requests == [True]
    titlebar.deleteLater()
    window.deleteLater()


def test_main_window_titlebar_opens_settings_and_back_restores_editor(qt_app, tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))
    with patch.object(MainWindow, "_check_ffmpeg", lambda self: None), \
            patch.object(MainWindow, "_start_encoder_probe", lambda self: None):
        window = MainWindow()
    try:
        assert window.content_stack.currentWidget() is window.editor_page
        window.titlebar.settings_btn.click()
        assert window.content_stack.currentWidget() is window.settings_page
        assert window.settings_page.current_section == "appearance"
        window.settings_page.back_button.click()
        assert window.content_stack.currentWidget() is window.editor_page
    finally:
        window.close()
        window.deleteLater()
        qt_app.processEvents()


def test_main_window_settings_navigation_keeps_the_editor_page_mounted():
    class _Stack:
        current = None

        def setCurrentWidget(self, widget):
            self.current = widget

    class _Status:
        message = None

        def showMessage(self, message, *_args):
            self.message = message

    editor = object()
    settings = object()
    host = SimpleNamespace(
        content_stack=_Stack(), editor_page=editor, settings_page=settings,
        status=_Status(),
    )

    MainWindow._show_settings_page(host)
    assert host.content_stack.current is settings
    assert host.status.message == "Paramètres de BOITIER VIDEO TOOL."

    MainWindow._show_editor_page(host)
    assert host.content_stack.current is editor
    assert host.status.message == "Retour à l’éditeur."

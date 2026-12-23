from __future__ import annotations

import os
from types import SimpleNamespace
from unittest.mock import patch

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QLabel, QMainWindow  # noqa: E402

from cove_video_editor import theme  # noqa: E402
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


def test_appearance_selector_offers_light_and_dark_and_reports_loaded_font(qt_app):
    theme.set_theme_mode(theme.LIGHT_THEME)
    page = SettingsPage(version="2.6.0", update_mode="portable")
    events: list[str] = []
    page.appearanceChanged.connect(events.append)

    assert page.theme_selector.count() == 2
    assert page.theme_selector.itemText(0) == "Clair"
    assert page.theme_selector.itemData(0) == theme.LIGHT_THEME
    assert page.theme_selector.itemText(1) == "Sombre"
    assert page.theme_selector.itemData(1) == theme.DARK_THEME
    assert page.theme_selector.currentData() == theme.LIGHT_THEME
    displayed_values = [label.text() for label in page.findChildren(QLabel)
                        if label.objectName() == "SettingsValue"]
    assert "Nunito" in displayed_values

    page.theme_selector.setCurrentIndex(page.theme_selector.findData(theme.DARK_THEME))
    assert events == [theme.DARK_THEME]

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


def test_main_window_theme_switch_applies_to_existing_widgets_and_saves(qt_app, tmp_path, monkeypatch):
    original_mode = theme.current_theme_mode()
    theme.set_theme_mode(theme.LIGHT_THEME)
    saved: list[str] = []
    monkeypatch.setattr(theme, "save_theme_preference", saved.append)
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))
    with patch.object(MainWindow, "_check_ffmpeg", lambda self: None), \
            patch.object(MainWindow, "_start_encoder_probe", lambda self: None):
        window = MainWindow()
    try:
        selector = window.settings_page.theme_selector
        selector.setCurrentIndex(selector.findData(theme.DARK_THEME))
        assert theme.current_theme_mode() == theme.DARK_THEME
        assert theme.BG_2 == "#0e1518"
        assert "#0e1518" in qt_app.styleSheet()
        assert saved == [theme.DARK_THEME]

        selector.setCurrentIndex(selector.findData(theme.LIGHT_THEME))
        assert theme.current_theme_mode() == theme.LIGHT_THEME
        assert theme.BG_2 == "#f7f9fa"
        assert "#f7f9fa" in qt_app.styleSheet()
        assert saved == [theme.DARK_THEME, theme.LIGHT_THEME]
    finally:
        window.close()
        window.deleteLater()
        qt_app.processEvents()
        theme.apply_theme(qt_app, original_mode)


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

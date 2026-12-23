from __future__ import annotations

import os
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QSettings  # noqa: E402
from PySide6.QtGui import QFontDatabase, QPalette  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from cove_video_editor import theme  # noqa: E402


ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def qt_app():
    return QApplication.instance() or QApplication([])


def test_theme_preference_defaults_to_light_and_round_trips(tmp_path):
    settings = QSettings(str(tmp_path / "appearance.ini"), QSettings.IniFormat)

    assert theme.load_theme_preference(settings) == theme.LIGHT_THEME
    assert theme.save_theme_preference("Sombre", settings) == theme.DARK_THEME
    assert theme.load_theme_preference(settings) == theme.DARK_THEME

    settings.setValue(theme.THEME_SETTINGS_KEY, "an-unknown-theme")
    assert theme.load_theme_preference(settings) == theme.LIGHT_THEME


def test_light_and_dark_palettes_restyle_the_application(qt_app):
    original_mode = theme.current_theme_mode()
    try:
        assert theme.apply_theme(qt_app, theme.LIGHT_THEME) == theme.LIGHT_THEME
        assert qt_app.palette().color(QPalette.Window).name() == "#f7f9fa"
        assert qt_app.font().family() == theme.resolve_fonts()[0]
        light_qss = qt_app.styleSheet()
        assert "#f7f9fa" in light_qss
        assert "#111827" in light_qss
        assert theme.TEXT_2 == "#263238"
        assert theme.TEXT_3 == "#3f4b57"
        assert theme.C_AUDIO_WAVE.name() == "#185b9a"
        assert theme.ACCENT == theme.CROP_ACCENT == "#5fb4ff"
        assert theme.ACCENT_INK == "#111827"
        assert theme.PROGRESS_FILL == "#185b9a"
        assert theme.PROGRESS_TEXT_ON_FILL == "#ffffff"
        assert theme.IMAGE_ACCENT == "#6d28d9"
        assert theme.CROP_MATTE == "#000000"
        assert theme.PREVIEW_BG == "#161e25"
        assert theme.PREVIEW_BG != "#000000"
        assert theme.normalize_theme_mode("light") == theme.LIGHT_THEME
        assert theme.normalize_theme_mode("dark") == theme.DARK_THEME

        assert theme.apply_theme(qt_app, theme.DARK_THEME) == theme.DARK_THEME
        assert qt_app.palette().color(QPalette.Window).name() == "#242e38"
        dark_qss = qt_app.styleSheet()
        assert "#242e38" in dark_qss
        assert "#edf2f5" in dark_qss
        assert theme.C_BG.name() == "#202a34"
        assert theme.C_BG.name() != "#000000"
        assert theme.C_AUDIO_WAVE.name() == "#5fb4ff"
        assert theme.ACCENT == theme.CROP_ACCENT == "#5fb4ff"
        assert theme.IMAGE_ACCENT == "#c5a2ff"
    finally:
        theme.apply_theme(qt_app, original_mode)


def test_nunito_font_is_bundled_licensed_and_loaded_by_qt(qt_app):
    font_path = ROOT / "src/cove_video_editor/assets/fonts/Nunito.ttf"
    license_path = ROOT / "src/cove_video_editor/assets/fonts/OFL.txt"
    assert font_path.is_file()
    assert license_path.is_file()
    assert "SIL OPEN FONT LICENSE" in license_path.read_text(encoding="utf-8")

    assert theme.ensure_nunito_font_loaded()
    assert theme._NUNITO_FONT_ID >= 0
    families = QFontDatabase.applicationFontFamilies(theme._NUNITO_FONT_ID)
    assert any(family.casefold().startswith("nunito") for family in families)
    assert theme.resolve_fonts()[0].casefold().startswith("nunito")


def test_nunito_ui_keeps_monospace_and_user_subtitle_font(qt_app):
    from cove_video_editor.app import SubtitleStyleDialog, available_subtitle_fonts
    from cove_video_editor.clip import SubtitleTrack

    original_mode = theme.current_theme_mode()
    dialog = None
    theme.set_theme_mode(theme.LIGHT_THEME)
    try:
        sans, mono = theme.resolve_fonts()
        assert sans.casefold().startswith("nunito")
        qss = theme.build_qss()
        assert f'font-family: "{sans}";' in qss
        for selector in ("QLineEdit#Timecode", "QTextEdit#ExportLog", "QStatusBar"):
            start = qss.index(f"{selector} {{")
            rule = qss[start:qss.index("}", start)]
            assert f'font-family: "{mono}";' in rule

        chosen_font = next(
            (family for family in available_subtitle_fonts()
             if family.casefold() != sans.casefold()),
            None,
        )
        if chosen_font is None:
            pytest.skip("No non-Nunito subtitle font is installed in this environment")
        subtitle = SubtitleTrack(path=Path("user-caption.srt"), font_family=chosen_font)
        dialog = SubtitleStyleDialog(subtitle)
        previews: list[dict] = []
        dialog.stylePreview.connect(previews.append)
        dialog.font_size.setValue(dialog.font_size.value() + 1)
        assert dialog.font_family.currentText() == chosen_font
        assert previews[-1]["font_family"] == chosen_font
        assert subtitle.font_family == chosen_font

        theme.set_theme_mode(theme.DARK_THEME)
        assert dialog.font_family.currentText() == chosen_font
        assert subtitle.font_family == chosen_font
    finally:
        if dialog is not None:
            dialog.close()
            dialog.deleteLater()
            qt_app.processEvents()
        theme.set_theme_mode(original_mode)


def test_all_distribution_builds_and_python_package_include_nunito():
    pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert "assets/fonts/*.ttf" in pyproject
    assert "assets/fonts/*.txt" in pyproject

    build_files = (
        "build.ps1",
        "scripts/build-release.sh",
        "scripts/build-windows-wine.sh",
    )
    for relative_path in build_files:
        source = (ROOT / relative_path).read_text(encoding="utf-8")
        normalized_source = source.replace("\\\\", "/").replace("\\", "/")
        assert "assets/fonts" in normalized_source, relative_path

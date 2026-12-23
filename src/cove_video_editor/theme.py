"""Boitier Video Tool appearance palette, fonts, and Qt stylesheet.

The light theme is the first-run default. Nunito is bundled and loaded as an
application font so its use does not depend on fonts installed by the user.
"""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QSettings
from PySide6.QtGui import QColor, QFont, QFontDatabase, QPalette
from PySide6.QtWidgets import QApplication


# ── Appearance preferences ────────────────────────────────────────────────
LIGHT_THEME = "light"
DARK_THEME = "dark"
DEFAULT_THEME = LIGHT_THEME
THEME_SETTINGS_KEY = "appearance/theme"
SETTINGS_ORG = "BOITIER"
SETTINGS_APP = "BOITIER VIDEO TOOL"


def normalize_theme_mode(value: object) -> str:
    """Return a supported theme id; missing or stale values use the light default."""
    raw = str(value or "").strip().casefold()
    return {
        "light": LIGHT_THEME,
        "clair": LIGHT_THEME,
        "dark": DARK_THEME,
        "sombre": DARK_THEME,
    }.get(raw, DEFAULT_THEME)


def load_theme_preference(settings: QSettings | None = None) -> str:
    """Read the saved theme, defaulting to Clair for a new installation."""
    store = settings if settings is not None else QSettings(SETTINGS_ORG, SETTINGS_APP)
    return normalize_theme_mode(store.value(THEME_SETTINGS_KEY, DEFAULT_THEME))


def save_theme_preference(
    mode: object, settings: QSettings | None = None,
) -> str:
    """Persist a normalized theme id and return the value that was stored."""
    normalized = normalize_theme_mode(mode)
    store = settings if settings is not None else QSettings(SETTINGS_ORG, SETTINGS_APP)
    store.setValue(THEME_SETTINGS_KEY, normalized)
    store.sync()
    return normalized


# Every color used by the global stylesheet and the custom-painted timeline,
# title bar, and clip-bin surfaces lives in these palettes. Keeping the
# semantic roles in one place prevents the light theme from retaining dark
# hard-coded fragments.
_COMMON_PALETTE = {
    "DANGER": "#f87171",
    "OK": "#4ade80",
    "WARN": "#fbbf24",
    # Selection/crop overlays sit on top of the actual video pixels, so their
    # contrast remains intentionally independent of the surrounding surface.
    "CROP_ACCENT": "#5fb4ff",
    "CROP_HANDLE_BORDER": "#0d1216",
    "CROP_PILL_BG": "#0d1216",
    "CROP_MATTE": "#000000",
    "PREVIEW_BG": "#161e25",
    "PREVIEW_OVERLAY_TEXT": "#f8fafc",
}
_DARK_PALETTE = {
    **_COMMON_PALETTE,
    # Soft-dark surfaces: blue-gray rather than near-black, with enough
    # separation between the canvas, panels and controls to keep the editor
    # legible during long sessions.
    "BG": "#202a34",
    "BG_2": "#242e38",
    "PANEL": "#2b3641",
    "PANEL_2": "#313d48",
    "PANEL_HI": "#3a4752",
    "BORDER": "#3b4854",
    "WINDOW_EDGE": "rgba(230, 238, 244, 0.20)",
    "BORDER_HI": "#53616d",
    "TEXT": "#edf2f5",
    "TEXT_2": "#bdc8d0",
    "TEXT_3": "#94a1ab",
    "ACCENT": "#5fb4ff",
    "ACCENT_2": "#85c6ff",
    "ACCENT_INK": "#102030",
    "ACCENT_TEXT": "#8ac8ff",
    "ACCENT_WASH": "rgba(95,180,255,0.14)",
    "PROGRESS_FILL": "#185b9a",
    "PROGRESS_TEXT_ON_FILL": "#ffffff",
    "TRACK_BG": "#202a34",
    "RULER_BG": "#27323d",
    "VIDEO_CLIP_A": "#354c58",
    "VIDEO_CLIP_B": "#304650",
    "VIDEO_CLIP_BD": "#4d86aa",
    "AUDIO_CLIP_A": "#304c63",
    "AUDIO_CLIP_B": "#294257",
    "AUDIO_CLIP_BD": "#4c7fa5",
    "AUDIO_WAVE": "#5fb4ff",
    "FIELD_BG": "#222d37",
    "BUTTON_BG": "#313d48",
    "BUTTON_PRESSED_BG": "#28333d",
    "BUTTON_DISABLED_BG": "#29343e",
    "PRIMARY_DISABLED_BG": "#34424e",
    "NAV_ACTIVE_BG": "#2b4053",
    "NAV_ACTIVE_BORDER": "#426b8c",
    "NAV_ACTIVE_HOVER_BG": "#324a60",
    "TRANSPORT_BG": "#29343e",
    "TRANSPORT_CLUSTER_BG": "#222d37",
    "EXPORT_LOG_BG": "#26313b",
    "EXPORT_LOG_TEXT_BG": "#202a34",
    "TOOL_CHECKED_BG": "#36434e",
    "CTRL_HOVER_BG": "#3a4752",
    "TIME_CODE_BG": "#202a34",
    "TIME_CODE_OVERLAY_BG": "rgba(18, 27, 35, 0.86)",
    "CHECKBOX_BG": "#222d37",
    "SLIDER_TRACK": "#46535f",
    "SCROLL_HANDLE": "#54616c",
    "SCROLL_HANDLE_HOVER": "#687681",
    "PROGRESS_BG": "#202a34",
    "STATUS_BG": "#202a34",
    "VERSION_PILL_BG": "#26313b",
    "DANGER_BORDER": "rgba(248,113,113,0.50)",
    "DANGER_BG": "rgba(248,113,113,0.12)",
    "ASSET_HOVER_BG": "#303c46",
    "ASSET_SELECTED_BG": "#2b455b",
    "TAB_BAR_BG": "#29343e",
    "TAB_SELECTED_BG": "#394650",
    "PLACEHOLDER_BG": "#222d37",
    "PLACEHOLDER_IMAGE_DETAIL": "#44515c",
    "IMAGE_ACCENT": "#c5a2ff",
}
_LIGHT_PALETTE = {
    **_COMMON_PALETTE,
    "BG": "#f1f5f6",
    "BG_2": "#f7f9fa",
    "PANEL": "#ffffff",
    "PANEL_2": "#edf3f4",
    "PANEL_HI": "#e3ecee",
    "BORDER": "#d4e0e3",
    "WINDOW_EDGE": "rgba(23, 39, 45, 0.22)",
    "BORDER_HI": "#b5c6ca",
    "TEXT": "#111827",
    "TEXT_2": "#263238",
    "TEXT_3": "#3f4b57",
    "ACCENT": "#5fb4ff",
    "ACCENT_2": "#83c6ff",
    "ACCENT_INK": "#111827",
    "ACCENT_TEXT": "#185b9a",
    "ACCENT_WASH": "rgba(95,180,255,0.14)",
    "PROGRESS_FILL": "#185b9a",
    "PROGRESS_TEXT_ON_FILL": "#ffffff",
    "DANGER": "#dc2626",
    "OK": "#15803d",
    "WARN": "#a16207",
    "TRACK_BG": "#e8eff1",
    "RULER_BG": "#eef3f4",
    "VIDEO_CLIP_A": "#dcedf8",
    "VIDEO_CLIP_B": "#cce4f5",
    "VIDEO_CLIP_BD": "#5d91b8",
    "AUDIO_CLIP_A": "#e1effb",
    "AUDIO_CLIP_B": "#d0e5f8",
    "AUDIO_CLIP_BD": "#6b9fc9",
    "AUDIO_WAVE": "#185b9a",
    "FIELD_BG": "#ffffff",
    "BUTTON_BG": "#edf3f4",
    "BUTTON_PRESSED_BG": "#dce8eb",
    "BUTTON_DISABLED_BG": "#f0f3f4",
    "PRIMARY_DISABLED_BG": "#dbeaf6",
    "NAV_ACTIVE_BG": "#e2f0fb",
    "NAV_ACTIVE_BORDER": "#b6d6ef",
    "NAV_ACTIVE_HOVER_BG": "#d5eafa",
    "TRANSPORT_BG": "#edf3f4",
    "TRANSPORT_CLUSTER_BG": "#ffffff",
    "EXPORT_LOG_BG": "#f0f4f5",
    "EXPORT_LOG_TEXT_BG": "#f8fafb",
    "TOOL_CHECKED_BG": "#e3ecee",
    "CTRL_HOVER_BG": "#e3ecee",
    "TIME_CODE_BG": "#f0f4f5",
    "TIME_CODE_OVERLAY_BG": "rgba(18, 31, 38, 0.82)",
    "CHECKBOX_BG": "#ffffff",
    "SLIDER_TRACK": "#d4e0e3",
    "SCROLL_HANDLE": "#c4d0d3",
    "SCROLL_HANDLE_HOVER": "#aebfc3",
    "PROGRESS_BG": "#eef3f4",
    "STATUS_BG": "#f1f5f6",
    "VERSION_PILL_BG": "#eaf0f2",
    "DANGER_BORDER": "rgba(220,38,38,0.36)",
    "DANGER_BG": "rgba(220,38,38,0.08)",
    "ASSET_HOVER_BG": "#eff5f6",
    "ASSET_SELECTED_BG": "#e2f0fb",
    "TAB_BAR_BG": "#edf3f4",
    "TAB_SELECTED_BG": "#deebf7",
    "PLACEHOLDER_BG": "#eef3f4",
    "PLACEHOLDER_IMAGE_DETAIL": "#dbe4e6",
    "IMAGE_ACCENT": "#6d28d9",
}
_THEME_PALETTES = {
    LIGHT_THEME: _LIGHT_PALETTE,
    DARK_THEME: _DARK_PALETTE,
}
_COLOR_ALIASES = {
    "C_BG": "BG",
    "C_BG_2": "BG_2",
    "C_PANEL": "PANEL",
    "C_PANEL_HI": "PANEL_HI",
    "C_BORDER": "BORDER",
    "C_BORDER_HI": "BORDER_HI",
    "C_TEXT": "TEXT",
    "C_TEXT_2": "TEXT_2",
    "C_TEXT_3": "TEXT_3",
    "C_ACCENT": "ACCENT",
    "C_ACCENT_2": "ACCENT_2",
    "C_ACCENT_TEXT": "ACCENT_TEXT",
    "C_WARN": "WARN",
    "C_DANGER": "DANGER",
    "C_OK": "OK",
    "C_TRACK_BG": "TRACK_BG",
    "C_RULER_BG": "RULER_BG",
    "C_VIDEO_CLIP_A": "VIDEO_CLIP_A",
    "C_VIDEO_CLIP_B": "VIDEO_CLIP_B",
    "C_VIDEO_CLIP_BD": "VIDEO_CLIP_BD",
    "C_AUDIO_CLIP_A": "AUDIO_CLIP_A",
    "C_AUDIO_CLIP_B": "AUDIO_CLIP_B",
    "C_AUDIO_CLIP_BD": "AUDIO_CLIP_BD",
    "C_AUDIO_WAVE": "AUDIO_WAVE",
}
_CURRENT_THEME = DEFAULT_THEME


def current_theme_mode() -> str:
    return _CURRENT_THEME


def set_theme_mode(mode: object) -> str:
    """Install the named palette in the module's public color constants."""
    global _CURRENT_THEME
    normalized = normalize_theme_mode(mode)
    globals().update(_THEME_PALETTES[normalized])
    _CURRENT_THEME = normalized
    for alias, source in _COLOR_ALIASES.items():
        globals()[alias] = QColor(globals()[source])
    return normalized


set_theme_mode(DEFAULT_THEME)


# ── Fonts ──────────────────────────────────────────────────────────────────
SANS_FAMILY = "Nunito"
MONO_FAMILY = "JetBrains Mono"
_FONT_DIR = Path(__file__).resolve().parent / "assets" / "fonts"
_NUNITO_FONT_PATH = _FONT_DIR / "Nunito.ttf"
_NUNITO_FONT_ID = -1
_NUNITO_FONT_ATTEMPTED = False
_NUNITO_FONT_FAMILY = SANS_FAMILY


def ensure_nunito_font_loaded() -> bool:
    """Load the bundled Nunito variable font into Qt's application font set."""
    global _NUNITO_FONT_ID, _NUNITO_FONT_ATTEMPTED, _NUNITO_FONT_FAMILY
    if QApplication.instance() is None:
        return False
    if _NUNITO_FONT_ID >= 0:
        return _NUNITO_FONT_FAMILY.casefold().startswith("nunito")
    if _NUNITO_FONT_ATTEMPTED:
        return _NUNITO_FONT_FAMILY in QFontDatabase.families()
    _NUNITO_FONT_ATTEMPTED = True
    if not _NUNITO_FONT_PATH.is_file():
        return _NUNITO_FONT_FAMILY in QFontDatabase.families()
    _NUNITO_FONT_ID = QFontDatabase.addApplicationFont(str(_NUNITO_FONT_PATH))
    if _NUNITO_FONT_ID < 0:
        return _NUNITO_FONT_FAMILY in QFontDatabase.families()
    families = QFontDatabase.applicationFontFamilies(_NUNITO_FONT_ID)
    match = next((name for name in families if name.casefold() == "nunito"), None)
    if match is not None:
        _NUNITO_FONT_FAMILY = match
        return True
    if families:
        # Use Qt's reported family name rather than showing a misleading
        # "Nunito" label if the bundled font metadata changes upstream.
        _NUNITO_FONT_FAMILY = families[0]
        return _NUNITO_FONT_FAMILY.casefold().startswith("nunito")
    return False


def _first_available(candidates: list[str], fallback: str) -> str:
    available = set(QFontDatabase.families())
    for candidate in candidates:
        if candidate in available:
            return candidate
    return fallback


def resolve_fonts() -> tuple[str, str]:
    """Return the actually available Nunito-first interface and mono families."""
    ensure_nunito_font_loaded()
    sans = _first_available(
        [_NUNITO_FONT_FAMILY, "Inter", "Inter Display", "Cantarell", "Roboto"],
        "Sans Serif",
    )
    mono = _first_available(
        [MONO_FAMILY, "JetBrainsMono Nerd Font", "DejaVu Sans Mono", "Liberation Mono"],
        "Monospace",
    )
    return sans, mono


# ── QSS ────────────────────────────────────────────────────────────────────
def build_qss() -> str:
    sans, mono = resolve_fonts()
    return f"""
* {{
    outline: 0;
}}
QWidget {{
    color: {TEXT};
    font-family: "{sans}";
    font-size: 13px;
    selection-background-color: {ACCENT};
    selection-color: {ACCENT_INK};
}}
QLabel {{
    background: transparent;
}}
QMainWindow, QDialog, QWidget#CentralRoot, QWidget#CoveBody,
QWidget#SettingsPage, QWidget#SettingsMain {{
    background-color: {BG_2};
}}
QMainWindow {{
    border: 1px solid {WINDOW_EDGE};
}}
QDialog#UpdateDownloadDialog {{
    background: transparent;
    border: none;
}}
QFrame#UpdateProgressPanel {{
    background: {PANEL};
    border: 1px solid {BORDER_HI};
    border-radius: 14px;
}}
QLabel#UpdateProgressTitle {{
    background: transparent;
    color: {TEXT};
    font-size: 16px;
    font-weight: 700;
}}
QLabel#UpdateProgressDescription {{
    background: transparent;
    color: {TEXT_2};
    font-size: 12px;
}}
QLabel#UpdateProgressStatus {{
    background: transparent;
    color: {TEXT_3};
    font-size: 11px;
}}
QToolButton#UpdateDialogCloseButton {{
    background: transparent;
    color: {TEXT_3};
    border: 1px solid transparent;
    border-radius: 7px;
    font-size: 20px;
    font-weight: 500;
}}
QToolButton#UpdateDialogCloseButton:hover {{
    background: {PANEL_HI};
    color: {TEXT};
    border-color: {BORDER};
}}
QPushButton#UpdateCancelButton {{
    background: {BUTTON_BG};
    color: {TEXT};
    border: 1px solid {BORDER_HI};
    border-radius: 8px;
    padding: 6px 14px;
    font-weight: 600;
}}
QPushButton#UpdateCancelButton:hover {{
    background: {PANEL_HI};
    border-color: {ACCENT_2};
}}
QPushButton#UpdateCancelButton:disabled {{
    color: {TEXT_3};
    background: {BUTTON_DISABLED_BG};
    border-color: {BORDER};
}}
#CovePanel {{
    background: {PANEL};
    border: 1px solid {BORDER};
    border-radius: 12px;
}}
#CovePanelFlat {{
    background: {PANEL};
    border: 1px solid {BORDER};
    border-radius: 10px;
}}

/* ── Settings page ────────────────────────────────────────────────── */
QWidget#SettingsPage, QWidget#SettingsMain {{
    background: {BG_2};
}}
QFrame#SettingsSidebar {{
    background: {BG};
    border-right: 1px solid {BORDER};
}}
QLabel#SettingsSidebarTitle, QLabel#SettingsEyebrow {{
    background: transparent;
    color: {TEXT_3};
    font-size: 10px;
    font-weight: 700;
    letter-spacing: 1px;
}}
QLabel#SettingsSidebarHint, QLabel#SettingsSidebarVersion {{
    background: transparent;
    color: {TEXT_3};
    font-size: 11px;
}}
QLabel#SettingsPageTitle {{
    background: transparent;
    color: {TEXT};
    font-size: 25px;
    font-weight: 600;
}}
QLabel#SettingsPageDescription {{
    background: transparent;
    color: {TEXT_2};
    font-size: 13px;
}}
QToolButton#SettingsNavButton {{
    background: transparent;
    color: {TEXT_2};
    border: 1px solid transparent;
    border-radius: 8px;
    padding: 8px 10px;
    text-align: left;
}}
QToolButton#SettingsNavButton:hover {{
    background: {PANEL_HI};
    color: {TEXT};
}}
QToolButton#SettingsNavButton:checked {{
    background: {NAV_ACTIVE_BG};
    color: {ACCENT_TEXT};
    border-color: {NAV_ACTIVE_BORDER};
    font-weight: 600;
}}
QToolButton#SettingsNavButton:checked:hover {{
    background: {NAV_ACTIVE_HOVER_BG};
}}
QPushButton#SettingsBackButton {{
    background: transparent;
    color: {TEXT_2};
    border: 1px solid {BORDER};
    padding: 8px 10px;
    text-align: left;
}}
QPushButton#SettingsBackButton:hover {{
    background: {PANEL_HI};
    color: {TEXT};
}}
QFrame#SettingsCard {{
    background: {PANEL};
    border: 1px solid {BORDER};
    border-radius: 12px;
}}
QLabel#SettingsCardTitle {{
    background: transparent;
    color: {TEXT};
    font-size: 15px;
    font-weight: 600;
}}
QLabel#SettingsCardDescription, QLabel#SettingsRowDescription {{
    background: transparent;
    color: {TEXT_2};
    font-size: 12px;
}}
QLabel#SettingsRowTitle {{
    background: transparent;
    color: {TEXT};
    font-size: 13px;
    font-weight: 500;
}}
QFrame#SettingsCardDivider {{
    color: {BORDER};
    border: none;
    border-top: 1px solid {BORDER};
    max-height: 1px;
}}
QLabel#SettingsValue {{
    background: {PANEL_2};
    color: {TEXT_2};
    border: 1px solid {BORDER};
    border-radius: 7px;
    padding: 5px 9px;
}}
QLabel#SettingsNote {{
    background: {BG_2};
    color: {TEXT_3};
    border: 1px solid {BORDER};
    border-radius: 7px;
    padding: 9px 11px;
    font-size: 11px;
}}
QScrollArea#SettingsScrollArea, QWidget#SettingsScrollContent,
QWidget#SettingsPreferenceRow, QStackedWidget#SettingsSectionStack {{
    background: transparent;
    border: none;
}}
QPushButton#SettingsActionButton {{
    background: {PANEL_2};
    color: {TEXT};
    border: 1px solid {BORDER_HI};
    border-radius: 7px;
    padding: 8px 14px;
    font-weight: 600;
}}
QPushButton#SettingsActionButton:hover {{
    background: {PANEL_HI};
    border-color: {ACCENT_2};
}}
QPushButton#SettingsActionButton:disabled {{
    background: {BG};
    color: {TEXT_3};
    border-color: {BORDER};
}}
QWidget#ThemeSwitch {{
    background: {PANEL_2};
    border: 1px solid {BORDER};
    border-radius: 7px;
}}
QToolButton#ThemeOption {{
    background: transparent;
    color: {TEXT_2};
    border: 1px solid transparent;
    border-radius: 5px;
    padding: 2px 7px;
    font-size: 11px;
    font-weight: 500;
}}
QToolButton#ThemeOption:hover {{
    background: {PANEL_HI};
    color: {TEXT};
}}
QToolButton#ThemeOption:checked {{
    background: {PANEL};
    color: {ACCENT_TEXT};
    border-color: {BORDER_HI};
    font-weight: 700;
}}
QToolButton#VolumeButton:checked {{
    background: {TOOL_CHECKED_BG};
    color: {ACCENT_TEXT};
}}

QFrame#PreviewStage {{
    background: {PREVIEW_BG};
    border: 1px solid {BORDER};
    border-radius: 0px;
}}
QFrame#PreviewSeekBar {{
    background: {TRANSPORT_BG};
    border: none;
}}
QLabel#PreviewTimecode {{
    background: {TIME_CODE_OVERLAY_BG};
    color: {PREVIEW_OVERLAY_TEXT};
    border: 1px solid {BORDER_HI};
    border-radius: 5px;
    padding: 3px 7px;
    font-family: "{mono}";
    font-size: 10px;
    font-weight: 500;
}}
QSlider#PreviewSeekSlider {{
    background: transparent;
    min-height: 16px;
}}
QSlider#PreviewSeekSlider::groove:horizontal {{
    height: 4px;
    background: {SLIDER_TRACK};
    border-radius: 2px;
}}
QSlider#PreviewSeekSlider::sub-page:horizontal {{
    background: {ACCENT};
    border-radius: 2px;
}}
QSlider#PreviewSeekSlider::handle:horizontal {{
    background: {ACCENT};
    border: 2px solid {PANEL};
    width: 11px;
    height: 11px;
    margin: -5px 0;
    border-radius: 7px;
}}
QFrame#TransportBar, QFrame#EditorToolsBar, QFrame#ExportBar, QFrame#ZoomBar {{
    background: {TRANSPORT_BG};
    border: 1px solid {BORDER};
    border-radius: 10px;
}}
QWidget#TimelineZoomGutter {{
    background: {TRANSPORT_BG};
}}
QPushButton#AddMediaButton {{
    background: {ACCENT_WASH};
    color: {ACCENT_TEXT};
    border: 1px solid {ACCENT};
    border-radius: 6px;
    padding: 6px 10px;
    font-weight: 600;
}}
QPushButton#AddMediaButton:hover {{
    background: {ACCENT};
    color: {ACCENT_INK};
}}
QFrame#TransportCluster {{
    background: {TRANSPORT_CLUSTER_BG};
    border: 1px solid {BORDER};
    border-radius: 8px;
}}
QFrame#ThemeDivider {{
    background: {BORDER};
}}

/* ── Clip-bin tabs and icon grids ─────────────────────────────────── */
QListWidget#ClipAssetList {{
    background: {PANEL};
    border: none;
    color: {TEXT};
    padding: 6px;
}}
QListWidget#ClipAssetList::item {{
    padding: 4px;
    border-radius: 6px;
    color: {TEXT};
}}
QListWidget#ClipAssetList::item:hover {{
    background: {ASSET_HOVER_BG};
    color: {TEXT};
}}
QListWidget#ClipAssetList::item:selected {{
    background: {ASSET_SELECTED_BG};
    border: 1px solid {ACCENT};
    color: {TEXT};
}}
QTabWidget#ClipBinTabs::pane {{
    border: none;
    background: {PANEL};
    border-top: 1px solid {BORDER};
}}
QTabBar#ClipBinTabBar {{
    qproperty-drawBase: 0;
    background: {TAB_BAR_BG};
    border-top-left-radius: 12px;
    border-top-right-radius: 12px;
}}
QTabBar#ClipBinTabBar::tab {{
    background: transparent;
    color: {TEXT_3};
    padding: 6px 8px;
    margin: 4px 2px;
    border-radius: 6px;
    font-size: 12px;
    font-weight: 500;
    min-width: 0;
}}
QTabBar#ClipBinTabBar::tab:hover {{
    color: {TEXT_2};
}}
QTabBar#ClipBinTabBar::tab:selected {{
    background: transparent;
    color: {TEXT};
    border-bottom: 2px solid {ACCENT};
    border-radius: 0;
    font-weight: 600;
}}
QLabel#ClipBinSubsHint, QLabel#SubtitleDialogHint {{
    background: transparent;
    color: {TEXT_3};
    font-size: 11px;
}}
QLabel#SubtitleDialogBlurb {{
    background: transparent;
    color: {TEXT};
}}

/* ── Buttons ───────────────────────────────────────────────────────── */
QPushButton {{
    background: {BUTTON_BG};
    color: {TEXT};
    border: 1px solid {BORDER};
    border-radius: 6px;
    padding: 6px 12px;
    font-weight: 500;
}}
QPushButton:hover {{
    background: {PANEL_HI};
    border-color: {BORDER_HI};
}}
QPushButton:pressed {{
    background: {BUTTON_PRESSED_BG};
}}
QPushButton:disabled {{
    color: {TEXT_3};
    background: {BUTTON_DISABLED_BG};
    border-color: {BORDER};
}}

QPushButton#PrimaryButton {{
    background: {ACCENT};
    color: {ACCENT_INK};
    border: 1px solid {ACCENT};
    font-weight: 600;
    padding: 9px 20px;
    border-radius: 8px;
}}
QPushButton#PrimaryButton:hover {{
    background: {ACCENT_2};
    border-color: {ACCENT_2};
}}
QPushButton#PrimaryButton:disabled {{
    background: {PRIMARY_DISABLED_BG};
    color: {TEXT_3};
    border-color: {BORDER};
}}

QPushButton#DangerButton {{
    background: transparent;
    color: {DANGER};
    border: 1px solid {DANGER_BORDER};
}}
QPushButton#DangerButton:hover {{
    background: {DANGER_BG};
    border-color: {DANGER};
}}

QPushButton#GhostButton {{
    background: transparent;
    border: 1px dashed {BORDER_HI};
    color: {TEXT_2};
}}
QPushButton#GhostButton:hover {{
    color: {TEXT};
    border-color: {ACCENT};
}}

QPushButton#FlatButton {{
    background: transparent;
    color: {TEXT_2};
    border: none;
    padding: 3px 8px;
    font-size: 11px;
}}
QPushButton#FlatButton:hover {{
    color: {TEXT};
    background: {PANEL_HI};
    border-radius: 4px;
}}
QPushButton#FlatButton:checked {{
    color: {ACCENT_TEXT};
}}

QFrame#ExportLogPanel {{
    background: {EXPORT_LOG_BG};
    border: 1px solid {BORDER};
    border-top: none;
    border-radius: 0 0 8px 8px;
}}
QTextEdit#ExportLog {{
    background: {EXPORT_LOG_TEXT_BG};
    color: {TEXT_2};
    border: none;
    border-radius: 4px;
    padding: 4px 8px;
    font-family: "{mono}";
    font-size: 11px;
}}

QToolButton {{
    background: transparent;
    color: {TEXT_2};
    border: none;
    border-radius: 6px;
    padding: 5px 8px;
}}
QToolButton:hover {{
    background: {PANEL_HI};
    color: {TEXT};
}}
QToolButton:checked {{
    background: {TOOL_CHECKED_BG};
    color: {TEXT};
}}
QToolButton:disabled {{
    color: {TEXT_3};
}}

QToolButton#SettingsBtn {{
    background: transparent;
    color: {TEXT_2};
    border: 1px solid transparent;
    border-radius: 6px;
    padding: 0;
    font-size: 17px;
}}
QToolButton#SettingsBtn:hover {{
    background: {PANEL_HI};
    color: {ACCENT_TEXT};
    border-color: {BORDER};
}}

QToolButton#CtrlBtn {{
    background: transparent;
    color: {TEXT_2};
    border-radius: 6px;
    padding: 0;
}}
QToolButton#CtrlBtn:hover {{
    background: {CTRL_HOVER_BG};
    color: {TEXT};
}}
QToolButton#CloseBtn:hover {{
    background: {DANGER};
    color: #fff;
}}

/* ── Input fields ───────────────────────────────────────────────── */
QLineEdit, QTextEdit, QPlainTextEdit {{
    background: {FIELD_BG};
    color: {TEXT};
    border: 1px solid {BORDER};
    border-radius: 6px;
    padding: 5px 8px;
    selection-background-color: {ACCENT};
    selection-color: {ACCENT_INK};
}}
QLineEdit:focus, QTextEdit:focus, QPlainTextEdit:focus {{
    border-color: {ACCENT};
}}
QLineEdit#Timecode {{
    background: {TIME_CODE_BG};
    border: 1px solid {BORDER};
    border-radius: 6px;
    padding: 6px 10px;
    font-family: "{mono}";
    font-size: 13px;
    font-weight: 500;
}}
QLineEdit#Timecode:focus {{
    border-color: {ACCENT};
}}

QComboBox {{
    background: {FIELD_BG};
    color: {TEXT};
    border: 1px solid {BORDER};
    border-radius: 8px;
    padding: 7px 12px;
    padding-right: 32px;
    font-size: 12.5px;
}}
QComboBox:hover {{
    border-color: {BORDER_HI};
}}
QComboBox:focus {{
    border-color: {ACCENT};
}}
QComboBox::drop-down {{
    border: none;
    width: 28px;
}}
QComboBox::down-arrow {{
    image: none;
    width: 0;
    height: 0;
    border-left: 4px solid transparent;
    border-right: 4px solid transparent;
    border-top: 5px solid {TEXT_3};
    margin-right: 10px;
}}
QComboBox QAbstractItemView {{
    background: {PANEL};
    color: {TEXT};
    border: 1px solid {BORDER_HI};
    border-radius: 6px;
    padding: 4px;
    selection-background-color: {PANEL_HI};
    selection-color: {TEXT};
    outline: 0;
}}

QDoubleSpinBox, QSpinBox {{
    background: {FIELD_BG};
    color: {TEXT};
    border: 1px solid {BORDER};
    border-radius: 6px;
    padding: 4px 6px;
}}

QCheckBox {{
    spacing: 6px;
    color: {TEXT_2};
}}
QCheckBox::indicator {{
    width: 14px;
    height: 14px;
    border: 1px solid {BORDER_HI};
    border-radius: 3px;
    background: {CHECKBOX_BG};
}}
QCheckBox::indicator:checked {{
    background: {ACCENT};
    border-color: {ACCENT};
}}

/* ── Sliders ─────────────────────────────────────────────────────── */
QSlider::groove:horizontal {{
    height: 3px;
    background: {SLIDER_TRACK};
    border-radius: 2px;
}}
QSlider::sub-page:horizontal {{
    background: {ACCENT};
    border-radius: 2px;
}}
QSlider::handle:horizontal {{
    background: {ACCENT};
    border: 2px solid {BG};
    width: 12px;
    height: 12px;
    margin: -6px 0;
    border-radius: 7px;
}}
QSlider::handle:horizontal:hover {{
    background: {ACCENT_2};
}}

/* ── Scrollbars ──────────────────────────────────────────────────── */
QScrollBar:horizontal {{
    background: transparent;
    height: 12px;
    margin: 0;
    border: none;
}}
QScrollBar:vertical {{
    background: transparent;
    width: 12px;
    margin: 0;
    border: none;
}}
QScrollBar::handle:horizontal {{
    background: {SCROLL_HANDLE};
    min-width: 32px;
    border-radius: 6px;
    margin: 3px 2px;
}}
QScrollBar::handle:vertical {{
    background: {SCROLL_HANDLE};
    min-height: 32px;
    border-radius: 6px;
    margin: 2px 3px;
}}
QScrollBar::handle:horizontal:hover,
QScrollBar::handle:vertical:hover {{
    background: {SCROLL_HANDLE_HOVER};
}}
QScrollBar::add-line, QScrollBar::sub-line {{
    background: transparent;
    width: 0;
    height: 0;
}}
QScrollBar::add-page, QScrollBar::sub-page {{
    background: transparent;
}}

/* ── Progress bar ────────────────────────────────────────────────── */
QProgressBar {{
    background: {PROGRESS_BG};
    border: 1px solid {BORDER};
    border-radius: 4px;
    text-align: center;
    color: {TEXT_2};
    font-family: "{mono}";
    font-size: 11px;
    padding: 0 2px;
    min-height: 14px;
}}
QProgressBar::chunk {{
    background: {ACCENT};
    border-radius: 3px;
    margin: 1px;
}}
QProgressBar#DownloadProgressBar::chunk,
QProgressBar#UpdateDownloadProgress::chunk,
QProgressBar#ExportProgress::chunk {{
    background: {PROGRESS_FILL};
}}
QProgressBar#DownloadProgressBar,
QProgressBar#UpdateDownloadProgress,
QProgressBar#ExportProgress {{
    color: {TEXT_2};
    text-align: right;
}}
QProgressBar#DownloadProgressBar[progressLabelOnChunk="true"],
QProgressBar#UpdateDownloadProgress[progressLabelOnChunk="true"],
QProgressBar#ExportProgress[progressLabelOnChunk="true"] {{
    color: {PROGRESS_TEXT_ON_FILL};
    text-align: center;
}}
QLabel#ExportEta {{
    background: transparent;
    color: {TEXT_2};
    font-family: "{mono}";
    font-size: 10px;
    min-width: 142px;
}}

/* ── Menus ───────────────────────────────────────────────────────── */
QMenu {{
    background: {PANEL};
    color: {TEXT};
    border: 1px solid {BORDER_HI};
    border-radius: 8px;
    padding: 4px;
}}
QMenu::item {{
    padding: 6px 16px;
    border-radius: 5px;
}}
QMenu::item:selected {{
    background: {PANEL_HI};
}}
QMenu::item:disabled {{
    color: {TEXT_3};
}}
QMenu::separator {{
    height: 1px;
    background: {BORDER};
    margin: 4px 6px;
}}

/* ── Status bar ──────────────────────────────────────────────────── */
QStatusBar {{
    background: {STATUS_BG};
    color: {TEXT_3};
    border-top: 1px solid {BORDER};
    font-family: "{mono}";
    font-size: 11px;
}}
QStatusBar::item {{
    border: none;
}}

/* ── Labels ──────────────────────────────────────────────────────── */
QLabel#Muted {{
    color: {TEXT_3};
    font-family: "{mono}";
    font-size: 11px;
    letter-spacing: 0.4px;
}}
QLabel#ExportLabel {{
    color: {TEXT_3};
    font-size: 10.5px;
    font-weight: 600;
    letter-spacing: 0.6px;
    text-transform: uppercase;
}}
QLabel#RangeLabel {{
    color: {TEXT_2};
    font-family: "{mono}";
    font-size: 11px;
}}
QLabel#BrandTitle {{
    color: {TEXT};
    font-size: 12.5px;
    font-weight: 600;
    letter-spacing: 0.2px;
}}
QLabel#VersionPill {{
    color: {TEXT_3};
    font-family: "{mono}";
    font-size: 10.5px;
    background: {VERSION_PILL_BG};
    border: 1px solid {BORDER};
    border-radius: 6px;
    padding: 2px 7px;
}}

/* ── Splitter ────────────────────────────────────────────────────── */
QSplitter::handle {{
    background: {BORDER};
    border-radius: 3px;
}}
QSplitter::handle:horizontal {{
    width: 6px;
    margin: 1px 2px;
}}
QSplitter::handle:vertical {{
    height: 6px;
    margin: 2px 1px;
}}
QSplitter::handle:hover {{
    background: {ACCENT};
}}

/* ── Message boxes ───────────────────────────────────────────────── */
QMessageBox {{
    background: {PANEL};
}}
QMessageBox QLabel {{
    color: {TEXT};
    font-size: 13px;
}}

QToolTip {{
    background: {PANEL_HI};
    color: {TEXT};
    border: 1px solid {BORDER_HI};
    border-radius: 5px;
    padding: 4px 8px;
}}
"""


# ── Palette install ────────────────────────────────────────────────────────
def apply_palette(app: QApplication) -> None:
    """Set the Qt palette so widgets we haven't QSS'd still blend in.

    The QSS rules above take precedence for styled widgets; the palette
    covers Qt-native fallbacks (file dialogs, message boxes, tool tips).
    """
    app.setStyle("Fusion")

    sans, _mono = resolve_fonts()
    base_font = QFont(sans, 10)
    app.setFont(base_font)

    p = QPalette()
    p.setColor(QPalette.Window,          QColor(BG_2))
    p.setColor(QPalette.WindowText,      QColor(TEXT))
    p.setColor(QPalette.Base,            QColor(FIELD_BG))
    p.setColor(QPalette.AlternateBase,   QColor(PANEL_2))
    p.setColor(QPalette.ToolTipBase,     QColor(PANEL_HI))
    p.setColor(QPalette.ToolTipText,     QColor(TEXT))
    p.setColor(QPalette.Text,            QColor(TEXT))
    p.setColor(QPalette.Button,          QColor(BUTTON_BG))
    p.setColor(QPalette.ButtonText,      QColor(TEXT))
    p.setColor(QPalette.BrightText,      QColor(DANGER))
    p.setColor(QPalette.Link,            QColor(ACCENT_TEXT))
    p.setColor(QPalette.Highlight,       QColor(ACCENT))
    p.setColor(QPalette.HighlightedText, QColor(ACCENT_INK))
    p.setColor(QPalette.PlaceholderText, QColor(TEXT_3))
    for role in (QPalette.Text, QPalette.ButtonText, QPalette.WindowText):
        p.setColor(QPalette.Disabled, role, QColor(TEXT_3))
    app.setPalette(p)


def apply_theme(app: QApplication, mode: object | None = None) -> str:
    """Apply the selected theme and return its normalized id.

    When no mode is supplied (the startup path), the saved preference is
    loaded; the first-run fallback is light. Repainting every widget also
    refreshes the custom-painted title bar, timeline, and clip-bin overlays.
    """
    selected = load_theme_preference() if mode is None else normalize_theme_mode(mode)
    set_theme_mode(selected)
    ensure_nunito_font_loaded()
    apply_palette(app)
    app.setStyleSheet(build_qss())
    for widget in app.allWidgets():
        widget.update()
    return selected

"""Integrated preferences view for Boitier Video Tool.

The editor remains mounted while this page is shown so opening settings never
throws away the current project or its in-progress editing state.
"""
from __future__ import annotations

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtWidgets import (
    QButtonGroup,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QStackedWidget,
    QStyle,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from . import theme
from .branding import APP_DISPLAY_NAME


class SettingsPage(QWidget):
    """Settings shell with category navigation and scrollable preference cards."""

    backRequested = Signal()
    updateCheckRequested = Signal()
    appearanceChanged = Signal(str)

    _SECTIONS = (
        ("appearance", "Apparence", QStyle.SP_DesktopIcon),
        ("updates", "Mises à jour", QStyle.SP_BrowserReload),
        ("about", "À propos", QStyle.SP_MessageBoxInformation),
    )
    _SECTION_DESCRIPTIONS = {
        "appearance": "Personnalisez l’aspect de l’éditeur.",
        "updates": "Consultez les versions disponibles et les informations de mise à jour.",
        "about": f"Informations sur {APP_DISPLAY_NAME}.",
    }

    def __init__(
        self,
        *,
        version: str,
        update_mode: str,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("SettingsPage")
        self._version = version
        self._update_mode = update_mode
        self._section_indices: dict[str, int] = {}
        self._nav_buttons: dict[str, QToolButton] = {}

        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        sidebar = QFrame(self)
        sidebar.setObjectName("SettingsSidebar")
        sidebar.setFixedWidth(236)
        sidebar_layout = QVBoxLayout(sidebar)
        sidebar_layout.setContentsMargins(16, 22, 16, 18)
        sidebar_layout.setSpacing(8)

        sidebar_title = QLabel("PARAMÈTRES")
        sidebar_title.setObjectName("SettingsSidebarTitle")
        sidebar_layout.addWidget(sidebar_title)

        sidebar_hint = QLabel("Préférences de l’application")
        sidebar_hint.setObjectName("SettingsSidebarHint")
        sidebar_hint.setWordWrap(True)
        sidebar_layout.addWidget(sidebar_hint)
        sidebar_layout.addSpacing(18)

        self._nav_group = QButtonGroup(self)
        self._nav_group.setExclusive(True)
        for index, (key, label, icon_id) in enumerate(self._SECTIONS):
            button = QToolButton(sidebar)
            button.setObjectName("SettingsNavButton")
            button.setText(label)
            button.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
            button.setIcon(self.style().standardIcon(icon_id))
            button.setIconSize(QSize(17, 17))
            button.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            button.setFixedHeight(40)
            button.setCheckable(True)
            button.setCursor(Qt.PointingHandCursor)
            button.setAccessibleName(label)
            button.clicked.connect(lambda _checked=False, section=key: self.select_section(section))
            self._nav_group.addButton(button, index)
            self._nav_buttons[key] = button
            self._section_indices[key] = index
            sidebar_layout.addWidget(button)

        sidebar_layout.addStretch(1)
        self.back_button = QPushButton("←  Revenir à l’éditeur", sidebar)
        self.back_button.setObjectName("SettingsBackButton")
        self.back_button.setMinimumHeight(38)
        self.back_button.clicked.connect(lambda: self.backRequested.emit())
        sidebar_layout.addWidget(self.back_button)

        version_label = QLabel(f"{APP_DISPLAY_NAME}  ·  v{version}", sidebar)
        version_label.setObjectName("SettingsSidebarVersion")
        version_label.setWordWrap(True)
        sidebar_layout.addWidget(version_label)
        root.addWidget(sidebar)

        main = QWidget(self)
        main.setObjectName("SettingsMain")
        main_layout = QVBoxLayout(main)
        main_layout.setContentsMargins(28, 24, 28, 22)
        main_layout.setSpacing(16)

        eyebrow = QLabel("PRÉFÉRENCES")
        eyebrow.setObjectName("SettingsEyebrow")
        main_layout.addWidget(eyebrow)

        title = QLabel("Paramètres")
        title.setObjectName("SettingsPageTitle")
        main_layout.addWidget(title)

        description = QLabel(
            f"Réglages essentiels de {APP_DISPLAY_NAME}, conservés sur cet ordinateur."
        )
        description.setObjectName("SettingsPageDescription")
        description.setWordWrap(True)
        self.page_description = description
        main_layout.addWidget(description)

        self.section_stack = QStackedWidget(main)
        self.section_stack.setObjectName("SettingsSectionStack")
        self.section_stack.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        main_layout.addWidget(self.section_stack, 1)
        root.addWidget(main, 1)

        for key, _label, _icon_id in self._SECTIONS:
            scroll = self._make_section_scroll(key)
            self.section_stack.addWidget(scroll)

        self.select_section("appearance")

    @property
    def current_section(self) -> str:
        for key, index in self._section_indices.items():
            if index == self.section_stack.currentIndex():
                return key
        return "appearance"

    def select_section(self, key: str) -> None:
        """Show a settings category by its stable internal key."""
        if key not in self._section_indices:
            raise KeyError(f"unknown settings section: {key}")
        self.section_stack.setCurrentIndex(self._section_indices[key])
        self._nav_buttons[key].setChecked(True)
        self.page_description.setText(self._SECTION_DESCRIPTIONS[key])

    def set_theme_mode(self, mode: object) -> None:
        """Synchronize the preferences control with a change made elsewhere."""
        selected = theme.normalize_theme_mode(mode)
        index = self.theme_selector.findData(selected)
        if index < 0 or self.theme_selector.currentIndex() == index:
            return
        self.theme_selector.blockSignals(True)
        self.theme_selector.setCurrentIndex(index)
        self.theme_selector.blockSignals(False)

    def _make_section_scroll(self, key: str) -> QScrollArea:
        scroll = QScrollArea(self.section_stack)
        scroll.setObjectName("SettingsScrollArea")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)

        content = QWidget(scroll)
        content.setObjectName("SettingsScrollContent")
        content_layout = QVBoxLayout(content)
        content_layout.setContentsMargins(0, 2, 12, 16)
        content_layout.setSpacing(14)

        if key == "appearance":
            content_layout.addWidget(self._appearance_card(content))
        elif key == "updates":
            content_layout.addWidget(self._updates_card(content))
        elif key == "about":
            content_layout.addWidget(self._about_card(content))
        content_layout.addStretch(1)
        scroll.setWidget(content)
        return scroll

    def _card(self, title: str, description: str, parent: QWidget) -> tuple[QFrame, QVBoxLayout]:
        card = QFrame(parent)
        card.setObjectName("SettingsCard")
        card.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Maximum)
        layout = QVBoxLayout(card)
        layout.setContentsMargins(18, 16, 18, 18)
        layout.setSpacing(12)

        heading = QLabel(title, card)
        heading.setObjectName("SettingsCardTitle")
        layout.addWidget(heading)

        helper = QLabel(description, card)
        helper.setObjectName("SettingsCardDescription")
        helper.setWordWrap(True)
        layout.addWidget(helper)

        divider = QFrame(card)
        divider.setObjectName("SettingsCardDivider")
        divider.setFrameShape(QFrame.HLine)
        divider.setFrameShadow(QFrame.Plain)
        layout.addWidget(divider)
        return card, layout

    @staticmethod
    def _preference_row(
        title: str,
        description: str,
        value: str,
        parent: QWidget,
    ) -> QWidget:
        row = QWidget(parent)
        row.setObjectName("SettingsPreferenceRow")
        row_layout = QHBoxLayout(row)
        row_layout.setContentsMargins(0, 2, 0, 2)
        row_layout.setSpacing(16)

        copy = QVBoxLayout()
        copy.setContentsMargins(0, 0, 0, 0)
        copy.setSpacing(3)
        title_label = QLabel(title, row)
        title_label.setObjectName("SettingsRowTitle")
        copy.addWidget(title_label)
        description_label = QLabel(description, row)
        description_label.setObjectName("SettingsRowDescription")
        description_label.setWordWrap(True)
        copy.addWidget(description_label)
        row_layout.addLayout(copy, 1)

        value_label = QLabel(value, row)
        value_label.setObjectName("SettingsValue")
        value_label.setAlignment(Qt.AlignCenter)
        value_label.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Fixed)
        row_layout.addWidget(value_label, 0, Qt.AlignVCenter)
        return row

    def _appearance_card(self, parent: QWidget) -> QFrame:
        card, layout = self._card(
            "Apparence",
            "Choisissez le thème de l’éditeur. Le changement est appliqué immédiatement.",
            parent,
        )
        self.theme_selector = QComboBox(card)
        self.theme_selector.setObjectName("AppearanceThemeSelector")
        self.theme_selector.setAccessibleName("Thème de l’interface")
        self.theme_selector.addItem("Clair", theme.LIGHT_THEME)
        self.theme_selector.addItem("Sombre", theme.DARK_THEME)
        current_index = self.theme_selector.findData(theme.current_theme_mode())
        self.theme_selector.setCurrentIndex(max(0, current_index))
        self.theme_selector.setMinimumWidth(150)
        self.theme_selector.currentIndexChanged.connect(self._on_theme_selected)
        layout.addWidget(self._preference_control_row(
            "Thème", "Clair ou sombre, appliqué à l’ensemble de l’interface.",
            self.theme_selector, card,
        ))
        font_family = theme.resolve_fonts()[0]
        layout.addWidget(self._preference_row(
            "Police de l’interface", "Police réellement chargée par l’application.",
            font_family, card,
        ))
        if font_family.casefold().startswith("nunito"):
            font_note = (
                "Nunito est intégrée à l’application et ne dépend pas d’une "
                "installation système."
            )
        else:
            font_note = (
                f"Nunito n’a pas pu être chargée; cette session utilise "
                f"{font_family} à la place."
            )
        note = QLabel(
            "Le thème est mémorisé sur cet ordinateur. " + font_note,
            card,
        )
        note.setObjectName("SettingsNote")
        note.setWordWrap(True)
        layout.addWidget(note)
        return card

    @staticmethod
    def _preference_control_row(
        title: str,
        description: str,
        control: QWidget,
        parent: QWidget,
    ) -> QWidget:
        row = QWidget(parent)
        row.setObjectName("SettingsPreferenceRow")
        row_layout = QHBoxLayout(row)
        row_layout.setContentsMargins(0, 2, 0, 2)
        row_layout.setSpacing(16)

        copy = QVBoxLayout()
        copy.setContentsMargins(0, 0, 0, 0)
        copy.setSpacing(3)
        title_label = QLabel(title, row)
        title_label.setObjectName("SettingsRowTitle")
        copy.addWidget(title_label)
        description_label = QLabel(description, row)
        description_label.setObjectName("SettingsRowDescription")
        description_label.setWordWrap(True)
        copy.addWidget(description_label)
        row_layout.addLayout(copy, 1)
        row_layout.addWidget(control, 0, Qt.AlignVCenter)
        return row

    def _on_theme_selected(self, index: int) -> None:
        mode = self.theme_selector.itemData(index)
        if mode in (theme.LIGHT_THEME, theme.DARK_THEME):
            self.appearanceChanged.emit(str(mode))

    def _updates_card(self, parent: QWidget) -> QFrame:
        card, layout = self._card(
            "Mises à jour",
            "Recherchez les versions Windows publiées. Rien n’est téléchargé ni installé sans votre accord.",
            parent,
        )
        mode_labels = {
            "installed": "Windows — installée",
            "portable": "Windows — portable",
            "development": "Version de développement",
            "unsupported": "Non disponible dans cette version",
        }
        layout.addWidget(self._preference_row(
            "Version actuelle", f"Version de {APP_DISPLAY_NAME} sur cet ordinateur.",
            f"v{self._version}", card,
        ))
        layout.addWidget(self._preference_row(
            "Type d’installation", "La mise à jour automatique est réservée aux builds Windows pris en charge.",
            mode_labels.get(self._update_mode, "Non disponible"), card,
        ))

        action_row = QHBoxLayout()
        action_row.addStretch(1)
        self.update_check_button = QPushButton("Rechercher des mises à jour…", card)
        self.update_check_button.setObjectName("SettingsActionButton")
        self.update_check_button.setEnabled(self._update_mode in ("installed", "portable"))
        self.update_check_button.setToolTip(
            f"Vérifier les releases stables de {APP_DISPLAY_NAME} sur GitHub."
        )
        self.update_check_button.clicked.connect(lambda: self.updateCheckRequested.emit())
        action_row.addWidget(self.update_check_button)
        layout.addLayout(action_row)
        return card

    def _about_card(self, parent: QWidget) -> QFrame:
        card, layout = self._card(
            "À propos",
            f"Informations sur cette installation de {APP_DISPLAY_NAME}.",
            parent,
        )
        layout.addWidget(self._preference_row(
            "Application", "Éditeur vidéo de bureau.", APP_DISPLAY_NAME, card,
        ))
        layout.addWidget(self._preference_row(
            "Version", "Version actuellement exécutée.", f"v{self._version}", card,
        ))
        return card

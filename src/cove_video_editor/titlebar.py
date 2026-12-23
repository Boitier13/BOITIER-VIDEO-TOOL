"""Custom title bar for the frameless main window.

Matches the cove-nexus / cove-video-downloader look: Boitier Video Tool brand
badge on the left, centered title + version pill, min/max/close buttons on the right.
Double-clicking the title toggles maximize; dragging moves the window via
`QWindow.startSystemMove()` so the WM handles the actual drag.

`FramelessAssistant` handles window move / resize for a frameless QMainWindow
without re-implementing platform quirks — it just forwards mouse events that
land in the border region to `startSystemResize()`.
"""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QEvent, QPoint, QRect, QSize, Qt, Signal
from PySide6.QtGui import QColor, QIcon, QMouseEvent, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QButtonGroup,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QToolButton,
    QWidget,
)

from . import theme


_ASSETS = Path(__file__).resolve().parent / "assets"
_ICON_PATH = _ASSETS / "boitier_icon.png"


# ── Brand badge — scaled product mark inside a rounded square ────────────
class _BrandBadge(QLabel):
    """Square tile with the product icon centered inside.

    A high-DPR pixmap keeps the icon crisp on standard and HiDPI displays.
    """

    def __init__(self, size: int = 26) -> None:
        super().__init__()
        self.setFixedSize(size, size)
        self.setAlignment(Qt.AlignCenter)
        self._src: QPixmap | None = None
        if _ICON_PATH.exists():
            pm = QPixmap(str(_ICON_PATH))
            if not pm.isNull():
                self._src = pm

    def paintEvent(self, _event) -> None:  # noqa: ANN001
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        p.setRenderHint(QPainter.SmoothPixmapTransform, True)
        # Rounded square background
        p.setPen(QPen(QColor(theme.BORDER_HI), 1))
        p.setBrush(QColor(theme.PANEL_2))
        r = self.rect().adjusted(0, 0, -1, -1)
        p.drawRoundedRect(r, 7, 7)
        if self._src is not None:
            dpr = max(1.0, float(self.devicePixelRatioF()))
            side = self.width() - 6
            # Scale at device pixel ratio — this is the difference between
            # a crisp icon and the blurry one the user saw.
            target = self._src.scaled(
                int(side * dpr), int(side * dpr),
                Qt.KeepAspectRatio, Qt.SmoothTransformation,
            )
            target.setDevicePixelRatio(dpr)
            x = (self.width() - side) // 2
            y = (self.height() - side) // 2
            p.drawPixmap(x, y, side, side, target)
        p.end()


# ── Control button icons (painted with QPainter; no dependency on SVG) ────
class _IconButton(QToolButton):
    def __init__(self, kind: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedSize(32, 28)
        self.setObjectName("CtrlBtn")
        self.setCursor(Qt.ArrowCursor)
        self._kind = kind
        self.setAutoRaise(True)

    def sizeHint(self) -> QSize:
        return QSize(32, 28)

    def paintEvent(self, _event) -> None:  # noqa: ANN001
        super().paintEvent(_event)
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        color = self.palette().color(self.foregroundRole())
        # Use hover-state-aware color: checked/hover via the CSS; we just
        # pick the current text color from the active palette.
        pen = QPen(color, 1.6)
        p.setPen(pen)
        p.setBrush(Qt.NoBrush)
        cx, cy = self.width() / 2, self.height() / 2
        if self._kind == "min":
            p.drawLine(int(cx - 5), int(cy), int(cx + 5), int(cy))
        elif self._kind == "max":
            p.drawRect(QRect(int(cx - 5), int(cy - 5), 10, 10))
        elif self._kind == "restore":
            # Two overlapping rects to signal "already maximized"
            p.drawRect(QRect(int(cx - 5), int(cy - 3), 8, 8))
            p.drawRect(QRect(int(cx - 3), int(cy - 5), 8, 8))
        elif self._kind == "close":
            p.drawLine(int(cx - 5), int(cy - 5), int(cx + 5), int(cy + 5))
            p.drawLine(int(cx + 5), int(cy - 5), int(cx - 5), int(cy + 5))
        p.end()


class TitleBar(QWidget):
    """Frameless title bar with brand, theme, settings and window controls."""

    minimizeRequested = Signal()
    maxRestoreRequested = Signal()
    closeRequested = Signal()
    settingsRequested = Signal()
    themeRequested = Signal(str)

    def __init__(self, window: QMainWindow, *, title: str, version: str) -> None:
        super().__init__()
        self._window = window
        self.setFixedHeight(44)
        self.setAutoFillBackground(True)

        # Equal-width side regions keep the brand/version group centered even
        # though the right side has more controls than the left.
        lay = QHBoxLayout(self)
        lay.setContentsMargins(8, 0, 6, 0)
        lay.setSpacing(0)

        left = QWidget(self)
        left.setFixedWidth(264)
        left_lay = QHBoxLayout(left)
        left_lay.setContentsMargins(4, 0, 0, 0)
        left_lay.setSpacing(8)
        self.badge = _BrandBadge()
        left_lay.addWidget(self.badge, 0, Qt.AlignVCenter)

        self.settings_btn = QToolButton(left)
        self.settings_btn.setObjectName("SettingsBtn")
        self.settings_btn.setText("⚙")
        self.settings_btn.setFixedSize(32, 28)
        self.settings_btn.setToolTip("Paramètres")
        self.settings_btn.setAccessibleName("Ouvrir les paramètres")
        self.settings_btn.setCursor(Qt.PointingHandCursor)
        self.settings_btn.setAutoRaise(True)
        self.settings_btn.clicked.connect(lambda: self.settingsRequested.emit())
        left_lay.addWidget(self.settings_btn, 0, Qt.AlignVCenter)
        left_lay.addStretch(1)
        lay.addWidget(left, 0)

        lay.addStretch(1)

        center = QWidget(self)
        center_lay = QHBoxLayout(center)
        center_lay.setContentsMargins(0, 0, 0, 0)
        center_lay.setSpacing(8)
        self.title_lbl = QLabel(title, center)
        self.title_lbl.setObjectName("BrandTitle")
        center_lay.addWidget(self.title_lbl, 0, Qt.AlignVCenter)

        self.version_lbl = QLabel(f"v{version}", center)
        self.version_lbl.setObjectName("VersionPill")
        center_lay.addWidget(self.version_lbl, 0, Qt.AlignVCenter)
        lay.addWidget(center, 0, Qt.AlignVCenter)

        lay.addStretch(1)

        right = QWidget(self)
        right.setFixedWidth(264)
        right_lay = QHBoxLayout(right)
        right_lay.setContentsMargins(0, 0, 0, 0)
        right_lay.setSpacing(3)
        right_lay.addStretch(1)

        self.theme_switch = QWidget(right)
        self.theme_switch.setObjectName("ThemeSwitch")
        # Keep the full French labels visible at the title-bar's compact font
        # size; the previous 104 px segment clipped "Sombre" on Windows.
        self.theme_switch.setFixedSize(136, 28)
        theme_lay = QHBoxLayout(self.theme_switch)
        theme_lay.setContentsMargins(2, 2, 2, 2)
        theme_lay.setSpacing(2)
        self.theme_group = QButtonGroup(self)
        self.theme_group.setExclusive(True)
        self.light_theme_btn = self._theme_button("Clair", theme.LIGHT_THEME)
        self.dark_theme_btn = self._theme_button("Sombre", theme.DARK_THEME)
        for button, mode in (
            (self.light_theme_btn, theme.LIGHT_THEME),
            (self.dark_theme_btn, theme.DARK_THEME),
        ):
            self.theme_group.addButton(button)
            button.clicked.connect(
                lambda checked=False, selected=mode:
                    self.themeRequested.emit(selected) if checked else None
            )
            theme_lay.addWidget(button, 1)
        right_lay.addWidget(self.theme_switch, 0, Qt.AlignVCenter)

        self.min_btn = _IconButton("min", right)
        self.min_btn.setToolTip("Réduire")
        self.min_btn.clicked.connect(self.minimizeRequested)
        right_lay.addWidget(self.min_btn, 0, Qt.AlignVCenter)

        self.max_btn = _IconButton("max", right)
        self.max_btn.setToolTip("Agrandir / Restaurer")
        self.max_btn.clicked.connect(self.maxRestoreRequested)
        right_lay.addWidget(self.max_btn, 0, Qt.AlignVCenter)

        self.close_btn = _IconButton("close", right)
        self.close_btn.setObjectName("CloseBtn")
        self.close_btn.setToolTip("Fermer")
        self.close_btn.clicked.connect(self.closeRequested)
        right_lay.addWidget(self.close_btn, 0, Qt.AlignVCenter)
        lay.addWidget(right, 0)

        self.set_theme_mode(theme.current_theme_mode())

    def _theme_button(self, label: str, mode: str) -> QToolButton:
        button = QToolButton(self.theme_switch)
        button.setObjectName("ThemeOption")
        button.setText(label)
        button.setCheckable(True)
        button.setCursor(Qt.PointingHandCursor)
        button.setToolTip(f"Utiliser le thème {label.lower()}")
        button.setAccessibleName(f"Thème {label.lower()}")
        button.setProperty("themeMode", mode)
        return button

    def set_theme_mode(self, mode: object) -> None:
        """Keep the segmented title-bar selector in sync with the active theme."""
        selected = theme.normalize_theme_mode(mode)
        self.light_theme_btn.setChecked(selected == theme.LIGHT_THEME)
        self.dark_theme_btn.setChecked(selected == theme.DARK_THEME)

    # ── painting (solid color + bottom border) ───────────────────────────
    def paintEvent(self, _event) -> None:  # noqa: ANN001
        p = QPainter(self)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(theme.BG))
        p.drawRect(self.rect())
        p.setPen(QPen(QColor(theme.BORDER), 1))
        p.drawLine(0, self.height() - 1, self.width(), self.height() - 1)
        p.end()

    # ── window drag / double-click to maximize ───────────────────────────
    def _clicked_on_button(self, child: QWidget | None) -> bool:
        while child is not None:
            if isinstance(child, QToolButton):
                return True
            child = child.parentWidget()
        return False

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.LeftButton and not self._clicked_on_button(self.childAt(event.pos())):
            handle = self._window.windowHandle()
            if handle is not None:
                handle.startSystemMove()
                event.accept()
                return
        super().mousePressEvent(event)

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.LeftButton and not self._clicked_on_button(self.childAt(event.pos())):
            self.maxRestoreRequested.emit()
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def set_maximized(self, maximized: bool) -> None:
        self.max_btn._kind = "restore" if maximized else "max"
        self.max_btn.update()


# ── Frameless resize assistant ─────────────────────────────────────────────
from PySide6.QtCore import QObject


class FramelessResizer(QObject):
    """Attach to a QMainWindow to support edge-drag resizing via
    `QWindow.startSystemResize()`. Works on X11 / Wayland / Windows without
    any WM-specific glue on our side."""

    BORDER = 8

    def __init__(self, window: QMainWindow) -> None:
        super().__init__(window)
        self._w = window
        window.setMouseTracking(True)
        window.installEventFilter(self)

    def _edge_for(self, pos: QPoint) -> Qt.Edges:
        w = self._w
        if w.isMaximized() or w.isFullScreen():
            return Qt.Edges()
        r = w.rect()
        b = self.BORDER
        edges = Qt.Edges()
        if pos.x() <= b:
            edges |= Qt.LeftEdge
        elif pos.x() >= r.width() - b:
            edges |= Qt.RightEdge
        if pos.y() <= b:
            edges |= Qt.TopEdge
        elif pos.y() >= r.height() - b:
            edges |= Qt.BottomEdge
        return edges

    def _cursor_for(self, edges: Qt.Edges):
        h = bool(edges & (Qt.LeftEdge | Qt.RightEdge))
        v = bool(edges & (Qt.TopEdge | Qt.BottomEdge))
        if h and v:
            tl_br = (
                (edges & (Qt.TopEdge | Qt.LeftEdge)) == (Qt.TopEdge | Qt.LeftEdge)
                or (edges & (Qt.BottomEdge | Qt.RightEdge)) == (Qt.BottomEdge | Qt.RightEdge)
            )
            return Qt.SizeFDiagCursor if tl_br else Qt.SizeBDiagCursor
        if h:
            return Qt.SizeHorCursor
        if v:
            return Qt.SizeVerCursor
        return None

    def eventFilter(self, obj, event) -> bool:  # noqa: ANN001
        if obj is not self._w:
            return False
        et = event.type()
        if et == QEvent.MouseMove and not (event.buttons() & Qt.LeftButton):
            edges = self._edge_for(event.position().toPoint())
            shape = self._cursor_for(edges)
            if shape is not None:
                self._w.setCursor(shape)
            else:
                self._w.unsetCursor()
        elif et == QEvent.MouseButtonPress and event.button() == Qt.LeftButton:
            edges = self._edge_for(event.position().toPoint())
            if edges:
                handle = self._w.windowHandle()
                if handle is not None:
                    handle.startSystemResize(edges)
                    return True
        elif et == QEvent.Leave:
            self._w.unsetCursor()
        return False

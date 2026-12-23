from __future__ import annotations

import copy
import math
import os
import sys
import time
from pathlib import Path

from PySide6.QtCore import (
    QEvent,
    QObject,
    QPoint,
    QRect,
    QRectF,
    QSettings,
    QSizeF,
    QStandardPaths,
    QThread,
    QTimer,
    QUrl,
    Qt,
    Signal,
)
from PySide6.QtGui import (
    QBrush,
    QColor,
    QDragEnterEvent,
    QDropEvent,
    QFont,
    QFontDatabase,
    QFontMetricsF,
    QIcon,
    QImage,
    Qt as GuiQt,
    QKeySequence,
    QMouseEvent,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QRegion,
    QShortcut,
    QTransform,
)
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
from PySide6.QtMultimediaWidgets import QGraphicsVideoItem
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QColorDialog,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGraphicsItemGroup,
    QGraphicsPathItem,
    QGraphicsPixmapItem,
    QGraphicsScene,
    QGraphicsSimpleTextItem,
    QGraphicsView,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMenu,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QScrollBar,
    QSizeGrip,
    QSizePolicy,
    QSlider,
    QSpinBox,
    QSplitter,
    QStackedWidget,
    QStatusBar,
    QTextEdit,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from . import __version__
from .branding import APP_DISPLAY_NAME
from . import ffmpeg_utils as ff
from . import project_io
from . import theme
from . import updater
from .system_open import open_local as _open_local
from .titlebar import TitleBar, FramelessResizer
from .settings_page import SettingsPage
from .update_dialog import UpdateDownloadDialog
from .clip import (
    DEFAULT_IMAGE_DURATION,
    IMAGE_ASSET_DURATION_CAP,
    AddedAudio,
    Clip,
    MediaAsset,
    SubtitleTrack,
    clip_at_timeline,
    delete_region,
    keep_only_region,
    parse_sub_cues,
    sequence_length,
    sort_clips,
    split_added_audio,
    split_clip,
)
from .clip_bin import ASSET_MIME, ClipBin
from .crop_overlay import (
    CROP_ASPECT_PRESETS, FREE_PRESET, CropOverlay, compact_preset_label,
)
from .downloader import DownloadVideoDialog
from .exporter import (
    AudioTrack, RESOLUTION_PRESETS, added_audio_tracks, build_export_job,
    start_export,
)
from .thumbnails import start_thumbnails, start_waveform
from .timeline_widget import TRACK_LABEL_WIDTH, TimelineTrackHeader, TimelineWidget


# The extension sets are the single source of truth for "media BOITIER can
# import": the file-picker filters below are generated from them, and
# `_expand_media_paths` uses the same sets to decide what to pull out of a
# dropped folder. Keep them in sync by editing only the sets.
VIDEO_EXTS = {
    ".mp4", ".mkv", ".webm", ".mov", ".avi", ".m4v", ".mpg", ".mpeg", ".wmv",
    # Common containers ffmpeg opens happily; listed so a folder import (and
    # the picker filter) does not silently skip them.
    ".ts", ".m2ts", ".mts", ".flv", ".3gp", ".ogv",
}
AUDIO_EXTS = {".mp3", ".m4a", ".aac", ".wav", ".ogg", ".opus", ".flac"}
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".bmp", ".gif", ".webp", ".tiff", ".tif"}
SUB_EXTS = {".srt", ".vtt", ".ass", ".ssa"}
# Every extension the library can import.
MEDIA_EXTS = VIDEO_EXTS | AUDIO_EXTS | IMAGE_EXTS | SUB_EXTS
# Importing a folder can pull in a lot of files, and each video/audio needs
# an ffmpeg probe, so a big folder takes a while. Ask before importing more
# than this many supported files in one batch.
FOLDER_IMPORT_WARN_THRESHOLD = 50

# Rounded-corner radius for the frameless window. Windows 11 rounds natively
# via the DWM; other platforms fall back to a rounded widget mask. Kept
# modest so the mask never clips titlebar controls or the resize grip.
WINDOW_CORNER_RADIUS = 10
PREVIEW_SEEK_STEPS = 100_000
# Windows 11 DWM attributes, from dwmapi.h.
DWMWA_WINDOW_CORNER_PREFERENCE = 33
DWMWCP_ROUND = 2
DWMWA_BORDER_COLOR = 34


def _colorref_from_hex(color: str) -> int:
    """`"#rrggbb"` -> a Windows COLORREF, which is `0x00BBGGRR` - the
    reverse of the byte order the hex string is written in."""
    h = color.lstrip("#")
    r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    return (b << 16) | (g << 8) | r


def _ext_filter(label: str, exts: set[str]) -> str:
    """`"Videos (*.avi *.mp4 ...)"` for a QFileDialog name filter."""
    return f"{label} (" + " ".join(f"*{e}" for e in sorted(exts)) + ")"


VIDEO_FILTERS = _ext_filter("Vidéos", VIDEO_EXTS) + ";;Tous les fichiers (*)"
AUDIO_FILTERS = _ext_filter("Audio", AUDIO_EXTS) + ";;Tous les fichiers (*)"
IMAGE_FILTERS = _ext_filter("Images", IMAGE_EXTS) + ";;Tous les fichiers (*)"
SUB_FILTERS = _ext_filter("Sous-titres", SUB_EXTS) + ";;Tous les fichiers (*)"
# "Tous les médias" regroupe tous les formats pris en charge; le type de
# l’onglet sélectionné est proposé en premier.
ALL_MEDIA_FILTER = _ext_filter("Tous les médias", MEDIA_EXTS)
PROJECT_FILTER = (
    f"Projet BOITIER (*{project_io.PROJECT_EXT});;Tous les fichiers (*)"
)

CROP_PRESET_LABELS = {
    FREE_PRESET: "Libre (personnalisé)",
    "16:9 (Landscape / YouTube)": "16:9 (paysage / YouTube)",
    "9:16 (TikTok / Reels / Shorts)": "9:16 (TikTok / Reels / Shorts)",
    "1:1 (Square / Instagram)": "1:1 (carré / Instagram)",
    "4:5 (Portrait / Social)": "4:5 (portrait / réseaux sociaux)",
    "4:3 (Standard / Classic)": "4:3 (standard / classique)",
    "21:9 (Cinematic / Ultrawide)": "21:9 (cinémascope / ultra-large)",
}


def _format_display_label(format_key: str) -> str:
    """Translate descriptive format text while retaining its stable key."""
    return format_key.replace("(audio only)", "(audio uniquement)")


def _localize_dialog_buttons(dialog: QWidget) -> None:
    """Use French labels for standard buttons in application-owned dialogs."""
    button_box = (
        dialog if isinstance(dialog, QDialogButtonBox)
        else dialog.findChild(QDialogButtonBox)
    )
    if button_box is None:
        return
    for standard, label in (
        (QDialogButtonBox.StandardButton.Ok, "Valider"),
        (QDialogButtonBox.StandardButton.Cancel, "Annuler"),
        (QDialogButtonBox.StandardButton.Yes, "Oui"),
        (QDialogButtonBox.StandardButton.No, "Non"),
    ):
        button = button_box.button(standard)
        if button is not None:
            button.setText(label)


def _show_message(parent: QWidget, icon: QMessageBox.Icon, title: str, text: str) -> int:
    """Show a French application-owned message with a localized button."""
    box = QMessageBox(icon, title, text, QMessageBox.StandardButton.Ok, parent)
    button = box.button(QMessageBox.StandardButton.Ok)
    if button is not None:
        button.setText("Fermer")
    return box.exec()


def _show_warning(parent: QWidget, title: str, text: str) -> int:
    return _show_message(parent, QMessageBox.Icon.Warning, title, text)


def _show_critical(parent: QWidget, title: str, text: str) -> int:
    return _show_message(parent, QMessageBox.Icon.Critical, title, text)


def _show_information(parent: QWidget, title: str, text: str) -> int:
    return _show_message(parent, QMessageBox.Icon.Information, title, text)


def _ask_yes_no(parent: QWidget, title: str, text: str) -> bool:
    box = QMessageBox(
        QMessageBox.Icon.Question,
        title,
        text,
        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        parent,
    )
    box.button(QMessageBox.StandardButton.Yes).setText("Oui")
    box.button(QMessageBox.StandardButton.No).setText("Non")
    box.setDefaultButton(QMessageBox.StandardButton.Yes)
    return box.exec() == QMessageBox.StandardButton.Yes


def _choose_color_french(initial: QColor, parent: QWidget, title: str) -> QColor:
    dialog = QColorDialog(initial, parent)
    dialog.setOption(QColorDialog.ColorDialogOption.DontUseNativeDialog, True)
    dialog.setWindowTitle(title)
    _localize_dialog_buttons(dialog)
    return dialog.currentColor() if dialog.exec() == QDialog.Accepted else QColor()


#: How long `closeEvent` waits for one media thread before handing it to
#: `_survive_media_thread`. Named so tests can shorten it: the behaviour
#: under test is what happens when the join *fails*, not the duration.
_CLOSE_JOIN_MS = 1500

#: Media threads that outlived the window that started them.
#:
#: `MainWindow._retired_media` is the right owner while the window exists,
#: but it dies with the window - and a `QThread` whose last reference goes
#: away while it is still running is destroyed by Qt, which aborts the
#: process. A worker blocked inside `subprocess.run` cannot honour
#: `quit()` (it only checks its cancel flag once ffmpeg returns), so a
#: close can genuinely arrive with one still running.
#:
#: This is the same ownership seam as `_retire_media_thread`, only at a
#: scope that outlives a window: same `(thread, worker)` pair - the worker
#: too, since it lives on that thread - and the same `finished`-driven
#: release. Nothing here drives, cancels or joins anything; it only holds
#: a reference until the thread reports that it has stopped, which is why
#: closing stays bounded rather than blocking on a thread that will not
#: stop.
_SURVIVING_MEDIA_THREADS: list[tuple[QThread, object]] = []


def _survive_media_thread(thread: QThread, worker: object) -> None:
    """Keep ``thread`` (and its worker) referenced past window teardown."""
    _SURVIVING_MEDIA_THREADS.append((thread, worker))
    thread.finished.connect(
        lambda t=thread: _release_surviving_media_thread(t),
        Qt.QueuedConnection,
    )
    # It may have stopped between the timed-out wait and this connect, in
    # which case `finished` has already been emitted and would never
    # reach the slot above.
    if not thread.isRunning():
        _release_surviving_media_thread(thread)


def _release_surviving_media_thread(thread: QThread) -> None:
    global _SURVIVING_MEDIA_THREADS
    _SURVIVING_MEDIA_THREADS = [
        entry for entry in _SURVIVING_MEDIA_THREADS if entry[0] is not thread
    ]


def drain_surviving_media_threads(timeout_ms: int = 8000) -> None:
    """Join every parked media thread before the interpreter goes away.

    `_survive_media_thread` keeps a thread referenced past the window that
    started it, and releases it from `finished`. Both halves need a
    *running event loop*: once `exec()` returns there is nothing left to
    deliver a queued signal, so a thread parked at 1.5s that only stops at
    2.0s is still running when the interpreter tears its `QThread` down -
    which aborts the process. Holding a reference does not prevent that;
    only joining does.

    So this is the last step of application shutdown, after the UI is
    already gone and there is nobody left to block. It is bounded because
    cancellation is: each worker kills its ffmpeg child after
    `thumbnails._TERMINATE_GRACE_S` and returns, so the joins below take
    about that long in the worst case rather than as long as ffmpeg. The
    cancel is repeated here because a worker that had already re-entered
    ffmpeg still needs telling.

    Update workers can also be parked here. They poll cancellation every
    ~25 ms; these joins and the registry's 22 s atexit budget are upper bounds.
    Blocking daemon I/O has LOGICAL deadlines, holds no Qt objects, and cannot
    publish after abandonment. Live Qt pairs stay owned and are never terminated.
    """
    deadline = time.monotonic() + max(0, timeout_ms) / 1000.0
    for thread, worker in list(_SURVIVING_MEDIA_THREADS):
        try:
            worker.cancel()
        except Exception:  # noqa: BLE001
            pass
        thread.quit()
    for thread, _worker in list(_SURVIVING_MEDIA_THREADS):
        remaining = int((deadline - time.monotonic()) * 1000)
        thread.wait(max(0, remaining))
    # Only entries whose thread really stopped may be dropped: releasing a
    # still-running one here would be the very abort this exists to avoid.
    _SURVIVING_MEDIA_THREADS[:] = [
        entry for entry in _SURVIVING_MEDIA_THREADS if entry[0].isRunning()
    ]


def _join_or_survive(thread: QThread, worker: object) -> None:
    """Stop ``thread`` if it will stop, and keep owning it if it will not.

    The whole point is the return value of ``wait()``: ``False`` means the
    thread is still running, and releasing it there is the abort.
    """
    if not thread.isRunning():
        return
    thread.quit()
    if not thread.wait(_CLOSE_JOIN_MS):
        _survive_media_thread(thread, worker)


def _forget_worker(
    threads: dict, workers: dict, key: str, thread: QThread,
) -> None:
    """Drop ``key`` from the media-worker registries, but only if it still
    points at ``thread``.

    The completion callbacks are queued connections carrying a clip or
    audio id, and a saved project keeps its ids: an outgoing project's
    ``finished`` can therefore be delivered *after* the incoming project
    has registered its own worker under the very same id. Popping by id
    alone would drop the live thread's only reference and destroy a
    running QThread. Identity is what distinguishes them - no generation
    counter is needed, because the registry entry itself is the token.
    """
    if threads.get(key) is not thread:
        return
    threads.pop(key, None)
    workers.pop(key, None)


def _name_sort_key(name: str) -> tuple[str, str]:
    """Case-insensitive first, then the raw name as a tie-breaker so
    `A.mp4` / `a.mp4` in the same folder still get a total order instead of
    falling back to filesystem enumeration order."""
    return (name.lower(), name)


def _expand_media_paths(paths) -> list[Path]:
    """Flatten a mix of files and folders into the media files to import.

    Folders are walked recursively and only extensions the library knows
    are kept, so dropping a project folder does not drag in unrelated
    files. Pure: no dialogs, no UI, no ffmpeg probing.

    Behaviour worth pinning down:

    * Ordering is deterministic - the caller's order is preserved, and
      each directory contributes its own files (sorted case-insensitively)
      before descending into its subdirectories (also sorted). Filesystem
      enumeration order is never relied on.
    * Directory symlinks are not followed (``os.walk(followlinks=False)``),
      so a symlink cycle cannot make the walk run forever.
    * Duplicates within the one batch are collapsed, keeping the first
      occurrence, so "a folder plus one of its files" imports it once.
      Comparison is by absolute path (case-folded where the platform is
      case-insensitive); no hashing, no metadata reads.
    * Paths that do not exist - or that raise while being inspected - are
      skipped rather than raising.
    """
    out: list[Path] = []
    seen: set[str] = set()

    def _keep(p: Path) -> None:
        key = os.path.normcase(os.path.abspath(str(p)))
        if key in seen:
            return
        seen.add(key)
        out.append(p)

    for p in paths:
        try:
            if p.is_dir():
                for root, dirnames, filenames in os.walk(p, followlinks=False):
                    dirnames.sort(key=_name_sort_key)
                    root_path = Path(root)
                    for name in sorted(filenames, key=_name_sort_key):
                        f = root_path / name
                        # `is_file()` also keeps symlinks to regular files
                        # but rejects FIFOs, sockets and devices: a
                        # media-named FIFO would block the synchronous
                        # ffprobe forever.
                        if f.suffix.lower() in MEDIA_EXTS and f.is_file():
                            _keep(f)
            elif p.is_file() and p.suffix.lower() in MEDIA_EXTS:
                _keep(p)
        except OSError:
            continue
    return out

ASSETS_DIR = Path(__file__).resolve().parent / "assets"
ICON_PATH = ASSETS_DIR / "boitier_icon.png"


def export_controls_enabled(
    has_clips: bool,
    has_added_audio: bool,
    audio_only: bool,
    exporting: bool,
) -> bool:
    """Whether the Export button / format combo should be enabled.

    Project export needs at least one video clip; Audio Only export also
    accepts a timeline with only AddedAudio items. Always disabled while
    an export is running.
    """
    if exporting:
        return False
    if audio_only:
        return has_clips or has_added_audio
    return has_clips


def visual_export_controls_enabled(
    has_clips: bool,
    has_added_audio: bool,
    audio_only: bool,
    exporting: bool,
) -> bool:
    """Whether the visual-only export controls (Resolution, Encoder) apply.

    They need visual timeline content, a Project export, and no export in
    flight. Audio Only jobs have no video stream at all, so neither
    control has any effect there.
    """
    if audio_only:
        return False
    return export_controls_enabled(
        has_clips=has_clips,
        has_added_audio=has_added_audio,
        audio_only=False,
        exporting=exporting,
    )


# QSettings identity and key for the video-encoder preference. Only the
# user's *preference* is persisted; hardware capability is re-probed every
# launch because drivers/devices change between sessions.
SETTINGS_ORG = "BOITIER"
SETTINGS_APP = "BOITIER VIDEO TOOL"
ENCODER_SETTINGS_KEY = "export/encoder_pref"


def load_encoder_pref() -> str:
    """Stored encoder preference, normalized. Missing or stale -> "auto"."""
    stored = QSettings(SETTINGS_ORG, SETTINGS_APP).value(ENCODER_SETTINGS_KEY, None)
    return ff.normalize_encoder_pref(stored)


def save_encoder_pref(pref: str) -> None:
    QSettings(SETTINGS_ORG, SETTINGS_APP).setValue(
        ENCODER_SETTINGS_KEY, ff.normalize_encoder_pref(pref)
    )


# How long a closing window waits for an in-flight hardware probe before
# parking it (see `MainWindow._stop_encoder_probe`).
ENCODER_PROBE_SHUTDOWN_GRACE_MS = 2000

# Probe threads that outlived their window. Holding the reference here is
# what stops Qt from destroying a QThread that is still running.
_ORPHANED_PROBE_THREADS: list[tuple] = []


class HardwareProbeWorker(QObject):
    """Runs the real NVENC/AMF initialization probes off the GUI thread.

    It only emits; every widget update happens on the GUI thread in
    `MainWindow._apply_encoder_availability` via a queued connection.

    `cancel()` is cooperative: `QThread.quit()` cannot interrupt a
    blocking subprocess, so the worker checks the flag between probes and
    stops asking for the ones it has not started yet.
    """

    # {encoder name: usable here}, one entry per ff.HARDWARE_ENCODERS.
    probed = Signal(dict)
    finished = Signal()

    def __init__(self) -> None:
        super().__init__()
        self._cancelled = False

    def cancel(self) -> None:
        self._cancelled = True
        # Ending the child is what makes an in-flight probe return now
        # instead of at its timeout.
        ff.abort_hardware_probes()

    def _stop_requested(self) -> bool:
        return self._cancelled

    def run(self) -> None:
        caps: dict[str, bool] = {}
        for encoder in ff.HARDWARE_ENCODERS:
            # Cancellation is checked between probes; the one already in
            # flight is ended by `cancel()` killing its child.
            if self._cancelled:
                break
            try:
                caps[encoder] = ff.hardware_encoder_available(encoder)
            except Exception:  # noqa: BLE001 - a broken probe is "unavailable"
                caps[encoder] = False
        # A cancelled run has nothing trustworthy to report, and the window
        # it would update is on its way out.
        if not self._cancelled:
            self.probed.emit(caps)
        self.finished.emit()


# Two computed timeline positions this close together are the same cut point.
# Matches the tolerance the rest of the timeline code uses for clip edges.
_CUT_EPS = 1e-4


def plan_ripple_move(
    clips: list[Clip],
    clip_id: str,
    target_start: float,
) -> dict[str, float] | None:
    """Work out where every visual clip lands when `clip_id` is sent to
    `target_start`, or return None when nothing would change.

    Pure position math, deliberately split out of the widget/undo wiring so
    the ordering rules can be tested without a window.

    The single video track cannot hold overlapping clips, so `target_start`
    is resolved to the nearest *cut point*: t=0, or an edge of one of the
    other clips once this clip has been pulled out of the sequence. The
    layout is then rebuilt in one pass:

    1. Pull the moving clip out; clips that sat after it slide left by its
       length, closing the gap it vacated.
    2. Collect the cut points of that adjusted sequence.
    3. Snap the request to the nearest cut point. On an exact tie the
       earlier (smaller) position wins, so the result never depends on
       iteration order.
    4. Open a gap of the clip's length at that cut point by pushing the
       clips at or after it back to the right, and drop the clip in.

    Clips that do not move keep their spacing relative to each other, so
    deliberate gaps elsewhere in the sequence survive the operation.
    """
    clip = next((c for c in clips if c.id == clip_id), None)
    if clip is None:
        return None
    target_start = max(0.0, target_start)
    length = clip.timeline_length
    old = clip.timeline_start

    # Step 1 + 2: the sequence with this clip pulled out, and its cut points.
    adjusted: list[tuple[Clip, float]] = []
    cut_points: list[float] = [0.0]
    for c in clips:
        if c.id == clip_id:
            continue
        ns = c.timeline_start - (length if c.timeline_start > old else 0.0)
        ns = max(0.0, ns)
        adjusted.append((c, ns))
        cut_points.append(ns)
        cut_points.append(ns + c.timeline_length)

    # Step 3: nearest cut point, earlier one on a tie.
    target = min(cut_points, key=lambda b: (abs(b - target_start), b))
    if abs(target - old) < _CUT_EPS:
        # Same cut point it already occupies, so the effective layout is
        # unchanged: no mutation and no undo entry.
        return None

    # Step 4: reopen a gap of `length` at the target and place the clip.
    plan = {clip_id: target}
    for c, ns in adjusted:
        if ns >= target - _CUT_EPS:
            ns += length
        plan[c.id] = max(0.0, ns)
    return plan


def plan_close_gap_left(
    clips: list[Clip],
    clip_id: str,
) -> dict[str, float] | None:
    """Work out where every visual clip lands when the empty gap immediately
    before `clip_id` is closed, or return None when there is no gap.

    Pure position math, split out of the widget/undo wiring the same way
    `plan_ripple_move` is, so the rule can be tested without a window.

    The rule is deliberately narrow: exactly the one gap in front of the
    clip is removed, and the clip plus everything after it translates left
    by that amount. Relative spacing inside that suffix is preserved, so a
    deliberate gap further along the sequence survives untouched, and clips
    before the selected one never move.
    """
    ordered = sort_clips(clips)
    idx = next((i for i, c in enumerate(ordered) if c.id == clip_id), None)
    if idx is None:
        return None
    prev_end = ordered[idx - 1].timeline_end if idx > 0 else 0.0
    gap = ordered[idx].timeline_start - prev_end
    if gap <= _CUT_EPS:
        # Already butted against the previous clip (or against t=0). No
        # mutation and no undo entry, and float noise below the shared
        # tolerance is not a gap.
        return None
    return {
        c.id: (c.timeline_start - gap if i >= idx else c.timeline_start)
        for i, c in enumerate(ordered)
    }


def plan_ripple_delete(
    clips: list[Clip],
    clip_id: str,
) -> dict[str, float] | None:
    """Work out where the surviving visual clips land when `clip_id` is
    deleted and the time it occupied is closed, or return None when there
    is no such clip.

    The rule is exactly one subtraction: only the deleted clip's own
    occupied duration leaves the timeline, so every clip that started after
    it translates left by that duration and nothing else is renegotiated.
    Gaps that were not part of the removed span - a leading gap in front of
    the deleted clip, or any gap between later clips - survive translated,
    never collapsed.

    The deleted clip is absent from the returned plan; deleting the only
    clip therefore yields an empty (but not None) plan.
    """
    clip = next((c for c in clips if c.id == clip_id), None)
    if clip is None:
        return None
    length = clip.timeline_length
    old = clip.timeline_start
    return {
        c.id: (max(0.0, c.timeline_start - length)
               if c.timeline_start > old + _CUT_EPS else c.timeline_start)
        for c in clips
        if c.id != clip_id
    }


# ── Inline icon painters for transport / zoom buttons ──────────────────────
# Avoiding an external icon file keeps the install footprint small and lets
# icons inherit the current palette color on hover. The shapes match the
# stroke-style icons in the reference design.
def _paint_icon(btn: QToolButton, kind: str) -> None:
    class _IconRenderer(QWidget):
        def __init__(self, host: QToolButton, which: str) -> None:
            super().__init__(host)
            self._which = which
            self.setFixedSize(host.size())
            self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
            self.raise_()

        def paintEvent(self, _ev) -> None:  # noqa: ANN001
            p = QPainter(self)
            p.setRenderHint(QPainter.Antialiasing, True)
            c = btn.palette().color(btn.foregroundRole())
            if not btn.isEnabled():
                c = QColor(theme.TEXT_3)
            cx, cy = self.width() / 2, self.height() / 2
            if self._which == "play":
                p.setPen(Qt.NoPen)
                p.setBrush(c)
                p.drawPolygon([
                    QPoint(int(cx - 5), int(cy - 6)),
                    QPoint(int(cx - 5), int(cy + 6)),
                    QPoint(int(cx + 7), int(cy)),
                ])
            elif self._which == "pause":
                p.setPen(Qt.NoPen); p.setBrush(c)
                p.drawRect(int(cx - 5), int(cy - 6), 3, 12)
                p.drawRect(int(cx + 2), int(cy - 6), 3, 12)
            elif self._which == "rewind":
                p.setPen(Qt.NoPen); p.setBrush(c)
                p.drawRect(int(cx - 8), int(cy - 6), 2, 12)
                p.drawPolygon([
                    QPoint(int(cx + 5), int(cy - 6)),
                    QPoint(int(cx + 5), int(cy + 6)),
                    QPoint(int(cx - 5), int(cy)),
                ])
            elif self._which == "end":
                p.setPen(Qt.NoPen); p.setBrush(c)
                p.drawRect(int(cx + 6), int(cy - 6), 2, 12)
                p.drawPolygon([
                    QPoint(int(cx - 5), int(cy - 6)),
                    QPoint(int(cx - 5), int(cy + 6)),
                    QPoint(int(cx + 5), int(cy)),
                ])
            elif self._which == "minus":
                pen = QPen(c, 1.8); p.setPen(pen)
                p.drawLine(int(cx - 5), int(cy), int(cx + 5), int(cy))
            elif self._which == "plus":
                pen = QPen(c, 1.8); p.setPen(pen)
                p.drawLine(int(cx - 5), int(cy), int(cx + 5), int(cy))
                p.drawLine(int(cx), int(cy - 5), int(cx), int(cy + 5))
            elif self._which in ("volume", "volume-muted"):
                p.setPen(QPen(c, 1.5))
                p.setBrush(Qt.NoBrush)
                p.drawRect(int(cx - 8), int(cy - 3), 4, 6)
                p.setBrush(c)
                p.drawPolygon([
                    QPoint(int(cx - 4), int(cy - 4)),
                    QPoint(int(cx + 1), int(cy - 7)),
                    QPoint(int(cx + 1), int(cy + 7)),
                    QPoint(int(cx - 4), int(cy + 4)),
                ])
                p.setBrush(Qt.NoBrush)
                if self._which == "volume-muted":
                    p.drawLine(int(cx + 4), int(cy - 4), int(cx + 9), int(cy + 4))
                    p.drawLine(int(cx + 9), int(cy - 4), int(cx + 4), int(cy + 4))
                else:
                    p.drawArc(QRect(int(cx - 1), int(cy - 7), 13, 14), -55 * 16, 110 * 16)
            elif self._which in ("fullscreen", "exitfullscreen"):
                pen = QPen(c, 1.6)
                p.setPen(pen)
                inset = 2 if self._which == "fullscreen" else 5
                edge = 8 if self._which == "fullscreen" else 5
                # Four right-angle corners; the tighter exit glyph indicates
                # that the preview can be returned to its window.
                for sx, sy in ((-1, -1), (1, -1), (-1, 1), (1, 1)):
                    x = int(cx + sx * edge)
                    y = int(cy + sy * 6)
                    p.drawLine(x, y, x - sx * (edge - inset), y)
                    p.drawLine(x, y, x, y - sy * (6 - inset))
            p.end()

    renderer = _IconRenderer(btn, kind)
    renderer.show()
    btn._icon_renderer = renderer  # keep a reference + for swap on toggle


def _make_transport_btn(kind: str, tooltip: str) -> QToolButton:
    btn = QToolButton()
    btn.setFixedSize(30, 28)
    btn.setCursor(Qt.PointingHandCursor)
    btn.setToolTip(tooltip)
    btn.setAutoRaise(True)
    _paint_icon(btn, kind)
    return btn


def _make_zoom_btn(kind: str, tooltip: str) -> QToolButton:
    btn = QToolButton()
    btn.setFixedSize(24, 24)
    btn.setCursor(Qt.PointingHandCursor)
    btn.setToolTip(tooltip)
    btn.setAutoRaise(True)
    _paint_icon(btn, kind)
    return btn


def _swap_btn_icon(btn: QToolButton, kind: str) -> None:
    """Re-render the embedded icon (used when Play ↔ Pause)."""
    old = getattr(btn, "_icon_renderer", None)
    if old is not None:
        old.setParent(None)
        old.deleteLater()
    _paint_icon(btn, kind)


# ── Subtitle preview: convert text into a QPainterPath of glyph outlines ──
def _build_subtitle_path(text: str, font: QFont) -> QPainterPath:
    """Build a multi-line, horizontally-centered glyph path. Each line is
    laid out on its own baseline using the font's line spacing so
    preview wrapping matches the exported burn-in."""
    from PySide6.QtGui import QFontMetricsF
    path = QPainterPath()
    fm = QFontMetricsF(font)
    line_h = fm.lineSpacing()
    ascent = fm.ascent()
    lines = text.split("\n")
    # Measure widest line so we can align each within a common box.
    widest = max((fm.horizontalAdvance(l) for l in lines), default=0.0)
    for i, line in enumerate(lines):
        if not line:
            continue
        line_w = fm.horizontalAdvance(line)
        x = (widest - line_w) / 2.0
        y = ascent + i * line_h
        path.addText(x, y, font, line)
    return path


# ── Subtitle font helpers ─────────────────────────────────────────────────
# Popular, broadly-recognized families plus safe Linux fallbacks. The
# style dialog filters this list to what's actually installed so the user
# never picks a font that renders as ".notdef" boxes.
_SUBTITLE_FONT_CANDIDATES = [
    "Arial",
    "Helvetica",
    "Liberation Sans",
    "DejaVu Sans",
    "Roboto",
    "Open Sans",
    "Noto Sans",
    "Inter",
    "Cantarell",
    "Verdana",
    "Tahoma",
    "Trebuchet MS",
    "Georgia",
    "Times New Roman",
    "Liberation Serif",
    "DejaVu Serif",
    "Courier New",
    "Liberation Mono",
    "JetBrains Mono",
    "Impact",
    "Comic Sans MS",
]


def available_subtitle_fonts() -> list[str]:
    """Return the subset of _SUBTITLE_FONT_CANDIDATES actually installed.

    Exposed at module scope so both the style dialog and export-path
    font-fallback can share the same list — keeps preview and burn-in in
    visual lockstep."""
    installed = set(QFontDatabase.families())
    picks = [name for name in _SUBTITLE_FONT_CANDIDATES if name in installed]
    # Always guarantee at least one choice — fall back to the app default.
    return picks or [QApplication.font().family()]


# --- confirmed-crop preview visualization ------------------------------
#
# Read-only companion to the interactive CropOverlay: once a crop is
# committed and the editor is closed, the preview keeps showing the whole
# source frame and darkens only what the crop will discard. Purely a
# foreground paint - no scene geometry, no player and no model is touched.

# Dark enough to read as "this is going away" while still leaving the
# discarded content legible as context.
_CROP_MATTE_COLOR = QColor(theme.CROP_MATTE)
_CROP_MATTE_COLOR.setAlpha(175)
# The same accent CropOverlay draws its handles and rect in, so the
# committed frame and the editable one read as the same object.
_CROP_ACCENT_COLOR = QColor(theme.CROP_ACCENT)
_CROP_PILL_BG_COLOR = QColor(theme.CROP_PILL_BG)
_CROP_PILL_BG_COLOR.setAlpha(210)
# Cosmetic: the pen width is in device pixels, so fitInView's scale (which
# is ~0.33 at 640px for a 1920px source) cannot thin or fatten the line.
_CROP_BORDER_PEN = QPen(_CROP_ACCENT_COLOR, 1.5)
_CROP_BORDER_PEN.setCosmetic(True)
_CROP_PILL_INSET = 8.0
_CROP_PILL_PAD_X = 7.0
_CROP_PILL_PAD_Y = 3.0
_CROP_PILL_RADIUS = 4.0
# Below this the rect is full-frame for display purposes. Generous enough
# to absorb float noise from an externally-authored rect, far tighter than
# any crop a user could produce by dragging.
_CROP_FULL_FRAME_EPS = 1e-6


def crop_badge_label(preset_name: str) -> str:
    """The compact pill text for a committed preset.

    Delegates to the crop registry's own ``compact_preset_label`` so there
    is exactly one preset parser. The only divergence is the fallback: the
    toolbar says "Actif" (answering "is there a crop?"), while a badge
    sitting inside the crop rectangle already establishes that, so it just
    names the operation - "Recadrage".
    """
    label = compact_preset_label(preset_name)
    return "Recadrage" if label == "Actif" else label


def _effective_crop_rect(
    rect: tuple[float, float, float, float] | None,
) -> tuple[float, float, float, float] | None:
    """``rect`` as a drawable crop, or ``None`` if there is nothing to show.

    Rejects the full frame - the UI canonicalizes it to ``None`` but an
    externally-built ``Clip`` may carry ``(0,0,1,1)`` - along with
    degenerate and non-finite geometry. Presentation refuses to guess:
    a wrong matte is a confident lie about framing.
    """
    if rect is None:
        return None
    try:
        x, y, w, h = (float(v) for v in rect)
    except (TypeError, ValueError):
        return None
    if not all(math.isfinite(v) for v in (x, y, w, h)):
        return None
    if w <= 0.0 or h <= 0.0:
        return None
    if (
        x <= _CROP_FULL_FRAME_EPS and y <= _CROP_FULL_FRAME_EPS
        and w >= 1.0 - _CROP_FULL_FRAME_EPS and h >= 1.0 - _CROP_FULL_FRAME_EPS
    ):
        return None
    return (x, y, w, h)


def _crop_matte_regions(source: QRectF, crop: QRectF) -> list[QRectF]:
    """The four non-overlapping bands of ``source`` outside ``crop``.

    Painting bands rather than a filled path minus a hole keeps the crop
    interior at exactly full brightness: no seam, no double-coverage and
    no alpha accumulating where two rectangles would otherwise meet.
    """
    bands = (
        QRectF(source.left(), source.top(),
               source.width(), crop.top() - source.top()),
        QRectF(source.left(), crop.bottom(),
               source.width(), source.bottom() - crop.bottom()),
        QRectF(source.left(), crop.top(),
               crop.left() - source.left(), crop.height()),
        QRectF(crop.right(), crop.top(),
               source.right() - crop.right(), crop.height()),
    )
    return [r for r in bands if r.width() > 0.0 and r.height() > 0.0]


class VideoView(QGraphicsView):
    clicked = Signal()
    contextMenuRequestedAt = Signal(object)   # QPoint (global)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._scene = QGraphicsScene(self)
        self.setScene(self._scene)
        self.setRenderHints(QPainter.SmoothPixmapTransform)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setFrameShape(QFrame.NoFrame)
        self.setObjectName("PreviewVideoView")
        self.setBackgroundBrush(QBrush(QColor(theme.PREVIEW_BG)))
        self.setAlignment(Qt.AlignCenter)

        self.video_item = QGraphicsVideoItem()
        self.video_item.setSize(QSizeF(640, 360))
        self._scene.addItem(self.video_item)
        # Pixmap item shown in place of the video item when the current clip
        # is a still image. Starts hidden so the normal video path is
        # unaffected until the user adds an image clip.
        self.pixmap_item = QGraphicsPixmapItem()
        self.pixmap_item.setVisible(False)
        self.pixmap_item.setTransformationMode(Qt.SmoothTransformation)
        self._scene.addItem(self.pixmap_item)
        # Subtitle overlay — two stacked path items so the outline is
        # drawn OUTSIDE the glyphs (not straddling them the way a single
        # QGraphicsSimpleTextItem pen did, which gave letters a
        # wireframe/hollow look). Lives in scene coords (native-video
        # pixels) so on-screen size matches what libass burns in when we
        # pass `original_size=WxH` to ffmpeg's subtitles filter.
        self.sub_outline = QGraphicsPathItem()
        self.sub_outline.setZValue(20)
        self.sub_outline.setVisible(False)
        self._scene.addItem(self.sub_outline)
        self.sub_fill = QGraphicsPathItem()
        self.sub_fill.setZValue(21)
        self.sub_fill.setPen(Qt.NoPen)
        self.sub_fill.setVisible(False)
        self._scene.addItem(self.sub_fill)
        self._scene.setSceneRect(QRectF(0, 0, 640, 360))
        # Confirmed-crop presentation state. Deliberately immutable data
        # only - a normalized rect and a finished string. The view never
        # learns what a Clip is, so paint can never resolve the wrong one.
        self._crop_rect: tuple[float, float, float, float] | None = None
        self._crop_label: str = ""

    def video_output(self) -> QGraphicsVideoItem:
        return self.video_item

    def set_video_visible(self, visible: bool) -> None:
        self.video_item.setVisible(bool(visible))
        if visible:
            self.pixmap_item.setVisible(False)

    def show_image(self, pixmap: QPixmap, native_w: int, native_h: int) -> None:
        """Swap the preview to a still image at (`native_w`, `native_h`)."""
        self.video_item.setVisible(False)
        scaled = pixmap.scaled(
            native_w, native_h,
            Qt.IgnoreAspectRatio, Qt.SmoothTransformation,
        ) if pixmap.width() != native_w or pixmap.height() != native_h else pixmap
        self.pixmap_item.setPixmap(scaled)
        self.pixmap_item.setPos(0, 0)
        self.pixmap_item.setVisible(True)

    def hide_image(self) -> None:
        self.pixmap_item.setVisible(False)

    def set_subtitle_cue(self, text: str, style: dict) -> None:
        """Render `text` in the live subtitle overlay using `style` (see
        SubtitleStyleDialog for the dict shape). Empty `text` hides the
        overlay. Matches the export path that ships `original_size=WxH`
        to libass, so on-screen font size == exported pixel height."""
        if not text:
            self.sub_outline.setVisible(False)
            self.sub_fill.setVisible(False)
            return

        font = QFont(style.get("font_family") or "Arial")
        font.setPixelSize(max(8, int(style.get("font_size", 36))))
        font.setBold(True)
        # Match libass's default leading so multi-line preview spacing
        # lines up with the exported burn-in.
        font.setLetterSpacing(QFont.PercentageSpacing, 100.0)

        path = _build_subtitle_path(text, font)

        fill = QColor(style.get("primary_color", "#FFFFFF"))
        outline = QColor(style.get("outline_color", "#000000"))
        outline_width = max(0, int(style.get("outline", 2)))

        self.sub_fill.setPath(path)
        self.sub_fill.setBrush(QBrush(fill if fill.isValid() else QColor("white")))

        self.sub_outline.setPath(path)
        self.sub_outline.setBrush(QBrush(outline if outline.isValid() else QColor("black")))
        # Draw a 2× thick stroke, filled with the outline color, behind
        # the fill layer — the fill then covers the inner half so only
        # the outer rim of the stroke remains visible.
        pen = QPen(outline if outline.isValid() else QColor("black"),
                   outline_width * 2)
        pen.setJoinStyle(Qt.RoundJoin)
        pen.setCapStyle(Qt.RoundCap)
        self.sub_outline.setPen(pen if outline_width > 0 else Qt.NoPen)

        # Horizontal center; vertical either top-padded or bottom-padded.
        scene_rect = self._scene.sceneRect()
        br = self.sub_fill.boundingRect()
        x = scene_rect.left() + (scene_rect.width() - br.width()) / 2.0
        # 6% of the video height is a comfortable safe-margin.
        margin = max(12.0, scene_rect.height() * 0.06)
        if style.get("position", "bottom") == "top":
            y = scene_rect.top() + margin - br.top()
        else:
            y = scene_rect.bottom() - br.height() - margin - br.top()
        self.sub_fill.setPos(x, y)
        self.sub_outline.setPos(x, y)
        self.sub_fill.setVisible(True)
        self.sub_outline.setVisible(outline_width > 0)

    def hide_subtitle(self) -> None:
        self.sub_outline.setVisible(False)
        self.sub_fill.setVisible(False)

    # --- confirmed crop indicator ------------------------------------

    def set_crop_indicator(
        self,
        crop_rect: tuple[float, float, float, float] | None,
        label: str = "",
    ) -> None:
        """Show ``crop_rect`` (normalized source coords) as a confirmed crop.

        ``None`` - and anything that is not an effective crop - clears the
        indicator. Repainting is skipped when nothing actually changed:
        the playhead-driven preview sync calls this on every timer tick.
        """
        rect = _effective_crop_rect(crop_rect)
        text = str(label) if rect is not None else ""
        if (rect, text) == (self._crop_rect, self._crop_label):
            return
        self._crop_rect = rect
        self._crop_label = text
        self.viewport().update()

    def crop_indicator_rect(self) -> tuple[float, float, float, float] | None:
        return self._crop_rect

    def crop_indicator_label(self) -> str:
        return self._crop_label

    def crop_indicator_geometry(self) -> tuple[QRectF, QRectF] | None:
        """``(source, crop)`` in viewport pixels, or ``None`` if not drawable.

        Both the video item and the image item are laid out at the scene
        origin at native size (see ``set_native_size`` / ``show_image``),
        so the scene rect *is* the displayed source rectangle - the same
        rectangle the normalized crop is expressed against, for video and
        stills alike. Computed fresh from the live view transform so a
        resize or refit needs no cache invalidation.
        """
        norm = self._crop_rect
        if norm is None:
            return None
        source = self._scene.sceneRect()
        if source.isEmpty():
            return None
        x, y, w, h = norm
        crop_scene = QRectF(
            source.left() + x * source.width(),
            source.top() + y * source.height(),
            w * source.width(), h * source.height(),
        )
        transform: QTransform = self.viewportTransform()
        source_vp = transform.mapRect(source)
        crop_vp = transform.mapRect(crop_scene).intersected(source_vp)
        if crop_vp.width() <= 0.0 or crop_vp.height() <= 0.0:
            return None
        return source_vp, crop_vp

    def crop_pill_rect(self, crop_vp: QRectF) -> QRectF | None:
        """Where the ratio pill goes inside ``crop_vp``, or ``None``.

        Suppressed rather than shrunk when the crop is too small: an
        illegible badge is worse than the matte and border alone, which
        already say everything the pill would.
        """
        if not self._crop_label:
            return None
        metrics = QFontMetricsF(self._crop_pill_font())
        w = metrics.horizontalAdvance(self._crop_label) + _CROP_PILL_PAD_X * 2
        h = metrics.height() + _CROP_PILL_PAD_Y * 2
        if (crop_vp.width() < w + _CROP_PILL_INSET * 2
                or crop_vp.height() < h + _CROP_PILL_INSET * 2):
            return None
        return QRectF(
            crop_vp.left() + _CROP_PILL_INSET,
            crop_vp.top() + _CROP_PILL_INSET, w, h,
        )

    def _crop_pill_font(self) -> QFont:
        font = QFont(self.font())
        font.setBold(True)
        return font

    def drawForeground(self, painter: QPainter, rect: QRectF) -> None:
        super().drawForeground(painter, rect)
        geometry = self.crop_indicator_geometry()
        if geometry is None:
            return
        source_vp, crop_vp = geometry
        painter.save()
        try:
            # Viewport pixels, not scene pixels: matte edges, line width,
            # pill padding and font size must not scale with fitInView.
            painter.resetTransform()
            painter.setOpacity(1.0)
            painter.setRenderHint(QPainter.Antialiasing, True)
            painter.setPen(Qt.NoPen)
            painter.setBrush(QBrush(_CROP_MATTE_COLOR))
            for band in _crop_matte_regions(source_vp, crop_vp):
                painter.drawRect(band)
            painter.setBrush(Qt.NoBrush)
            painter.setPen(_CROP_BORDER_PEN)
            painter.drawRect(crop_vp)
            pill = self.crop_pill_rect(crop_vp)
            if pill is not None:
                painter.setPen(Qt.NoPen)
                painter.setBrush(QBrush(_CROP_PILL_BG_COLOR))
                painter.drawRoundedRect(
                    pill, _CROP_PILL_RADIUS, _CROP_PILL_RADIUS,
                )
                painter.setFont(self._crop_pill_font())
                painter.setPen(QPen(_CROP_ACCENT_COLOR))
                painter.drawText(pill, Qt.AlignCenter, self._crop_label)
        finally:
            painter.restore()

    def set_native_size(self, width: int, height: int) -> None:
        self.video_item.setSize(QSizeF(width, height))
        self._scene.setSceneRect(QRectF(0, 0, width, height))
        self._fit()

    def _fit(self) -> None:
        if not self._scene.sceneRect().isEmpty():
            self.fitInView(self._scene.sceneRect(), Qt.KeepAspectRatio)

    def resizeEvent(self, event) -> None:  # noqa: ANN001
        super().resizeEvent(event)
        self._fit()

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.LeftButton:
            self.clicked.emit()
            event.accept()
            return
        super().mousePressEvent(event)

    def contextMenuEvent(self, event) -> None:  # noqa: ANN001
        self.contextMenuRequestedAt.emit(event.globalPos())
        event.accept()


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle(f"{APP_DISPLAY_NAME} v{__version__}")
        # Frameless with our own chrome — matches the cove-nexus /
        # cove-video-downloader window style.
        self.setWindowFlag(Qt.FramelessWindowHint, True)
        self.setAttribute(Qt.WA_TranslucentBackground, False)
        self.resize(1440, 900)
        self.setMinimumSize(1100, 720)
        if ICON_PATH.exists():
            self.setWindowIcon(QIcon(str(ICON_PATH)))
        self._resizer = FramelessResizer(self)
        # Visible SE-corner resize grip so the user has a discoverable
        # affordance to grab. FramelessResizer handles invisible edge drag.
        self._size_grip = QSizeGrip(self)
        self._size_grip.setFixedSize(16, 16)
        self._size_grip.raise_()

        self._assets: dict[str, MediaAsset] = {}
        # Source QPixmap for each image asset — loaded once on import and
        # reused for both the preview overlay and the timeline clip thumb.
        self._image_pixmaps: dict[str, QPixmap] = {}
        self._clips: list[Clip] = []
        self._thumb_threads: dict[str, QThread] = {}
        self._thumb_workers: dict[str, object] = {}
        self._wave_threads: dict[str, QThread] = {}
        self._wave_workers: dict[str, object] = {}
        # One waveform worker per added-audio entry (keyed by entry id).
        self._added_wave_threads: dict[str, QThread] = {}
        self._added_wave_workers: dict[str, object] = {}
        self._export_thread: QThread | None = None
        self._export_worker = None
        # The export run this window has stopped answering to, if any.
        #
        # Opening a project does not stop a running export - it never has -
        # but it does replace the session that export belongs to, and its
        # callbacks carry progress, log lines, a completion summary and a
        # "Show in folder" target for a file the incoming timeline never
        # produced. Disconnecting the worker at the swap would not be
        # enough on its own: a signal already queued is delivered whatever
        # happens to the connection afterwards, so ownership is checked
        # when each callback *runs*.
        #
        # One slot is enough. Only a live run is ever disowned (see
        # `_apply_project_state`), and a second one can only exist once the
        # first thread has finished and released the export controls - by
        # which time the first run has no callbacks left to deliver.
        self._disowned_export = None
        # Output of the most recent *successful* export, and nothing else -
        # the only thing "Show in folder" needs. Cleared when a new export
        # starts so the action can never point at a previous run's file.
        self._last_export_output: Path | None = None
        self._download_dialog: DownloadVideoDialog | None = None
        self._update_mode = updater.detect_distribution_mode()
        self._update_check_thread: QThread | None = None
        self._update_check_worker = None
        self._update_check_automatic = False
        self._update_download_thread: QThread | None = None
        self._update_download_worker = None
        self._update_progress_dialog: UpdateDownloadDialog | None = None
        self._update_timer: QTimer | None = None
        self._preview_fullscreen_dialog: QDialog | None = None
        self._preview_fullscreen_crop_overlay_visible = False
        self._preview_master_volume = 1.0
        self._preview_muted = False
        # List of added-audio clips on the mix track; each has its own player.
        self._added_audios: list[AddedAudio] = []
        self._added_players: dict[str, QMediaPlayer] = {}
        self._added_outputs: dict[str, QAudioOutput] = {}
        self._preview_clip_id: str = ""
        self._region_export_range: tuple[float, float] | None = None
        # Subtitle library. Zero or more loaded SRT/VTT files; at most one
        # may be `active` and gets burned in on export.
        self._subs: list[SubtitleTrack] = []

        # Thumbnail/waveform threads that outlived a project swap's join
        # budget, held as (thread, worker) until they really finish. See
        # `_stop_media_workers`.
        self._retired_media: list[tuple[QThread, object]] = []

        # Where "Save Project" writes. None until the session has been
        # saved once or opened from a file; Save then behaves as Save As.
        # Only ever advanced *after* a save or load has fully succeeded, so
        # a failed or cancelled dialog can never repoint it at a file that
        # does not hold this session.
        self._current_project_path: Path | None = None

        # Undo / redo stacks — each entry is a full state snapshot. A new
        # snapshot (user action) clears the redo stack, same as Photoshop.
        self._undo_stack: list[dict] = []
        self._redo_stack: list[dict] = []
        self._undo_limit: int = 80

        # Crop edit session. While one is open the crop overlay holds a
        # *draft*: nothing is written to the clip until Confirm. The owner
        # is pinned by id rather than by object because undo/redo swap in
        # clones, and a stale reference would commit into an orphan. The
        # session-start values are the cancel snapshot; the overlay itself
        # cannot serve as one because the draft mutates it in place.
        self._crop_edit_clip_id: str = ""
        self._crop_edit_start_rect: tuple[float, float, float, float] | None = None
        self._crop_edit_start_preset: str = FREE_PRESET
        # Set while the lifecycle unchecks the Crop button itself, so the
        # button-off handler does not read that as a user cancel and undo
        # the commit that just happened.
        self._crop_finalizing: bool = False

        # Hardware encoder probing plumbing. Never touched on the GUI
        # thread: `_start_encoder_probe` hands the real ffmpeg probes to a
        # worker and the results come back queued.
        self._encoder_probe_thread: QThread | None = None
        self._encoder_probe_worker: HardwareProbeWorker | None = None
        # Empty until the background probe reports. An encoder missing from
        # here is *unknown*, not unavailable - see
        # `_hardware_capability_for_current_format`.
        self._encoder_caps: dict[str, bool] = {}
        self._nvenc_available = False
        self._amf_available = False
        self._encoder_probe_pending = True

        self._build_ui()
        self._install_shortcuts()
        self._update_controls_enabled()
        self._check_ffmpeg()
        self._start_encoder_probe()
        self.setAcceptDrops(True)
        self._init_auto_updates()

    # --- frameless window helpers -------------------------------------

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        # Reposition the SE-corner QSizeGrip on every resize so it stays
        # pinned to the bottom-right of the window.
        s = self._size_grip.sizeHint()
        self._size_grip.move(self.width() - s.width(), self.height() - s.height())
        # Keep the rounded-corner mask (non-Windows fallback) in step with
        # the new size, so no stale region from the old one survives.
        if getattr(self, "_chrome_applied", False):
            self._update_corner_mask()

    def _toggle_maximize(self) -> None:
        if self.isMaximized():
            self.showNormal()
        else:
            self.showMaximized()

    def changeEvent(self, event) -> None:  # noqa: ANN001
        if event.type() == QEvent.WindowStateChange:
            if hasattr(self, "titlebar"):
                self.titlebar.set_maximized(self.isMaximized())
            # Square corners while maximized / fullscreen, rounded when
            # restored.
            if getattr(self, "_chrome_applied", False):
                self._update_corner_mask()
        super().changeEvent(event)

    def showEvent(self, event) -> None:  # noqa: ANN001
        super().showEvent(event)
        # The native Windows chrome needs a real HWND, so it is applied here
        # rather than in __init__ where winId() has nothing to hand back.
        # Once is enough: the DWM keeps the preference for the window's life.
        if not getattr(self, "_chrome_applied", False):
            self._chrome_applied = True
            self._apply_windows_chrome()
        # Non-Windows platforms round via a widget mask, which must track the
        # current window size and state.
        self._update_corner_mask()

    def _dwm_set_window_attribute(self):  # noqa: ANN201
        """The Windows `DwmSetWindowAttribute` entry point.

        Split out from `_apply_windows_chrome` so the native call can be
        recorded in tests without a Windows host; `ctypes.windll` only
        exists on Windows, so this is never reached elsewhere."""
        import ctypes

        return ctypes.windll.dwmapi.DwmSetWindowAttribute

    def _apply_windows_chrome(self) -> None:
        """Round the window corners and draw a subtle border using the
        Windows 11 DWM. No-op on other platforms and on Windows builds
        without these attributes; the QSS border remains either way."""
        if sys.platform != "win32":
            return
        try:
            import ctypes

            dwm = self._dwm_set_window_attribute()
            handle = int(self.winId())
            if not handle:
                return
            hwnd = ctypes.c_void_p(handle)
            pref = ctypes.c_int(DWMWCP_ROUND)
            dwm(hwnd, DWMWA_WINDOW_CORNER_PREFERENCE,
                ctypes.pointer(pref), ctypes.sizeof(pref))
            border = ctypes.c_uint(_colorref_from_hex(theme.BORDER_HI))
            dwm(hwnd, DWMWA_BORDER_COLOR,
                ctypes.pointer(border), ctypes.sizeof(border))
        except Exception:  # noqa: BLE001 - cosmetic only; never block startup
            pass

    def _update_corner_mask(self) -> None:
        """Rounded-corner fallback for platforms without the Windows DWM.

        Clips the frameless top-level window to a rounded rect via a widget
        mask, which uniformly rounds the titlebar, body and status bar.
        Windows rounds natively instead, so this is a no-op there - running
        both would fight the DWM. The mask is dropped while maximized or
        fullscreen so the window fills its allocation with square corners
        like any other app."""
        if sys.platform == "win32":
            return
        if self.isMaximized() or self.isFullScreen():
            self.clearMask()
            return
        r = self.rect()
        if r.width() <= 0 or r.height() <= 0:
            return
        path = QPainterPath()
        path.addRoundedRect(
            float(r.x()), float(r.y()), float(r.width()), float(r.height()),
            WINDOW_CORNER_RADIUS, WINDOW_CORNER_RADIUS,
        )
        self.setMask(QRegion(path.toFillPolygon().toPolygon()))

    # --- shortcuts -----------------------------------------------------

    def _install_shortcuts(self) -> None:
        QShortcut(QKeySequence.Open, self).activated.connect(self._on_open_project)
        QShortcut(QKeySequence.Save, self).activated.connect(self._on_save_project)
        QShortcut(QKeySequence("Ctrl+Shift+S"), self).activated.connect(
            self._on_save_project_as)
        QShortcut(QKeySequence.Undo, self).activated.connect(self._undo)
        QShortcut(QKeySequence.Redo, self).activated.connect(self._redo)
        # Ctrl+Y as an explicit redo binding — QKeySequence.Redo is
        # Ctrl+Shift+Z on some platforms, Ctrl+Y on others.
        QShortcut(QKeySequence("Ctrl+Y"), self).activated.connect(self._redo)
        space = QShortcut(QKeySequence(Qt.Key_Space), self)
        space.setContext(Qt.ApplicationShortcut)
        space.activated.connect(self._toggle_play)
        # Frame step.
        QShortcut(QKeySequence(Qt.Key_Period), self).activated.connect(self._next_frame)
        QShortcut(QKeySequence(Qt.Key_Comma), self).activated.connect(self._prev_frame)
        # Jump to clip edges / sequence ends.
        QShortcut(QKeySequence(Qt.Key_Home), self).activated.connect(
            lambda: self.timeline.set_playhead(0.0),
        )
        QShortcut(QKeySequence(Qt.Key_End), self).activated.connect(
            lambda: self.timeline.set_playhead(self._total_playback_length()),
        )
        QShortcut(QKeySequence(Qt.Key_BracketLeft), self).activated.connect(self._jump_selected_clip_start)
        QShortcut(QKeySequence(Qt.Key_BracketRight), self).activated.connect(self._jump_selected_clip_end)
        QShortcut(QKeySequence("Alt+,"), self).activated.connect(self._jump_prev_clip_edge)
        QShortcut(QKeySequence("Alt+."), self).activated.connect(self._jump_next_clip_edge)
        # Merge adjacent clips (M = merge right, Shift+M = merge left).
        QShortcut(QKeySequence(Qt.Key_M), self).activated.connect(self._merge_with_next_clip)
        QShortcut(QKeySequence("Shift+M"), self).activated.connect(self._merge_with_previous_clip)
        # Esc cancels crop mode.
        esc = QShortcut(QKeySequence(Qt.Key_Escape), self)
        esc.activated.connect(self._on_escape_pressed)

    # --- scrollbar glue ------------------------------------------------

    def _on_timeline_scroll_range(self, max_px: int, page_px: int) -> None:
        sb = self.timeline_scrollbar
        sb.blockSignals(True)
        sb.setRange(0, max(0, max_px))
        sb.setPageStep(max(1, page_px))
        sb.setSingleStep(40)
        sb.blockSignals(False)
        # Always visible — disabled (grayed out) when there's nothing to
        # scroll, so the zoom cluster stays pinned right in the row
        # instead of stretching across an empty gap. VideoPad does the same.
        sb.setEnabled(max_px > 0)

    def _on_timeline_scroll_value(self, v: int) -> None:
        sb = self.timeline_scrollbar
        if sb.value() != v:
            sb.blockSignals(True)
            sb.setValue(v)
            sb.blockSignals(False)

    # --- zoom bar ------------------------------------------------------

    def _pps_to_slider(self, pps: float) -> int:
        """Map pixels-per-second (log-scale between PPS_MIN and PPS_MAX) to
        the slider's 0..100 integer range."""
        import math
        lo = self.timeline.PPS_MIN
        hi = self.timeline.PPS_MAX
        pps = max(lo, min(hi, pps))
        return int(round(100.0 * math.log(pps / lo) / math.log(hi / lo)))

    def _slider_to_pps(self, val: int) -> float:
        import math
        lo = self.timeline.PPS_MIN
        hi = self.timeline.PPS_MAX
        return lo * (hi / lo) ** (max(0, min(100, val)) / 100.0)

    def _on_zoom_slider_changed(self, val: int) -> None:
        new_pps = self._slider_to_pps(val)
        if abs(new_pps - self.timeline.pixels_per_second()) > 0.01:
            self.timeline.set_pixels_per_second(new_pps)

    def _sync_zoom_slider(self, pps: float) -> None:
        """Called when the timeline reports a zoom change from wheel or
        code. Updates the slider position without re-emitting valueChanged."""
        target = self._pps_to_slider(pps)
        if self.zoom_slider.value() != target:
            self.zoom_slider.blockSignals(True)
            self.zoom_slider.setValue(target)
            self.zoom_slider.blockSignals(False)

    def _zoom_in_clicked(self) -> None:
        self.timeline.set_pixels_per_second(self.timeline.pixels_per_second() * 1.25)

    def _zoom_out_clicked(self) -> None:
        self.timeline.set_pixels_per_second(self.timeline.pixels_per_second() / 1.25)

    # --- undo / redo --------------------------------------------------

    def _current_state_snap(self) -> dict:
        return {
            "clips": [c.clone() for c in self._clips],
            "selected_id": self.timeline.selected_id() if hasattr(self, "timeline") else "",
            # Position of the selected clip. `Clip.clone()` mints a fresh
            # id, so `selected_id` cannot survive the snapshot/restore
            # round trip; the index is parallel to `clips` and can.
            "selected_index": self._selected_clip_index(),
            "playhead": self.timeline.playhead() if hasattr(self, "timeline") else 0.0,
            "added_audios": [a.clone() for a in self._added_audios],
            "replace_audio": self.audio_replace_cb.isChecked() if hasattr(self, "audio_replace_cb") else False,
            "added_gain": self.audio_gain.value() if hasattr(self, "audio_gain") else 1.0,
            "orig_gain": self.orig_gain.value() if hasattr(self, "orig_gain") else 1.0,
        }

    def _selected_clip_index(self) -> int:
        if not hasattr(self, "timeline"):
            return -1
        sid = self.timeline.selected_id()
        return next(
            (i for i, c in enumerate(self._clips) if c.id == sid), -1,
        )

    def _snapshot(self) -> None:
        """Record the current state as an undo point. Any queued redo
        entries are discarded because we're branching off a new action."""
        self._undo_stack.append(self._current_state_snap())
        if len(self._undo_stack) > self._undo_limit:
            self._undo_stack.pop(0)
        self._redo_stack.clear()

    def _apply_state(self, snap: dict) -> None:
        self._clips = [c.clone() for c in snap["clips"]]
        self._restore_added_audios(snap.get("added_audios", []))
        for w, val in (
            (self.audio_replace_cb, snap["replace_audio"]),
        ):
            w.blockSignals(True); w.setChecked(bool(val)); w.blockSignals(False)
        for w, val in (
            (self.audio_gain, snap["added_gain"]),
            (self.orig_gain, snap["orig_gain"]),
        ):
            w.blockSignals(True); w.setValue(float(val)); w.blockSignals(False)

        self.timeline.set_clips(self._clips)
        self._refresh_added_audio_display()

        sid = snap["selected_id"] or (self._clips[0].id if self._clips else "")
        # Restored clips are clones with fresh ids, so the stored id never
        # resolves; re-point it at the same position instead. Without this
        # every restore leaves a dangling selection and silently disables
        # the clip-scoped tools, crop included.
        idx = snap.get("selected_index", -1)
        if 0 <= idx < len(self._clips):
            sid = self._clips[idx].id
        elif sid and not any(c.id == sid for c in self._clips):
            sid = self._clips[0].id if self._clips else ""
        if sid:
            self.timeline.select_clip(sid)
        self.timeline.set_playhead(snap["playhead"], emit=False)

        preview = next((c for c in self._clips if c.id == sid), None)
        if preview is None and self._clips:
            preview = self._clips[0]
        if preview is not None:
            self._set_preview_clip(preview)
        else:
            self._preview_clip_id = ""
            self.player.setSource(QUrl())
            self._sync_crop_indicator()
        # `_set_preview_clip()` refreshes the output gains, but the clipless
        # branch above doesn't — an audio-only timeline would keep the
        # pre-undo per-item added-audio gain on its live QAudioOutputs.
        self._update_audio_volumes()

        self._sync_selected_clip_ui()
        self._update_range_label()
        self._update_controls_enabled()
        # Re-sync the main player so the preview shows the right frame at
        # the restored playhead, not a stale one from before the undo.
        self._drive_main_player_from_playhead()

    def _undo(self) -> None:
        # Undo asks to move *backwards* through committed history, so an
        # open draft is discarded rather than auto-confirmed: committing it
        # first and immediately undoing something else would be baffling.
        # It also clears the session before `_apply_state` swaps in clones.
        self._cancel_crop_edit_for_history()
        if not self._undo_stack:
            self.status.showMessage("Rien à annuler.", 2000)
            return
        self._redo_stack.append(self._current_state_snap())
        snap = self._undo_stack.pop()
        self._apply_state(snap)
        self.status.showMessage("Action annulée.", 1500)

    def _redo(self) -> None:
        self._cancel_crop_edit_for_history()
        if not self._redo_stack:
            self.status.showMessage("Rien à rétablir.", 2000)
            return
        self._undo_stack.append(self._current_state_snap())
        if len(self._undo_stack) > self._undo_limit:
            self._undo_stack.pop(0)
        snap = self._redo_stack.pop()
        self._apply_state(snap)
        self.status.showMessage("Action rétablie.", 1500)

    def _cancel_crop_edit_for_history(self) -> None:
        """Drop any open crop draft before undo/redo replaces the clips."""
        if self._crop_edit_clip_id:
            self._finish_crop_edit(commit=False)

    def _cancel_crop_edit_for_region_change(self) -> None:
        """Drop any open crop draft before a region edit rebuilds the clips.

        Region delete and region crop replace the whole list: the owner can
        be dropped outright, and survivors are trimmed and shifted. Neither
        emits a selection change - `TimelineWidget.set_clips()` just clears
        a selected id that no longer resolves - so nothing else would close
        the editor, leaving the overlay live over stale geometry or a clip
        that is gone. Cancel rather than confirm: the gesture is a
        destructive timeline edit, not a request to apply a crop.
        """
        if self._crop_edit_clip_id:
            self._finish_crop_edit(commit=False)

    # --- project save / open ------------------------------------------

    def _stop_media_workers(self, wait_ms: int = 1500) -> None:
        """Cancel every thumbnail / waveform worker, join what stops, and
        empty the id-keyed registries.

        A worker sitting inside ``subprocess.run`` cannot honour
        ``quit()``: it only looks at its cancel flag once ffmpeg returns.
        So the join is allowed to time out - but the registry entry is
        still the only reference to that ``QThread``, and releasing a
        running QThread aborts the process. Anything that outlives the
        wait moves to ``_retired_media``, which holds the thread *and* its
        worker (the worker lives on that thread) until it really finishes.
        The registries themselves must come out clean either way: the
        incoming project keys its own workers by the same clip ids.

        ``wait_ms`` is one budget for the whole call, not one per worker.
        Waiting per worker made the cost linear in how many were stalled -
        opening a project behind a few dozen of them would have frozen the
        window for a minute. Each thread gets whatever is left of the
        budget; once it is spent the rest are retired immediately, which
        costs nothing and loses nothing because retirement keeps owning
        them until they stop.

        ``closeEvent`` runs an equivalent teardown of its own because it
        has to interleave the media workers with the export worker and the
        download dialog in a specific order; that ordering is load-bearing
        on shutdown and is deliberately left alone.
        """
        for workers in (self._thumb_workers, self._wave_workers,
                        self._added_wave_workers):
            for worker in list(workers.values()):
                try:
                    worker.cancel()
                except Exception:  # noqa: BLE001
                    pass
        deadline = time.monotonic() + max(0, wait_ms) / 1000.0
        for threads, workers in (
            (self._thumb_threads, self._thumb_workers),
            (self._wave_threads, self._wave_workers),
            (self._added_wave_threads, self._added_wave_workers),
        ):
            for key, thread in list(threads.items()):
                if thread.isRunning():
                    thread.quit()
                    remaining = int((deadline - time.monotonic()) * 1000)
                    if remaining <= 0 or not thread.wait(remaining):
                        self._retire_media_thread(thread, workers.get(key))
            threads.clear()
            workers.clear()

    def _retire_media_thread(self, thread: QThread, worker: object) -> None:
        """Hold a thread that would not stop in time, until it does."""
        entry = (thread, worker)
        self._retired_media.append(entry)
        thread.finished.connect(
            lambda t=thread: self._drop_retired_media(t), Qt.QueuedConnection,
        )
        # It may have finished between the timed-out wait and the connect,
        # in which case `finished` has already been emitted and would
        # never reach the slot above.
        if not thread.isRunning():
            self._drop_retired_media(thread)

    def _drop_retired_media(self, thread: QThread) -> None:
        self._retired_media = [
            entry for entry in self._retired_media if entry[0] is not thread
        ]

    def _project_state(self) -> project_io.ProjectState:
        """The authoritative user edit state of this session.

        Deliberately the live objects: ``project_io`` only reads them, and
        a defensive clone here would hide a serializer that mutated the
        session.
        """
        return project_io.ProjectState(
            assets=list(self._assets.values()),
            clips=list(self._clips),
            added_audios=list(self._added_audios),
            subtitles=list(self._subs),
            replace_added_audio=self.audio_replace_cb.isChecked(),
            added_gain=float(self.audio_gain.value()),
            original_gain=float(self.orig_gain.value()),
        )

    def _report_project_problem(self, headline: str, detail: object) -> None:
        """Report a save/open failure the way the app reports every other
        user-requested file operation that went wrong: a status line plus
        the detail in the log panel, and a modal because the user asked
        for this action and nothing happened.
        """
        text = str(detail)
        short = text.splitlines()[0][:160] if text else headline
        self.status.showMessage(f"{headline}: {short}", 8000)
        self.export_log.append(f"{headline}: {text}")
        _show_warning(self, headline, text)

    def open_startup_project(self, path: Path) -> None:
        """Open on the first event-loop pass, after the caller shows the window.

        A parented timer works on the minimum supported PySide6, and is
        destroyed with the window if the event loop has not delivered it.
        """
        timer = QTimer(self)
        timer.setSingleShot(True)

        def open_project() -> None:
            try:
                self._open_project_path(path)
            finally:
                timer.deleteLater()

        timer.timeout.connect(open_project)
        timer.start(0)

    def _refresh_window_title(self) -> None:
        path = self._current_project_path
        self.titlebar.title_lbl.setTextFormat(Qt.PlainText)
        if path is None:
            self.setWindowTitle(f"{APP_DISPLAY_NAME} v{__version__}")
            self.titlebar.title_lbl.setText(APP_DISPLAY_NAME)
            self.titlebar.title_lbl.setToolTip("")
        else:
            title = f"{path.name} — {APP_DISPLAY_NAME}"
            self.setWindowTitle(title)
            self.titlebar.title_lbl.setText(title)
            full_path = str(path)
            tooltip = (GuiQt.convertFromPlainText(full_path)
                       if GuiQt.mightBeRichText(full_path) else full_path)
            self.titlebar.title_lbl.setToolTip(tooltip)

    def _save_project_to(self, path: Path) -> bool:
        """Serialize the session to ``path``. Returns True on success.

        An open crop draft is committed first, through the ordinary crop
        lifecycle, so what the user can see on the preview is what lands
        in the file - saving a stale confirmed rect while a newer draft is
        on screen would silently discard the visible edit.
        """
        self._finish_crop_edit(commit=True)
        try:
            project_io.save_project(path, self._project_state())
        except (project_io.ProjectError, OSError) as exc:
            self._report_project_problem("Impossible d’enregistrer le projet", exc)
            return False
        self._current_project_path = path
        self._refresh_window_title()
        self.status.showMessage(f"Projet enregistré : {path.name}", 5000)
        return True

    def _on_save_project(self) -> None:
        if self._current_project_path is None:
            self._on_save_project_as()
            return
        self._save_project_to(self._current_project_path)

    def _on_save_project_as(self) -> None:
        suggested = str(
            self._current_project_path
            or Path.home() / f"untitled{project_io.PROJECT_EXT}",
        )
        out, _ = QFileDialog.getSaveFileName(
            self, "Enregistrer le projet sous…", suggested, PROJECT_FILTER,
        )
        if not out:
            return
        self._save_project_to(project_io.normalize_project_path(Path(out)))

    def _on_open_project(self) -> None:
        start = str(self._current_project_path or "")
        path, _ = QFileDialog.getOpenFileName(
            self, "Ouvrir un projet", start, PROJECT_FILTER,
        )
        if not path:
            return
        self._open_project_path(Path(path))

    def _open_project_path(self, path: Path) -> bool:
        """Load ``path`` and replace the session with it. Returns True on
        success.

        Everything that can fail - reading, parsing, schema validation,
        model construction, media existence - happens inside
        ``load_project`` before a single field of this window is touched.
        A rejected project therefore leaves the current session exactly as
        it was rather than half-replaced.
        """
        try:
            state = project_io.load_project(path)
        except (project_io.ProjectError, OSError) as exc:
            self._report_project_problem("Impossible d’ouvrir le projet", exc)
            return False
        self._apply_project_state(state)
        self._current_project_path = path
        self._refresh_window_title()
        self.status.showMessage(f"Projet ouvert : {path.name}", 5000)
        return True

    def _apply_project_state(self, state: project_io.ProjectState) -> None:
        """Commit a validated candidate session. The point of no return.

        Called only after ``load_project`` has succeeded, so this method
        never has to undo anything: it replaces every piece of session
        state wholesale and resets the runtime state that belonged to the
        outgoing project.
        """
        # Runtime state of the *previous* project, dropped before the swap.
        if self._crop_edit_clip_id:
            self._finish_crop_edit(commit=False)
        if self._play_timer.isActive():
            self._toggle_play()
        # The outgoing project's analysis workers must be gone before the
        # incoming one starts its own: both key their registries by clip
        # id, a saved project keeps its ids, so reopening a project whose
        # thumbnails are still generating would overwrite the entry
        # holding a running QThread - and dropping the last reference to a
        # running QThread aborts the process. Their results are also
        # addressed by id, so a late callback would paint the outgoing
        # project's frames onto the incoming clips.
        self._stop_media_workers()
        self._undo_stack.clear()
        self._redo_stack.clear()
        # A reveal target from the old project would point "Show in
        # folder" at an export the loaded timeline never produced - and so
        # would the outgoing export's own `finished`, which is still
        # coming. Clearing the target handles what has already happened;
        # disowning the run handles what has not happened yet. Only a live
        # run is disowned, so a rejected open - which never reaches this
        # method - leaves the current export owning its window.
        self._set_last_export_output(None)
        if self._export_worker is not None:
            self._disowned_export = self._export_worker
        self._region_export_range = None
        self.timeline.clear_selection()
        self.timeline.select_clip("")

        # Media bin: rebuilt, not appended to.
        for asset_id in list(self._assets):
            self.clip_bin.remove_asset(asset_id)
        self._assets.clear()
        self._image_pixmaps.clear()
        for asset in state.assets:
            if asset.kind == "image":
                img = QImage(str(asset.path))
                if not img.isNull():
                    asset.thumb = img
                    self._image_pixmaps[asset.id] = QPixmap.fromImage(img)
            self._assets[asset.id] = asset
            self.clip_bin.add_asset(asset)

        # Subtitle library. Cues are re-parsed from the file rather than
        # stored: they are a derived view of the .srt, and a project that
        # cached them would drift the moment the file was edited.
        for sub in self._subs:
            self.clip_bin.remove_sub(sub.id)
        self._subs = list(state.subtitles)
        for sub in self._subs:
            sub.cues = parse_sub_cues(sub.path)
            self.clip_bin.add_sub(
                sub.id, sub.path.name, str(sub.path), sub.active)
        active = next((s for s in self._subs if s.active), None)
        self.clip_bin.set_active_sub(active.id if active else "")

        # Audio mix. Signals blocked: these setters would otherwise be
        # read as fresh user edits and push undo snapshots of a project
        # that is only half swapped in.
        for widget, value in (
            (self.audio_replace_cb, state.replace_added_audio),
        ):
            widget.blockSignals(True)
            widget.setChecked(bool(value))
            widget.blockSignals(False)
        for widget, value in (
            (self.audio_gain, state.added_gain),
            (self.orig_gain, state.original_gain),
        ):
            widget.blockSignals(True)
            widget.setValue(float(value))
            widget.blockSignals(False)
        self.timeline.set_added_audio_replace(bool(state.replace_added_audio))

        # Timeline clips.
        self._clips = sort_clips(state.clips)
        self.timeline.set_clips(self._clips)
        for clip in self._clips:
            if clip.asset.kind == "image":
                self._seed_image_clip_thumbs(clip)
            else:
                self._kick_off_thumbs(clip)
                if clip.asset.has_audio:
                    self._kick_off_waveform(clip)

        # Added audio. Every player is torn down first rather than reused:
        # `_restore_added_audios` keeps a player whose id still appears,
        # which is right for undo (same session, same files) but wrong
        # across projects - two documents can carry the same id on
        # different files, and a retained player would keep the outgoing
        # project's audio under the new timeline.
        for audio_id in list(self._added_players):
            self._destroy_added_player(audio_id)
        self._restore_added_audios(state.added_audios)
        self._refresh_added_audio_display()
        for audio in self._added_audios:
            self._kick_off_added_waveform(audio.id, audio.path)

        # Preview and transport. Nothing auto-plays: opening a project is
        # not a request to start watching it.
        self.timeline.set_playhead(0.0, emit=False)
        if self._clips:
            self._set_preview_clip(sort_clips(self._clips)[0])
        else:
            self._preview_clip_id = ""
            self.player.setSource(QUrl())
            self._sync_crop_indicator()
        self._update_audio_volumes()
        self._sync_selected_clip_ui()
        self._update_range_label()
        self._update_controls_enabled()

    # --- UI construction ----------------------------------------------

    def _build_ui(self) -> None:
        central = QWidget()
        central.setObjectName("CentralRoot")
        self.setCentralWidget(central)
        root_vert = QVBoxLayout(central)
        root_vert.setContentsMargins(0, 0, 0, 0)
        root_vert.setSpacing(0)

        # --- custom titlebar (frameless chrome)
        self.titlebar = TitleBar(self, title=APP_DISPLAY_NAME, version=__version__)
        self.titlebar.minimizeRequested.connect(self.showMinimized)
        self.titlebar.maxRestoreRequested.connect(self._toggle_maximize)
        self.titlebar.closeRequested.connect(self.close)
        self.titlebar.settingsRequested.connect(self._show_settings_page)
        self.titlebar.themeRequested.connect(self._on_appearance_theme_changed)
        root_vert.addWidget(self.titlebar, 0)

        # The editor stays alive in the stack while settings are open, so the
        # current project and all transient editing state remain untouched.
        self.content_stack = QStackedWidget(central)
        self.content_stack.setObjectName("MainContentStack")
        root_vert.addWidget(self.content_stack, 1)

        # --- main editor page
        body = QWidget()
        body.setObjectName("CoveBody")
        self.editor_page = body
        self.content_stack.addWidget(body)
        root = QVBoxLayout(body)
        root.setContentsMargins(12, 10, 12, 10)
        root.setSpacing(10)

        main_split = QSplitter(Qt.Vertical)
        main_split.setChildrenCollapsible(False)
        main_split.setHandleWidth(6)
        root.addWidget(main_split, stretch=1)

        preview_panel = QWidget()
        preview_lay = QVBoxLayout(preview_panel)
        preview_lay.setContentsMargins(0, 0, 0, 0)
        preview_lay.setSpacing(10)

        # top splitter: bin | preview
        top_split = QSplitter(Qt.Horizontal)
        top_split.setChildrenCollapsible(False)
        top_split.setHandleWidth(6)

        self.clip_bin = ClipBin()
        self.clip_bin.assetActivated.connect(self._on_asset_activated)
        self.clip_bin.assetDeleteRequested.connect(self._on_asset_delete_requested)
        self.clip_bin.filesDropped.connect(self._on_bin_files_dropped)
        self.clip_bin.browseRequested.connect(self._on_browse_requested)
        self.clip_bin.subActivated.connect(self._on_sub_activated)
        self.clip_bin.subDeleteRequested.connect(self._on_sub_delete_requested)
        self.clip_bin.subStyleRequested.connect(self._on_sub_style_requested)
        self.clip_bin.subSyncRequested.connect(self._on_sub_sync_requested)
        top_split.addWidget(self.clip_bin)

        preview_box = QFrame()
        preview_box.setObjectName("PreviewStage")
        preview_box.setFrameShape(QFrame.NoFrame)
        pv_lay = QVBoxLayout(preview_box)
        pv_lay.setContentsMargins(0, 0, 0, 0)
        pv_lay.setSpacing(0)

        self.video_container = QWidget()
        self.video_container.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.video_view = VideoView(self.video_container)
        self.video_view.clicked.connect(self._toggle_play)
        self.video_view.contextMenuRequestedAt.connect(self._show_preview_menu)
        self.crop_overlay = CropOverlay(self.video_container)
        self.crop_overlay.setVisible(False)
        self.crop_overlay.confirmRequested.connect(self._on_crop_confirm_clicked)
        self.preview_timecode = QLabel(
            "00:00:00.000 / 00:00:00.000", self.video_container,
        )
        self.preview_timecode.setObjectName("PreviewTimecode")
        self.preview_timecode.setAlignment(Qt.AlignCenter)
        self.preview_timecode.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.preview_timecode.adjustSize()
        self.video_container.installEventFilter(self)
        pv_lay.addWidget(self.video_container, stretch=1)

        seek_bar = QFrame(preview_box)
        seek_bar.setObjectName("PreviewSeekBar")
        seek_lay = QHBoxLayout(seek_bar)
        seek_lay.setContentsMargins(10, 0, 10, 0)
        seek_lay.setSpacing(0)
        self.preview_seek_slider = QSlider(Qt.Horizontal, seek_bar)
        self.preview_seek_slider.setObjectName("PreviewSeekSlider")
        self.preview_seek_slider.setRange(0, PREVIEW_SEEK_STEPS)
        self.preview_seek_slider.setFixedHeight(18)
        self.preview_seek_slider.setToolTip("Faire défiler l’aperçu vidéo")
        self.preview_seek_slider.valueChanged.connect(self._on_preview_seek_moved)
        self.preview_seek_slider.setEnabled(False)
        seek_lay.addWidget(self.preview_seek_slider)
        pv_lay.addWidget(seek_bar)

        top_split.addWidget(preview_box)
        top_split.setStretchFactor(0, 0)
        top_split.setStretchFactor(1, 1)
        top_split.setSizes([405, 1015])
        preview_lay.addWidget(top_split, stretch=1)

        # Added-audio mode controls — no UI; we default to "mix with equal
        # gains" and flip to replace mode via the audio-track context menu.
        self.audio_replace_cb = QCheckBox(); self.audio_replace_cb.setVisible(False)
        self.audio_gain = QDoubleSpinBox(); self.audio_gain.setRange(0.0, 3.0); self.audio_gain.setValue(1.0); self.audio_gain.setVisible(False)
        self.orig_gain = QDoubleSpinBox(); self.orig_gain.setRange(0.0, 3.0); self.orig_gain.setValue(1.0); self.orig_gain.setVisible(False)

        # --- player
        self.player = QMediaPlayer(self)
        self.audio = QAudioOutput(self)
        self.audio.setVolume(0.7)
        self.player.setAudioOutput(self.audio)
        self.player.setVideoOutput(self.video_view.video_output())
        self.player.mediaStatusChanged.connect(self._on_media_status)

        # Timer-driven playhead — makes playback work through gaps between
        # clips and over audio-only timelines. Wall-clock advances the
        # playhead every tick; the main player is a passive video renderer
        # whose position is slaved to the timeline.
        self._play_timer = QTimer(self)
        self._play_timer.setInterval(30)
        self._play_timer.timeout.connect(self._on_play_tick)
        self._play_last_wall: float = 0.0
        self._play_region: tuple[float, float] | None = None

        # Throttle scrub seeks so rapid dragging doesn't queue up decoder
        # work faster than it can keep up. `_flush_pending_seek` guarantees
        # the last position lands even after the user stops moving.
        self._seek_throttle_timer = QTimer(self)
        self._seek_throttle_timer.setSingleShot(True)
        self._seek_throttle_timer.timeout.connect(self._flush_pending_seek)
        self._pending_seek_ms: int | None = None
        self._last_seek_wall: float = 0.0

        # One QMediaPlayer per added-audio entry (populated lazily in
        # `_append_added_audio`). Each plays once for its natural duration
        # inside its placement range and then pauses (no looping).

        # Dedicated player for the CURRENT clip's audio when it's been unlinked
        # from its video. We mute the main player's embedded audio for the
        # unlinked clip and push its audio through this player, offset by
        # `audio_offset`, so the waveform on the timeline matches what the
        # user hears.
        self.clip_audio_player = QMediaPlayer(self)
        self.clip_audio_output = QAudioOutput(self)
        self.clip_audio_output.setVolume(0.0)
        self.clip_audio_player.setAudioOutput(self.clip_audio_output)

        # --- transport row
        transport_bar = QFrame()
        transport_bar.setObjectName("TransportBar")
        transport = QHBoxLayout(transport_bar)
        transport.setContentsMargins(10, 8, 10, 8)
        transport.setSpacing(8)

        # Transport cluster: Rewind / Play-Pause / End. Grouped inside a
        # bordered box to match the design's "pill" treatment.
        transport_cluster = QFrame()
        transport_cluster.setObjectName("TransportCluster")
        cluster_lay = QHBoxLayout(transport_cluster)
        cluster_lay.setContentsMargins(3, 3, 3, 3)
        cluster_lay.setSpacing(2)

        self.rewind_btn = _make_transport_btn("rewind", "Aller au début")
        self.rewind_btn.clicked.connect(lambda: self.timeline.set_playhead(0.0))
        cluster_lay.addWidget(self.rewind_btn)

        self.play_btn = _make_transport_btn("play", "Lecture / Pause (Espace)")
        self.play_btn.clicked.connect(self._toggle_play)
        cluster_lay.addWidget(self.play_btn)

        self.end_btn = _make_transport_btn("end", "Aller à la fin")
        self.end_btn.clicked.connect(
            lambda: self.timeline.set_playhead(self._total_playback_length())
        )
        cluster_lay.addWidget(self.end_btn)
        transport.addWidget(transport_cluster)

        # Timecode box — read + write. Copy the exact time out when hand-
        # writing SRT cues, or type a time like `1:23.456` to jump there.
        self.timecode_edit = QLineEdit("0:00:00.000")
        self.timecode_edit.setObjectName("Timecode")
        self.timecode_edit.setFixedWidth(116)
        self.timecode_edit.setAlignment(Qt.AlignCenter)
        self.timecode_edit.setToolTip(
            "Position de la tête de lecture. Formats acceptés : `SS.mmm`, "
            "`MM:SS.mmm` ou `H:MM:SS.mmm`."
        )
        self.timecode_edit.editingFinished.connect(self._on_timecode_edited)
        transport.addWidget(self.timecode_edit)

        # Thin divider
        divider = QFrame()
        divider.setObjectName("ThemeDivider")
        divider.setFixedWidth(1)
        divider.setFixedHeight(22)
        transport.addWidget(divider)

        # Project actions. The window is frameless and has no menu bar, so
        # the transport row's own convention - a button that pops a QMenu,
        # same as Merge - is what makes them discoverable.
        self.project_btn = QPushButton("Projet ▾")
        self.project_btn.setToolTip(
            "Ouvrir ou enregistrer un projet BOITIER (Ctrl+O, Ctrl+S, Ctrl+Maj+S)")
        self.project_menu = QMenu(self)
        self.project_open_act = self.project_menu.addAction(
            "Ouvrir un projet…\tCtrl+O", self._on_open_project)
        self.project_save_act = self.project_menu.addAction(
            "Enregistrer le projet\tCtrl+S", self._on_save_project)
        self.project_save_as_act = self.project_menu.addAction(
            "Enregistrer le projet sous…\tCtrl+Maj+S", self._on_save_project_as)
        self.project_menu.addSeparator()
        self.update_action = self.project_menu.addAction(
            "Rechercher des mises à jour…", self._check_updates_manually,
        )
        self.update_action.setEnabled(self._update_mode in ("installed", "portable"))
        if self._update_mode == "development":
            self.update_action.setToolTip(
                "Les mises à jour sont désactivées dans la version de développement."
            )
        elif self._update_mode == "unsupported":
            self.update_action.setToolTip(
                "La mise à jour automatique est disponible dans les builds Windows installés ou portables."
            )
        self.project_btn.setMenu(self.project_menu)

        self.split_btn = QPushButton("Scinder")
        self.split_btn.setToolTip("Scinder le clip sous la tête de lecture (S)")
        self.split_btn.clicked.connect(self._split_at_playhead)
        self.merge_btn = QPushButton("Fusionner")
        self.merge_btn.setToolTip(
            "Fusionner le clip sélectionné avec un clip adjacent issu de la même "
            "source. Si les deux côtés peuvent être fusionnés, choisissez une "
            "direction dans le menu. Raccourcis : M (suivant), Maj+M (précédent)."
        )
        self.merge_btn.clicked.connect(self._on_merge_button_clicked)
        self.delete_clip_btn = QPushButton("Supprimer le clip")
        self.delete_clip_btn.clicked.connect(self._delete_selected_clip)
        self.download_media_btn = QPushButton("Télécharger une vidéo")
        self.download_media_btn.setToolTip(
            "Télécharger une vidéo ou un audio dans le dossier choisi, "
            "sans l’ajouter au projet"
        )
        self.download_media_btn.clicked.connect(self._on_download_media_clicked)
        self.add_media_btn = QPushButton("+ Ajouter média")
        self.add_media_btn.setObjectName("AddMediaButton")
        self.add_media_btn.setToolTip(
            "Importer des vidéos, fichiers audio, images ou sous-titres "
            "dans l’onglet actuellement sélectionné"
        )
        self.add_media_btn.clicked.connect(self._on_add_media_clicked)
        self.crop_btn = QPushButton("Recadrer")
        self.crop_btn.setCheckable(True)
        self.crop_btn.toggled.connect(self._on_crop_toggled)
        self.crop_aspect_combo = QComboBox()
        self.crop_aspect_combo.setToolTip("Format du recadrage")
        for preset in CROP_ASPECT_PRESETS:
            self.crop_aspect_combo.addItem(CROP_PRESET_LABELS[preset], preset)
        self.crop_aspect_combo.setCurrentIndex(
            self.crop_aspect_combo.findData(FREE_PRESET),
        )
        self.crop_aspect_combo.setVisible(False)
        self.crop_aspect_combo.currentIndexChanged.connect(
            self._on_crop_aspect_index_changed,
        )
        self.crop_fit_btn = QPushButton("Ajuster au canevas")
        self.crop_fit_btn.setToolTip(
            "Ajuster et centrer le cadre de recadrage sur tout le canevas"
        )
        self.crop_fit_btn.setVisible(False)
        self.crop_fit_btn.clicked.connect(self._on_crop_fit_clicked)
        self.crop_reset_btn = QPushButton("Réinitialiser")
        self.crop_reset_btn.setVisible(False)
        self.crop_reset_btn.clicked.connect(self._on_crop_reset)
        self.crop_confirm_btn = QPushButton("Appliquer")
        self.crop_confirm_btn.setToolTip(
            "Appliquer ce recadrage au clip sélectionné (Entrée ou double-clic "
            "dans le cadre)"
        )
        self.crop_confirm_btn.setVisible(False)
        self.crop_confirm_btn.clicked.connect(self._on_crop_confirm_clicked)
        self.range_label = QLabel("—")
        self.range_label.setObjectName("RangeLabel")

        self.volume_btn = _make_transport_btn("volume", "Couper le son de l’aperçu")
        self.volume_btn.setObjectName("VolumeButton")
        self.volume_btn.setCheckable(True)
        self.volume_btn.setChecked(self.audio.isMuted())
        self.volume_btn.toggled.connect(self._on_preview_mute_toggled)
        self.volume_slider = QSlider(Qt.Horizontal)
        self.volume_slider.setObjectName("PreviewVolumeSlider")
        self.volume_slider.setRange(0, 100)
        self.volume_slider.setFixedWidth(84)
        self.volume_slider.setValue(100)
        self.volume_slider.setToolTip("Volume général de l’aperçu")
        self.volume_slider.valueChanged.connect(self._on_preview_volume_changed)
        self.preview_fullscreen_btn = _make_transport_btn(
            "fullscreen", "Afficher l’aperçu en plein écran",
        )
        self.preview_fullscreen_btn.setObjectName("CtrlBtn")
        self.preview_fullscreen_btn.clicked.connect(self._toggle_preview_fullscreen)

        transport.addStretch(1)
        transport.addWidget(self.volume_btn)
        transport.addWidget(self.volume_slider)
        transport.addWidget(self.preview_fullscreen_btn)
        pv_lay.addWidget(transport_bar)

        editor_tools_bar = QFrame()
        editor_tools_bar.setObjectName("EditorToolsBar")
        editor_tools = QHBoxLayout(editor_tools_bar)
        editor_tools.setContentsMargins(10, 6, 10, 6)
        editor_tools.setSpacing(6)
        editor_tools.addWidget(self.project_btn)
        editor_tools.addSpacing(2)
        editor_tools.addWidget(self.split_btn)
        editor_tools.addWidget(self.merge_btn)
        editor_tools.addWidget(self.delete_clip_btn)
        editor_tools.addWidget(self.download_media_btn)
        editor_tools.addWidget(self.crop_btn)
        editor_tools.addWidget(self.crop_aspect_combo)
        editor_tools.addWidget(self.crop_fit_btn)
        editor_tools.addWidget(self.crop_reset_btn)
        editor_tools.addWidget(self.crop_confirm_btn)
        editor_tools.addWidget(self.add_media_btn)
        editor_tools.addStretch(1)
        editor_tools.addWidget(self.range_label)
        preview_lay.addWidget(editor_tools_bar)
        main_split.addWidget(preview_panel)

        timeline_panel = QWidget()
        timeline_lay = QVBoxLayout(timeline_panel)
        timeline_lay.setContentsMargins(0, 0, 0, 0)
        timeline_lay.setSpacing(10)

        # --- timeline
        self.timeline = TimelineWidget()
        self.timeline.playheadMoved.connect(self._on_timeline_playhead)
        self.timeline.clipSelected.connect(self._on_clip_selected)
        self.timeline.rangeChanged.connect(self._on_clip_range_changed)
        self.timeline.clipMoved.connect(self._on_clip_moved)
        self.timeline.selectionChanged.connect(self._on_selection_changed)
        self.timeline.regionDeleteRequested.connect(self._on_region_delete)
        self.timeline.regionCropRequested.connect(self._on_region_crop)
        self.timeline.regionExportRequested.connect(self._on_region_export)
        self.timeline.splitAtPlayheadRequested.connect(self._split_at_playhead)
        self.timeline.addedAudioDropped.connect(self._on_added_audio_dropped)
        self.timeline.videoFileDropped.connect(self._on_video_file_dropped)
        self.timeline.assetDroppedOnTimeline.connect(self._on_asset_dropped_on_timeline)
        self.timeline.addedAudioDeleteRequested.connect(self._on_added_audio_delete_requested)
        self.timeline.addedAudioReplaceToggled.connect(self._on_added_audio_replace_toggled)
        self.timeline.addedAudioOffsetChanged.connect(self._on_added_audio_offset_changed)
        self.timeline.addedAudioRangeChanged.connect(self._on_added_audio_range_changed)
        self.timeline.addedAudioVolumeRequested.connect(self._on_added_audio_volume_requested)
        self.timeline.addedAudioMuteRequested.connect(self._on_added_audio_mute_requested)
        self.timeline.clipDoubleClicked.connect(self._open_clip_properties)
        self.timeline.audioLinkToggled.connect(self._on_audio_link_toggled)
        self.timeline.clipDeleteRequested.connect(self._on_clip_delete_requested)
        self.timeline.clipMoveToStartRequested.connect(self._on_clip_move_to_start)
        self.timeline.clipMoveToPlayheadRequested.connect(self._on_clip_move_to_playhead)
        self.timeline.clipCloseGapLeftRequested.connect(self._on_clip_close_gap_left)
        self.timeline.clipRippleDeleteRequested.connect(self._on_clip_ripple_delete)
        self.timeline.audioOffsetChanged.connect(self._on_audio_offset_changed)
        self.timeline.clipAudioRemoveRequested.connect(self._on_clip_audio_remove_requested)
        self.timeline.scrollRangeChanged.connect(self._on_timeline_scroll_range)
        self.timeline.scrollValueChanged.connect(self._on_timeline_scroll_value)

        timeline_row = QWidget(timeline_panel)
        timeline_row.setObjectName("TimelineRow")
        timeline_row_lay = QHBoxLayout(timeline_row)
        timeline_row_lay.setContentsMargins(0, 0, 0, 0)
        timeline_row_lay.setSpacing(0)
        self.timeline_track_header = TimelineTrackHeader(self.timeline, timeline_row)
        timeline_row_lay.addWidget(self.timeline_track_header)
        timeline_row_lay.addWidget(self.timeline, stretch=1)
        timeline_lay.addWidget(timeline_row, stretch=1)

        # Scrollbar + VideoPad-style zoom bar share one row. Scrollbar
        # stretches; the zoom cluster sits on the right with a fixed width.
        sb_bar = QFrame()
        sb_bar.setObjectName("ZoomBar")
        sb_row = QHBoxLayout(sb_bar)
        sb_row.setContentsMargins(12, 7, 12, 7)
        sb_row.setSpacing(8)
        zoom_gutter = QWidget(sb_bar)
        zoom_gutter.setObjectName("TimelineZoomGutter")
        zoom_gutter.setFixedWidth(max(0, TRACK_LABEL_WIDTH - 12))
        zoom_gutter.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Expanding)
        zoom_gutter.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        sb_row.addWidget(zoom_gutter)
        self.timeline_scrollbar = QScrollBar(Qt.Horizontal)
        self.timeline_scrollbar.setRange(0, 0)
        self.timeline_scrollbar.setMinimumWidth(120)
        self.timeline_scrollbar.valueChanged.connect(self.timeline.set_scroll_x)
        sb_row.addWidget(self.timeline_scrollbar, stretch=1)

        # Orientation escape hatch for long edits: put the whole sequence
        # back in view without wheeling across it.
        self.zoom_fit_btn = QPushButton("Tout voir")
        self.zoom_fit_btn.setToolTip("Ajuster le zoom pour afficher toute la séquence")
        self.zoom_fit_btn.clicked.connect(self.timeline.zoom_to_fit)
        sb_row.addWidget(self.zoom_fit_btn)

        self.zoom_out_btn = _make_zoom_btn("minus", "Dézoomer (Maj+molette pour faire défiler)")
        self.zoom_out_btn.clicked.connect(self._zoom_out_clicked)
        sb_row.addWidget(self.zoom_out_btn)

        self.zoom_slider = QSlider(Qt.Horizontal)
        self.zoom_slider.setRange(0, 100)
        self.zoom_slider.setFixedWidth(160)
        self.zoom_slider.setToolTip(
            "Régler le zoom de la chronologie. La molette sur la chronologie "
            "produit le même effet."
        )
        self.zoom_slider.valueChanged.connect(self._on_zoom_slider_changed)
        sb_row.addWidget(self.zoom_slider)

        self.zoom_in_btn = _make_zoom_btn("plus", "Zoomer")
        self.zoom_in_btn.clicked.connect(self._zoom_in_clicked)
        sb_row.addWidget(self.zoom_in_btn)

        timeline_lay.addWidget(sb_bar)

        # Sync slider when the user wheel-zooms on the timeline.
        self.timeline.pixelsPerSecondChanged.connect(self._sync_zoom_slider)
        self._sync_zoom_slider(self.timeline.pixels_per_second())

        # --- export controls and actions
        export_bar = QFrame()
        export_bar.setObjectName("ExportBar")
        export_layout = QVBoxLayout(export_bar)
        export_layout.setContentsMargins(14, 9, 14, 9)
        export_layout.setSpacing(8)

        self.export_controls_row = QWidget(export_bar)
        controls_row = QHBoxLayout(self.export_controls_row)
        controls_row.setContentsMargins(0, 0, 0, 0)
        controls_row.setSpacing(12)
        export_layout.addWidget(self.export_controls_row)

        self.export_type_combo = QComboBox()
        self.export_type_combo.addItem("Vidéo", "project")
        self.export_type_combo.addItem("Audio uniquement", "audio_only")
        self.export_type_combo.setCurrentIndex(0)
        self.export_type_combo.setMinimumWidth(160)
        self.export_type_combo.setAccessibleName("Type d’exportation")
        self.export_type_combo.currentIndexChanged.connect(self._on_export_type_changed)

        self.format_combo = QComboBox()
        self.format_combo.setMinimumWidth(220)
        self.format_combo.setAccessibleName("Format d’exportation")
        self._populate_format_combo(False)

        # Resolution presets. Dimensions live in the item data (never parsed
        # back out of the label); "Auto" carries None so the exporter keeps
        # its first-real-clip behavior.
        self.resolution_combo = QComboBox()
        self.resolution_combo.setMinimumWidth(220)
        self.resolution_combo.setAccessibleName("Résolution de sortie")
        for _label, _size in RESOLUTION_PRESETS:
            self.resolution_combo.addItem(_label, _size)
        self.resolution_combo.setCurrentIndex(0)

        # Video encoder preference. Hardware items start enabled-looking but
        # the background probe marks whatever this machine cannot actually
        # initialize as unavailable a moment later.
        self.encoder_combo = self._build_encoder_combo()
        self.encoder_combo.setAccessibleName("Encodeur vidéo")
        # Which hardware encoder is usable depends on the chosen format.
        self.format_combo.currentTextChanged.connect(self._on_format_changed)

        def add_export_field(label_text: str, control: QWidget, stretch: int) -> QLabel:
            field = QWidget(self.export_controls_row)
            field.setObjectName("ExportField")
            field_layout = QVBoxLayout(field)
            field_layout.setContentsMargins(0, 0, 0, 0)
            field_layout.setSpacing(4)
            label = QLabel(label_text, field)
            label.setObjectName("ExportLabel")
            label.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
            control.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            field_layout.addWidget(label)
            field_layout.addWidget(control)
            controls_row.addWidget(field, stretch)
            return label

        add_export_field("Type d’export", self.export_type_combo, 1)
        add_export_field("Format", self.format_combo, 2)
        add_export_field("Résolution", self.resolution_combo, 2)
        self.encoder_lbl = add_export_field("Encodeur", self.encoder_combo, 2)

        # These fields contain their current labels in full at their minimum
        # sizes. Their tooltips are a fallback for platform-specific metrics.
        # The encoder keeps its richer availability tooltip from the probe.
        for combo in (self.export_type_combo, self.format_combo, self.resolution_combo):
            combo.setToolTip(combo.currentText())
            combo.currentTextChanged.connect(combo.setToolTip)

        self._last_progress = 0
        self._last_eta: float | None = None

        # Progress and action controls have their own row so neither the
        # encoder choice nor the remaining-time text can collide with them.
        self.export_actions_row = QWidget(export_bar)
        actions_row = QHBoxLayout(self.export_actions_row)
        actions_row.setContentsMargins(0, 0, 0, 0)
        actions_row.setSpacing(8)
        export_layout.addWidget(self.export_actions_row)

        self.export_progress_row = QWidget(self.export_actions_row)
        self.export_progress_row.setObjectName("ExportProgressRow")
        self.export_progress_row.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        progress_row = QHBoxLayout(self.export_progress_row)
        progress_row.setContentsMargins(0, 0, 0, 0)
        progress_row.setSpacing(10)
        self.progress = QProgressBar(self.export_progress_row)
        self.progress.setObjectName("ExportProgress")
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.progress.setTextVisible(True)
        self.progress.setFormat("%p%")
        self.progress.setMinimumSize(150, 22)
        self.progress.setAccessibleName("Progression de l’exportation")
        self.progress.setProperty("progressLabelOnChunk", False)
        progress_row.addWidget(self.progress, stretch=1)
        self.export_eta = QLabel("Calcul du temps restant…", self.export_progress_row)
        self.export_eta.setObjectName("ExportEta")
        self.export_eta.setMinimumWidth(142)
        self.export_eta.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.export_eta.setAccessibleName("Temps restant pour l’exportation")
        progress_row.addWidget(self.export_eta, 0)
        self.export_progress_row.hide()
        actions_row.addWidget(self.export_progress_row, 2)
        actions_row.addStretch(1)

        # Success-only affordance. Hidden until an export completes.
        self.show_folder_btn = QPushButton("Afficher dans le dossier")
        self.show_folder_btn.setObjectName("FlatButton")
        self.show_folder_btn.setMinimumWidth(166)
        self.show_folder_btn.setFixedHeight(34)
        self.show_folder_btn.setToolTip("Ouvrir le dossier de la dernière exportation")
        self.show_folder_btn.setVisible(False)
        self.show_folder_btn.clicked.connect(self._on_show_in_folder)
        actions_row.addWidget(self.show_folder_btn)

        self.cancel_btn = QPushButton("Annuler")
        self.cancel_btn.setMinimumWidth(82)
        self.cancel_btn.setFixedHeight(34)
        self.cancel_btn.setEnabled(False)
        self.cancel_btn.clicked.connect(self._on_cancel_clicked)
        actions_row.addWidget(self.cancel_btn)

        self.details_btn = QPushButton("Détails ▸")
        self.details_btn.setObjectName("FlatButton")
        self.details_btn.setMinimumWidth(76)
        self.details_btn.setCheckable(True)
        self.details_btn.setChecked(False)
        self.details_btn.setFixedHeight(34)
        self.details_btn.clicked.connect(self._on_details_toggled)
        actions_row.addWidget(self.details_btn)

        self.export_btn = QPushButton("Exporter")
        self.export_btn.setObjectName("PrimaryButton")
        self.export_btn.setMinimumSize(100, 34)
        self.export_btn.clicked.connect(self._on_export_clicked)
        actions_row.addWidget(self.export_btn)

        timeline_lay.addWidget(export_bar)

        # Collapsible export log — hidden by default, toggled by details_btn.
        self._log_panel = QFrame()
        self._log_panel.setObjectName("ExportLogPanel")
        log_lay = QVBoxLayout(self._log_panel)
        log_lay.setContentsMargins(14, 6, 14, 10)
        log_lay.setSpacing(6)

        self.export_log = QTextEdit()
        self.export_log.setReadOnly(True)
        self.export_log.setObjectName("ExportLog")
        self.export_log.setFixedHeight(130)
        self.export_log.setLineWrapMode(QTextEdit.NoWrap)
        self.export_log.document().setMaximumBlockCount(500)
        log_lay.addWidget(self.export_log)

        copy_log_btn = QPushButton("Copier le journal")
        copy_log_btn.setObjectName("FlatButton")
        copy_log_btn.setFixedHeight(24)
        copy_log_btn.clicked.connect(self._on_copy_log)
        log_lay.addWidget(copy_log_btn, alignment=Qt.AlignRight)

        self._log_panel.setVisible(False)
        timeline_lay.addWidget(self._log_panel)

        main_split.addWidget(timeline_panel)
        main_split.setStretchFactor(0, 3)
        main_split.setStretchFactor(1, 1)
        main_split.setSizes([490, 320])

        self.status = QStatusBar()
        self.setStatusBar(self.status)
        self.status.showMessage(
            "Déposez des vidéos, fichiers audio, images ou sous-titres dans "
            "le panneau Médias.", 10000,
        )

        self.settings_page = SettingsPage(
            version=__version__, update_mode=self._update_mode, parent=self.content_stack,
        )
        self.settings_page.backRequested.connect(self._show_editor_page)
        self.settings_page.updateCheckRequested.connect(self._check_updates_manually)
        self.settings_page.appearanceChanged.connect(self._on_appearance_theme_changed)
        self.content_stack.addWidget(self.settings_page)
        self.content_stack.setCurrentWidget(self.editor_page)

    def _on_appearance_theme_changed(self, mode: str) -> None:
        """Save and apply the user's appearance choice without rebuilding the edit session."""
        selected = theme.normalize_theme_mode(mode)
        titlebar = getattr(self, "titlebar", None)
        settings_page = getattr(self, "settings_page", None)
        if selected == theme.current_theme_mode():
            if titlebar is not None:
                titlebar.set_theme_mode(selected)
            if settings_page is not None:
                settings_page.set_theme_mode(selected)
            return
        theme.save_theme_preference(selected)
        application = QApplication.instance()
        if application is not None:
            theme.apply_theme(application, selected)
        if titlebar is not None:
            titlebar.set_theme_mode(selected)
        if settings_page is not None:
            settings_page.set_theme_mode(selected)
        clip_bin = getattr(self, "clip_bin", None)
        if clip_bin is not None:
            clip_bin.refresh_theme()
        video_view = getattr(self, "video_view", None)
        if video_view is not None:
            video_view.setBackgroundBrush(QBrush(QColor(theme.PREVIEW_BG)))
        if getattr(self, "_chrome_applied", False):
            self._apply_windows_chrome()
        label = "clair" if selected == theme.LIGHT_THEME else "sombre"
        self.status.showMessage(f"Thème {label} appliqué et mémorisé.", 5000)

    def _show_settings_page(self) -> None:
        self.content_stack.setCurrentWidget(self.settings_page)
        self.status.showMessage(f"Paramètres de {APP_DISPLAY_NAME}.", 5000)

    def _show_editor_page(self) -> None:
        self.content_stack.setCurrentWidget(self.editor_page)
        self.status.showMessage("Retour à l’éditeur.", 5000)

    # --- drag & drop into the whole window ---------------------------

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if event.mimeData().hasUrls() or event.mimeData().hasFormat(ASSET_MIME):
            event.acceptProposedAction()

    def dragMoveEvent(self, event) -> None:  # noqa: ANN001
        if event.mimeData().hasUrls() or event.mimeData().hasFormat(ASSET_MIME):
            event.acceptProposedAction()

    def dropEvent(self, event: QDropEvent) -> None:
        md = event.mimeData()
        if md.hasFormat(ASSET_MIME):
            asset_id = bytes(md.data(ASSET_MIME)).decode()
            asset = self._assets.get(asset_id)
            if asset and asset.kind == "audio":
                self._set_added_audio(asset.path)
            elif asset:
                # Video + image both land on the video track.
                self._append_clip_for_asset(asset_id)
            event.acceptProposedAction()
            return
        if md.hasUrls():
            dropped = [Path(u.toLocalFile()) for u in md.urls() if u.toLocalFile()]
            # Expand any dropped folders into the media files they hold,
            # and confirm the batch before anything is imported.
            paths = self._prepare_import_batch(dropped)
            audio_paths = [p for p in paths if p.suffix.lower() in AUDIO_EXTS]
            other_paths = [p for p in paths if p.suffix.lower() not in AUDIO_EXTS]
            if other_paths:
                # _import_paths handles video, image, and subtitle files.
                self._import_paths(other_paths)
            for p in audio_paths:
                self._append_added_audio(p)
            event.acceptProposedAction()

    def _position_preview_timecode(self) -> None:
        label = getattr(self, "preview_timecode", None)
        container = getattr(self, "video_container", None)
        if label is None or container is None:
            return
        rect = container.rect()
        label.adjustSize()
        label.move(
            max(8, rect.width() - label.width() - 10),
            max(8, rect.height() - label.height() - 10),
        )
        label.raise_()

    def eventFilter(self, obj, event) -> bool:  # noqa: ANN001
        et = event.type()
        if getattr(self, "video_container", None) is obj and et == QEvent.Resize:
            r = self.video_container.rect()
            if self.video_view.parentWidget() is self.video_container:
                self.video_view.setGeometry(r)
                self.crop_overlay.setGeometry(r)
                self.crop_overlay.raise_()
            self._position_preview_timecode()
        return super().eventFilter(obj, event)

    # --- automatic updates --------------------------------------------

    def _init_auto_updates(self) -> None:
        if self._update_mode == "development":
            updater.write_update_log("idle", reason="development-mode")
            return
        if self._update_mode not in ("installed", "portable"):
            updater.write_update_log("idle", reason="unsupported-platform")
            return
        updater.write_update_log("idle", mode=self._update_mode)
        self._update_timer = QTimer(self)
        self._update_timer.setSingleShot(True)
        self._update_timer.timeout.connect(self._check_updates_automatically)
        self._update_timer.start(12_000)

    def _schedule_next_update_check(self) -> None:
        if self._update_timer is not None and self._update_mode in ("installed", "portable"):
            self._update_timer.start(24 * 60 * 60 * 1000)

    def _check_updates_manually(self) -> None:
        self._begin_update_check(automatic=False)

    def _check_updates_automatically(self) -> None:
        self._begin_update_check(automatic=True)

    def _begin_update_check(self, *, automatic: bool) -> None:
        if self._update_mode not in ("installed", "portable"):
            updater.write_update_log(
                "idle", reason=("development-mode" if self._update_mode == "development"
                                 else "unsupported-platform"),
            )
            if not automatic:
                _show_information(
                    self, "Mises à jour",
                    "Les mises à jour sont disponibles dans les versions Windows installées ou portables.",
                )
            return
        if self._update_download_thread is not None:
            if not automatic:
                self.status.showMessage("Le téléchargement de la mise à jour est déjà en cours.", 5000)
            return
        if self._update_check_thread is not None:
            if not automatic:
                self.status.showMessage("La vérification des mises à jour est déjà en cours.", 5000)
            return

        self._update_check_automatic = automatic
        self.status.showMessage("Vérification des mises à jour…", 0)
        thread = QThread()
        worker = updater.UpdateCheckWorker(__version__, self._update_mode)
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.available.connect(self._on_update_available, Qt.QueuedConnection)
        worker.upToDate.connect(self._on_updates_current, Qt.QueuedConnection)
        worker.noPublishedRelease.connect(self._on_no_published_release, Qt.QueuedConnection)
        worker.failed.connect(self._on_update_check_failed, Qt.QueuedConnection)
        worker.finished.connect(thread.quit, Qt.QueuedConnection)
        thread.finished.connect(worker.deleteLater)
        thread.finished.connect(thread.deleteLater)
        thread.finished.connect(self._update_check_thread_finished)
        self._update_check_thread = thread
        self._update_check_worker = worker
        thread.start()

    def _on_updates_current(self) -> None:
        self.status.showMessage(f"{APP_DISPLAY_NAME} v{__version__} est à jour.", 8000)
        if not self._update_check_automatic:
            _show_information(
                self, "Aucune mise à jour", "Vous utilisez déjà la dernière version."
            )
        self._schedule_next_update_check()

    def _on_no_published_release(self) -> None:
        self.status.showMessage("Aucune version publiée n’est disponible pour le moment.", 8000)
        if not self._update_check_automatic:
            _show_information(
                self,
                "Aucune mise à jour publiée",
                "Aucune release stable n’est publiée pour le moment. "
                "Cette version de prévisualisation ne peut pas encore télécharger de mise à jour.",
            )
        self._schedule_next_update_check()

    def _on_update_check_failed(self) -> None:
        self.status.showMessage("Impossible de vérifier les mises à jour. Réessayez plus tard.", 8000)
        if not self._update_check_automatic:
            _show_warning(
                self, "Vérification impossible",
                "La connexion aux mises à jour a échoué. Vérifiez votre connexion Internet puis réessayez.",
            )
        self._schedule_next_update_check()

    def _on_update_available(self, info: updater.UpdateInfo) -> None:
        self.status.showMessage(f"La version {info.version} est disponible.", 0)
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Information)
        box.setWindowTitle("Mise à jour disponible")
        box.setText(
            f"La version {info.version} de {APP_DISPLAY_NAME} est disponible.\n\n"
            "Voulez-vous la télécharger en arrière-plan ?"
        )
        download_button = box.addButton("Télécharger", QMessageBox.AcceptRole)
        box.addButton("Plus tard", QMessageBox.RejectRole)
        box.setDefaultButton(download_button)
        box.exec()
        if box.clickedButton() is download_button:
            self._start_update_download(info)
        else:
            updater.write_update_log("idle", reason="deferred", version=info.version, mode=info.mode)
            self.status.showMessage("Mise à jour reportée.", 8000)
        self._schedule_next_update_check()

    def _update_check_thread_finished(self) -> None:
        self._update_check_thread = None
        self._update_check_worker = None

    def _start_update_download(self, info: updater.UpdateInfo) -> None:
        if self._update_download_thread is not None:
            return
        progress = UpdateDownloadDialog(info.version, self)
        progress.show()
        thread = QThread()
        worker = updater.UpdateDownloadWorker(info)
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.progress.connect(progress.setValue, Qt.QueuedConnection)
        worker.downloaded.connect(
            lambda path, release=info: self._on_update_downloaded(release, Path(path)),
            Qt.QueuedConnection,
        )
        worker.failed.connect(self._on_update_download_failed, Qt.QueuedConnection)
        worker.cancelled.connect(self._on_update_download_cancelled, Qt.QueuedConnection)
        # The worker's QThread is inside run(); a queued slot would not be
        # serviced until it returns. cancel() only sets a thread-safe Event,
        # so invoke it directly from the GUI thread.
        progress.cancelRequested.connect(worker.cancel, Qt.DirectConnection)
        worker.finished.connect(thread.quit, Qt.QueuedConnection)
        thread.finished.connect(worker.deleteLater)
        thread.finished.connect(thread.deleteLater)
        thread.finished.connect(self._update_download_thread_finished)
        self._update_progress_dialog = progress
        self._update_download_thread = thread
        self._update_download_worker = worker
        thread.start()

    def _close_update_progress_dialog(self) -> None:
        if self._update_progress_dialog is not None:
            self._update_progress_dialog.close()
            self._update_progress_dialog.deleteLater()
            self._update_progress_dialog = None

    def _on_update_downloaded(self, info: updater.UpdateInfo, package: Path) -> None:
        self._close_update_progress_dialog()
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Information)
        box.setWindowTitle("Mise à jour prête")
        box.setText(
            f"La version {info.version} a été téléchargée et vérifiée.\n\n"
            "L’application va se fermer, lancer l’installateur ou remplacer l’exécutable portable, puis redémarrer. "
            "L’ancienne version sera conservée jusqu’au démarrage réussi de la nouvelle.\n\n"
            "Installer et redémarrer maintenant ?"
        )
        install_button = box.addButton("Installer et redémarrer", QMessageBox.AcceptRole)
        box.addButton("Plus tard", QMessageBox.RejectRole)
        box.setDefaultButton(install_button)
        box.exec()
        if box.clickedButton() is install_button:
            self._apply_update(info, package)
        else:
            updater.write_update_log("idle", reason="deferred", version=info.version, mode=info.mode)
            self.status.showMessage("Mise à jour téléchargée; installation reportée.", 8000)

    def _apply_update(self, info: updater.UpdateInfo, package: Path) -> None:
        executable = Path(sys.executable).resolve()
        app_dir = executable.parent
        elevate = info.mode == "installed" and not updater.can_write_directory(app_dir.parent)
        try:
            updater.launch_windows_update_helper(
                info, package, executable, parent_pid=os.getpid(), elevate=elevate,
            )
        except updater.UpdateError:
            updater.write_update_log(
                "idle", reason="launch-failed", version=info.version, mode=info.mode,
            )
            _show_warning(
                self, "Mise à jour impossible",
                "La mise à jour n’a pas pu démarrer. L’application actuelle n’a pas été remplacée.",
            )
            return
        self.status.showMessage("Préparation de la mise à jour… L’application va se fermer.", 0)
        QTimer.singleShot(500, self.close)

    def _on_update_download_failed(self) -> None:
        self._close_update_progress_dialog()
        self.status.showMessage("Le téléchargement de la mise à jour a échoué.", 8000)
        _show_warning(
            self, "Téléchargement impossible",
            "La mise à jour n’a pas été téléchargée ou sa vérification a échoué. "
            "La version actuelle n’a pas été modifiée.",
        )

    def _on_update_download_cancelled(self) -> None:
        self._close_update_progress_dialog()
        self.status.showMessage("Téléchargement de la mise à jour annulé.", 6000)

    def _update_download_thread_finished(self) -> None:
        self._update_download_thread = None
        self._update_download_worker = None

    # --- media download ------------------------------------------------

    def _on_download_media_clicked(self) -> None:
        existing = self._download_dialog
        if existing is not None and existing.isVisible():
            existing.raise_()
            existing.activateWindow()
            return

        ffmpeg_path: str | None = None
        try:
            ffmpeg_path = ff.require_ffmpeg()
        except ff.FFmpegMissingError:
            # The startup dependency check already reports this; let yt-dlp
            # still try sites/formats that do not need a merge step.
            ffmpeg_path = None

        dlg = DownloadVideoDialog(self, ffmpeg_path=ffmpeg_path,
                                  settings=QSettings(SETTINGS_ORG, SETTINGS_APP))
        dlg.downloadFinished.connect(self._on_download_media_finished)

        def _clear_dialog(_result: int) -> None:
            if self._download_dialog is dlg:
                self._download_dialog = None

        dlg.finished.connect(_clear_dialog)
        self._download_dialog = dlg
        dlg.show()
        dlg.raise_()
        dlg.activateWindow()

    def _on_download_media_finished(self, path: Path) -> None:
        """Confirm the local download without importing it into the project."""
        self.status.showMessage(
            f"Téléchargement terminé — {path.name} enregistré dans {path.parent} "
            "(non importé dans le projet).",
            12000,
        )

    # --- importing ----------------------------------------------------

    def _import_paths(self, paths: list[Path], append_to_timeline: bool = True) -> None:
        new_assets: list[MediaAsset] = []
        for p in paths:
            if not p.exists():
                continue
            ext = p.suffix.lower()
            if ext in SUB_EXTS:
                self._import_sub(p)
                continue
            if ext in AUDIO_EXTS:
                try:
                    dur = ff.probe_audio_duration(p)
                except Exception as exc:  # noqa: BLE001
                    _show_warning(self, f"Impossible d’ouvrir {p.name}", str(exc))
                    continue
                asset = MediaAsset(
                    path=p, duration=dur, width=0, height=0, fps=0.0,
                    has_audio=True, kind="audio",
                )
            elif ext in IMAGE_EXTS:
                asset = self._build_image_asset(p)
                if asset is None:
                    continue
            else:
                try:
                    info = ff.probe(p)
                except ff.FFmpegMissingError as exc:
                    _show_critical(self, "Dépendance manquante", str(exc))
                    return
                except Exception as exc:  # noqa: BLE001
                    _show_warning(self, f"Impossible d’ouvrir {p.name}", str(exc))
                    continue
                asset = MediaAsset(
                    path=p, duration=info.duration,
                    width=info.width, height=info.height, fps=info.fps,
                    has_audio=info.has_audio, kind="video",
                )
            self._assets[asset.id] = asset
            self.clip_bin.add_asset(asset)
            new_assets.append(asset)
            if append_to_timeline and asset.kind == "video":
                self._append_clip_for_asset(asset.id)

        self._update_controls_enabled()

    def _build_image_asset(self, p: Path) -> MediaAsset | None:
        """Load `p` as a QImage and wrap it as an image MediaAsset. Returns
        None on failure (unsupported format or decode error).

        The asset's ``duration`` is the permissive upper cap so the
        properties dialog allows stretching the still card. Each Clip built
        from it defaults to DEFAULT_IMAGE_DURATION seconds on the timeline.
        """
        img = QImage(str(p))
        if img.isNull():
            _show_warning(
                self, f"Impossible d’ouvrir {p.name}",
                "Ce format d’image ne peut pas être lu.",
            )
            return None
        asset = MediaAsset(
            path=p, duration=IMAGE_ASSET_DURATION_CAP,
            width=img.width(), height=img.height(),
            fps=0.0, has_audio=False, kind="image", thumb=img,
        )
        self._image_pixmaps[asset.id] = QPixmap.fromImage(img)
        return asset

    def _import_sub(self, p: Path) -> None:
        """Add a subtitle source to the Subs list and activate the first one.

        SRT/VTT are parsed for live preview and BOITIER styling. ASS/SSA stay as
        native source scripts for export, so they retain their embedded
        styling while the in-app cue preview remains unavailable.
        """
        existing = next((s for s in self._subs if s.path == p), None)
        if existing is not None:
            self._activate_sub(existing.id)
            self.status.showMessage(f"Sous-titre déjà importé : {p.name}", 3000)
            return
        cues = parse_sub_cues(p)
        sub = SubtitleTrack(path=p, active=not self._subs, cues=cues)
        self._subs.append(sub)
        self.clip_bin.add_sub(sub.id, p.name, str(p), active=sub.active)
        if sub.active:
            self.clip_bin.set_active_sub(sub.id)
            self._refresh_subtitle_overlay()
        if cues:
            note = f" ({len(cues)} répliques)"
        elif p.suffix.lower() in {".ass", ".ssa"}:
            note = " (style d’origine conservé à l’export; aperçu en direct indisponible)"
        else:
            note = " (aucune réplique détectée — aperçu en direct indisponible)"
        self.status.showMessage(f"Sous-titre importé : {p.name}{note}", 5000)

    def _on_asset_activated(self, asset_id: str) -> None:
        asset = self._assets.get(asset_id)
        if asset is None:
            return
        if asset.kind == "audio":
            self._append_added_audio(asset.path)
        else:
            # Video and image assets both land on the video track.
            self._append_clip_for_asset(asset_id)

    def _activate_sub(self, sub_id: str) -> None:
        """Mark `sub_id` as the active (burn-in) subtitle; toggle the
        existing active one off if the user clicks it a second time."""
        target = next((s for s in self._subs if s.id == sub_id), None)
        if target is None:
            return
        already = target.active
        for s in self._subs:
            s.active = False
        if not already:
            target.active = True
        self.clip_bin.set_active_sub(target.id if target.active else "")
        self._refresh_subtitle_overlay()
        if target.active:
            self.status.showMessage(
                f"Incrustation à l’export : {target.path.name}", 4000,
            )
        else:
            self.status.showMessage("Incrustation des sous-titres désactivée.", 3000)

    def _on_sub_activated(self, sub_id: str) -> None:
        self._activate_sub(sub_id)

    def _on_sub_delete_requested(self, sub_id: str) -> None:
        sub = next((s for s in self._subs if s.id == sub_id), None)
        if sub is None:
            return
        self._subs = [s for s in self._subs if s.id != sub_id]
        self.clip_bin.remove_sub(sub_id)
        # If we killed the active one, pick a new active (first remaining).
        if sub.active and self._subs:
            self._subs[0].active = True
            self.clip_bin.set_active_sub(self._subs[0].id)
        self._refresh_subtitle_overlay()
        self.status.showMessage(f"Sous-titre supprimé : {sub.path.name}", 3000)

    def _refresh_subtitle_overlay(self) -> None:
        """Recompute and paint the live subtitle overlay from the active
        track's cues at the current playhead. Safe to call any time —
        no-op when no active sub exists."""
        active = next((s for s in self._subs if s.active), None)
        if (
            active is None
            or active.path.suffix.lower() in {".ass", ".ssa"}
            or not active.cues
        ):
            self.video_view.hide_subtitle()
            return
        text = active.cue_at(self.timeline.playhead())
        if not text:
            self.video_view.hide_subtitle()
            return
        style = {
            "font_family": active.font_family,
            "font_size": active.font_size,
            "primary_color": active.primary_color,
            "outline_color": active.outline_color,
            "outline": active.outline,
            "position": active.position,
        }
        self.video_view.set_subtitle_cue(text, style)

    def _on_sub_style_requested(self) -> None:
        active = next((s for s in self._subs if s.active), None)
        if active is None:
            _show_information(
                self, "Aucun sous-titre actif",
                "Importez un fichier de sous-titres et double-cliquez dessus pour "
                "l’activer avant de modifier son style.",
            )
            return
        if active.path.suffix.lower() in {".ass", ".ssa"}:
            _show_information(
                self, "Le style ASS/SSA est intégré",
                "BOITIER conserve le style défini dans ce fichier ASS/SSA "
                "à l’export. Modifiez-le dans un éditeur de sous-titres; l’aperçu "
                "et les réglages de style BOITIER sont disponibles pour SRT/VTT.",
            )
            return
        # Snapshot the pre-dialog style so Cancel fully reverts the live
        # preview changes the user made while editing.
        saved = {
            "font_family": active.font_family,
            "font_size": active.font_size,
            "primary_color": active.primary_color,
            "outline_color": active.outline_color,
            "outline": active.outline,
            "position": active.position,
        }
        dlg = SubtitleStyleDialog(active, self)
        dlg.stylePreview.connect(self._apply_sub_style_preview)
        # Make sure a cue is visible while the dialog is open so the user
        # sees live changes. If no cue covers the playhead, jump to the
        # first cue so they have something to style against.
        if active.cues and not active.cue_at(self.timeline.playhead()):
            self.timeline.set_playhead(active.cues[0][0] + 0.05)
        result = dlg.exec()
        if result == QDialog.Accepted:
            vals = dlg.result_values() or saved
            active.font_family = vals.get("font_family", active.font_family)
            active.font_size = vals["font_size"]
            active.primary_color = vals["primary_color"]
            active.outline_color = vals["outline_color"]
            active.outline = vals["outline"]
            active.position = vals["position"]
            self.status.showMessage("Style des sous-titres mis à jour.", 3000)
        else:
            # Revert — the live preview wrote changes into `active` as the
            # user typed; roll them back now.
            for k, v in saved.items():
                setattr(active, k, v)
        self._refresh_subtitle_overlay()

    def _apply_sub_style_preview(self, vals: dict) -> None:
        """Called by SubtitleStyleDialog on every widget change. Writes
        the in-progress SRT/VTT style onto the active sub and repaints the
        overlay so the user sees the result in real time."""
        active = next((s for s in self._subs if s.active), None)
        if active is None or active.path.suffix.lower() in {".ass", ".ssa"}:
            return
        active.font_family = vals.get("font_family", active.font_family)
        active.font_size = int(vals.get("font_size", active.font_size))
        active.primary_color = vals.get("primary_color", active.primary_color)
        active.outline_color = vals.get("outline_color", active.outline_color)
        active.outline = int(vals.get("outline", active.outline))
        active.position = vals.get("position", active.position)
        self._refresh_subtitle_overlay()

    # --- subtitle sync ------------------------------------------------

    def _on_sub_sync_requested(self) -> None:
        active = next((s for s in self._subs if s.active), None)
        if active is None:
            _show_information(
                self, "Aucun sous-titre actif",
                "Importez un fichier de sous-titres et activez-le avant de le synchroniser.",
            )
            return
        if active.path.suffix.lower() in {".ass", ".ssa"}:
            _show_information(
                self, "Synchronisation ASS/SSA indisponible",
                "La synchronisation BOITIER nécessite des répliques SRT/VTT analysées. "
                "Les fichiers ASS/SSA sont exportés tels quels; synchronisez-les au préalable "
                "dans un éditeur de sous-titres.",
            )
            return
        if not active.cues:
            _show_information(
                self, "Aucune réplique détectée",
                "La synchronisation BOITIER nécessite des répliques SRT/VTT "
                "analysées. Vérifiez le fichier ou synchronisez-le dans un "
                "éditeur de sous-titres.",
            )
            return
        # Modeless: a second click raises the existing dialog instead of
        # stacking a new one — lets the user keep scrubbing / playing the
        # video while dragging the offset slider and seeing the overlay
        # shift in real time.
        existing = getattr(self, "_sync_dialog", None)
        if existing is not None and existing.isVisible():
            existing.raise_()
            existing.activateWindow()
            return
        sync_target = active
        saved_offset = sync_target.offset_ms
        dlg = SubtitleSyncDialog(sync_target, self)
        dlg.offsetPreview.connect(
            lambda offset_ms, target=sync_target:
                self._apply_sub_offset_preview(offset_ms, target)
        )

        def _on_closed(result: int) -> None:
            if result != QDialog.Accepted:
                sync_target.offset_ms = saved_offset
                self._refresh_subtitle_overlay()
            elif any(sub is sync_target for sub in self._subs):
                sign = "+" if sync_target.offset_ms > 0 else ""
                self.status.showMessage(
                    f"Décalage des sous-titres : {sign}{sync_target.offset_ms} ms",
                    4000,
                )
            self._sync_dialog = None

        dlg.finished.connect(_on_closed)
        self._sync_dialog = dlg
        dlg.setModal(False)
        # Qt.Tool keeps the dialog floating over the main window without
        # pulling it out of the normal window stack order.
        dlg.setWindowFlag(Qt.Tool, True)
        dlg.show()
        dlg.raise_()
        dlg.activateWindow()

    def _apply_sub_offset_preview(
        self, offset_ms: int, target: SubtitleTrack | None = None,
    ) -> None:
        active = (
            target if target is not None
            else next((s for s in self._subs if s.active), None)
        )
        if active is None or active.path.suffix.lower() in {".ass", ".ssa"}:
            return
        active.offset_ms = int(offset_ms)
        self._refresh_subtitle_overlay()

    def _on_bin_files_dropped(self, paths: list) -> None:
        # Import into the library only - don't auto-append videos to the
        # timeline. User drags to timeline explicitly when they want them.
        files = self._prepare_import_batch([Path(p) for p in paths if p])
        if files:
            self._import_paths(files, append_to_timeline=False)

    # --- browse / batch import ----------------------------------------

    def _prepare_import_batch(self, paths: list[Path]) -> list[Path]:
        """Turn a raw list of dropped/selected paths into the media files
        to import: folders expanded recursively, unsupported files dropped,
        duplicates collapsed, and a big batch confirmed with the user
        first. Returns an empty list when there is nothing to import or the
        user cancelled - nothing is imported until this returns non-empty,
        so no assets exist before the confirmation is answered."""
        files = _expand_media_paths(paths)
        if not files:
            return []
        if not self._confirm_bulk_import(len(files)):
            return []
        return files

    def _confirm_bulk_import(self, count: int) -> bool:
        """Ask before importing a large batch (e.g. a big folder). Small
        imports proceed silently. Returns True to go ahead."""
        if count <= FOLDER_IMPORT_WARN_THRESHOLD:
            return True
        return _ask_yes_no(
            self,
            "Importer plusieurs fichiers ?",
            f"Importer {count} fichiers multimédias ?\n\nCela peut prendre un moment.",
        )

    def _on_browse_requested(self, kind: str) -> None:
        """Empty media-panel area was clicked. Open the native OS file
        picker so the user can select one or many files. Whole folders are
        imported by dragging them in - the native dialog can't select files
        and folders together."""
        kind_filter = {
            "video": VIDEO_FILTERS,
            "audio": AUDIO_FILTERS,
            "image": IMAGE_FILTERS,
            "sub": SUB_FILTERS,
        }.get(kind, ALL_MEDIA_FILTER)
        # Lead with the clicked tab's own type, then every media type.
        filters = ";;".join([kind_filter, ALL_MEDIA_FILTER, "Tous les fichiers (*)"])
        paths, _ = QFileDialog.getOpenFileNames(
            self, "Ajouter des fichiers multimédias", "", filters,
        )
        # The visible filter is a convenience, not enforcement: run the
        # selection through the same expansion/filter gate as a drop.
        files = self._prepare_import_batch([Path(p) for p in paths if p])
        if not files:
            return
        # No success count afterwards: `_import_paths` skips files it can't
        # open (and bails out entirely if ffmpeg is missing), so a count of
        # selected files would claim imports that did not happen. The clip
        # bin filling in is the feedback, same as a drop.
        self._import_paths(files, append_to_timeline=False)

    def _on_add_media_clicked(self) -> None:
        """Reuse the selected media tab's normal multi-file import path."""
        kinds = ("video", "audio", "image", "sub")
        index = self.clip_bin.tabs.currentIndex()
        kind = kinds[index] if 0 <= index < len(kinds) else "video"
        self._on_browse_requested(kind)

    def _on_asset_delete_requested(self, asset_id: str) -> None:
        asset = self._assets.get(asset_id)
        if asset is None:
            return
        affected = [c for c in self._clips if c.asset.id == asset_id]
        if self._crop_edit_clip_id in {c.id for c in affected}:
            self._finish_crop_edit(commit=False)
        # Snapshot before deleting so Ctrl+Z can bring it back (state only;
        # the bin tiles themselves aren't in the snapshot).
        self._snapshot()
        # If any timeline clips use this asset, drop them.
        if affected:
            self._clips = [c for c in self._clips if c.asset.id != asset_id]
            self.timeline.set_clips(self._clips)
            if self._preview_clip_id in {c.id for c in affected}:
                self._preview_clip_id = ""
                self.player.setSource(QUrl())
                self._sync_crop_indicator()
        # Drop any added-audio entries that referenced this asset's path.
        doomed = [a.id for a in self._added_audios if a.path == asset.path]
        if doomed:
            for aid in doomed:
                self._destroy_added_player(aid)
            self._added_audios = [
                a for a in self._added_audios if a.id not in doomed
            ]
            self._refresh_added_audio_display()
            self._update_audio_volumes()
        self._assets.pop(asset_id, None)
        self._image_pixmaps.pop(asset_id, None)
        self.clip_bin.remove_asset(asset_id)
        if not self._clips:
            self._halt_playback_no_clips()
        self._sync_selected_clip_ui()
        self._update_range_label()
        self._update_controls_enabled()
        self.status.showMessage(f"Élément supprimé : {asset.path.name}.", 3000)

    def _append_clip_for_asset(self, asset_id: str) -> None:
        self._insert_clip_at(asset_id, sequence_length(self._clips))

    def _insert_clip_at(self, asset_id: str, drop_t: float) -> None:
        """Add a video or image clip to the timeline at `drop_t`. If the
        position falls inside an existing clip, advance to the end of that
        clip so the new one lands cleanly to its right."""
        asset = self._assets.get(asset_id)
        if asset is None or asset.kind not in ("video", "image"):
            return
        self._snapshot()
        start_t = max(0.0, drop_t)
        for c in sort_clips(self._clips):
            if c.timeline_start <= start_t < c.timeline_end:
                start_t = c.timeline_end
        if asset.kind == "image":
            # Image clips land at the compact default card length; the user
            # can stretch them in the properties dialog (bounded by the
            # asset's `duration` cap).
            clip = Clip(
                asset=asset, timeline_start=start_t,
                src_start=0.0, src_end=DEFAULT_IMAGE_DURATION,
            )
        else:
            clip = Clip(asset=asset, timeline_start=start_t)
        self._clips.append(clip)
        self._clips = sort_clips(self._clips)
        self.timeline.set_clips(self._clips)
        self.timeline.select_clip(clip.id)
        if asset.kind == "image":
            self._seed_image_clip_thumbs(clip)
        else:
            self._kick_off_thumbs(clip)
            if asset.has_audio:
                self._kick_off_waveform(clip)
        # For the very first clip, move the playhead onto it so the preview
        # actually shows the first frame instead of staying black at t=0 in
        # an area that may or may not contain the new clip.
        if len(self._clips) == 1:
            self.timeline.set_playhead(clip.timeline_start)
        if not self._preview_clip_id:
            self._set_preview_clip(clip)
        # Refresh the preview so the video item is visible + positioned on
        # the right frame as soon as the clip lands on the timeline.
        self._drive_main_player_from_playhead()
        self._sync_selected_clip_ui()
        self._update_range_label()
        self._update_controls_enabled()

    def _seed_image_clip_thumbs(self, clip: Clip) -> None:
        """Image clips never run a thumbnail worker — the asset is the only
        'frame'. Seed `thumb_pixmaps` with one scaled pixmap so the timeline
        strip renders it like a tiled backdrop."""
        pm = self._image_pixmaps.get(clip.asset.id)
        if pm is None:
            img = clip.asset.thumb
            if img is not None:
                pm = QPixmap.fromImage(img)
                self._image_pixmaps[clip.asset.id] = pm
        if pm is not None:
            clip.thumb_pixmaps = [pm]

    def _on_asset_dropped_on_timeline(
        self, asset_id: str, drop_t: float, lane: int = 1,
    ) -> None:
        asset = self._assets.get(asset_id)
        if asset is None:
            return
        if asset.kind == "audio":
            self._append_added_audio(
                asset.path, initial_offset=drop_t, lane=int(lane),
            )
        else:
            # Video + image both go to the single video track.
            self._insert_clip_at(asset_id, drop_t)

    def _on_video_file_dropped(self, path: str, drop_t: float) -> None:
        p = Path(path)
        if not p.exists():
            return
        # Reuse an already-imported asset for the same file.
        existing = next(
            (a for a in self._assets.values() if a.path == p), None,
        )
        if existing is not None:
            self._insert_clip_at(existing.id, drop_t)
            return
        try:
            info = ff.probe(p)
        except ff.FFmpegMissingError as exc:
            _show_critical(self, "Dépendance manquante", str(exc))
            return
        except Exception as exc:  # noqa: BLE001
            _show_warning(self, f"Impossible d’ouvrir {p.name}", str(exc))
            return
        asset = MediaAsset(
            path=p, duration=info.duration,
            width=info.width, height=info.height, fps=info.fps,
            has_audio=info.has_audio, kind="video",
        )
        self._assets[asset.id] = asset
        self.clip_bin.add_asset(asset)
        self._insert_clip_at(asset.id, drop_t)

    def _set_preview_clip(self, clip: Clip) -> None:
        self._preview_clip_id = clip.id
        self.video_view.set_native_size(clip.asset.width, clip.asset.height)
        self.crop_overlay.set_video_aspect(clip.asset.width / max(1, clip.asset.height))
        if clip.asset.kind == "image":
            # Image clips don't drive the media player — they're a static
            # pixmap overlay. Drop the player sources so no background
            # audio leaks through.
            self.player.pause()
            self.player.setSource(QUrl())
            self.clip_audio_player.pause()
            self.clip_audio_player.setSource(QUrl())
            pm = self._image_pixmaps.get(clip.asset.id)
            if pm is None and clip.asset.thumb is not None:
                pm = QPixmap.fromImage(clip.asset.thumb)
                self._image_pixmaps[clip.asset.id] = pm
            if pm is not None:
                self.video_view.show_image(pm, clip.asset.width, clip.asset.height)
            self._update_audio_volumes()
            self._sync_crop_indicator()
            return
        # Video path (unchanged).
        self.video_view.hide_image()
        # Pause before swapping sources — some Qt backends inherit the
        # previous media's playback state when a new source is loaded.
        self.player.pause()
        self.player.setSource(QUrl.fromLocalFile(str(clip.path)))
        # Seek to the frame under the playhead for this clip, not the clip's
        # trim start, so the preview reflects "current selection".
        t = self.timeline.playhead()
        src_t = clip.src_for_timeline(t)
        self.player.setPosition(int(max(0.0, src_t) * 1000))
        # And pause again in case the backend kicked into PlayingState
        # during the load. Timer is the only thing allowed to start playback.
        if not self._play_timer.isActive():
            self.player.pause()
        # Swap the unlinked-audio player's source so it's ready if this
        # clip is unlinked (otherwise the first tick picks it up late).
        self.clip_audio_player.pause()
        self.clip_audio_player.setSource(QUrl.fromLocalFile(str(clip.path)))
        self._update_audio_volumes()
        self._sync_crop_indicator()

    def _kick_off_thumbs(self, clip: Clip) -> None:
        # More thumbs for longer clips so the strip actually shows the scene
        # changing. Capped so import time stays tolerable.
        dur = max(1.0, clip.asset.duration)
        count = max(16, min(60, int(dur)))
        thread, worker = start_thumbnails(clip.id, clip.path, clip.asset.duration, count=count)
        worker.finished.connect(self._on_thumbs_ready, Qt.QueuedConnection)
        worker.failed.connect(self._on_thumb_error, Qt.QueuedConnection)
        thread.finished.connect(
            lambda cid=clip.id, t=thread: self._thumb_done(cid, t),
            Qt.QueuedConnection,
        )
        self._thumb_threads[clip.id] = thread
        self._thumb_workers[clip.id] = worker
        thread.start()

    def _kick_off_waveform(self, clip: Clip) -> None:
        thread, worker = start_waveform(clip.id, clip.path)
        worker.finished.connect(self._on_waveform_ready, Qt.QueuedConnection)
        worker.failed.connect(self._on_waveform_error, Qt.QueuedConnection)
        thread.finished.connect(
            lambda cid=clip.id, t=thread: self._wave_done(cid, t),
            Qt.QueuedConnection,
        )
        self._wave_threads[clip.id] = thread
        self._wave_workers[clip.id] = worker
        thread.start()

    def _thumb_done(self, clip_id: str, thread: QThread) -> None:
        _forget_worker(self._thumb_threads, self._thumb_workers,
                       clip_id, thread)

    def _wave_done(self, clip_id: str, thread: QThread) -> None:
        _forget_worker(self._wave_threads, self._wave_workers,
                       clip_id, thread)

    def _on_thumbs_ready(self, clip_id: str, images: list) -> None:
        # `ThumbnailWorker.run` has no cancellation check before its final
        # emit, and a retired worker finishes on its own schedule - so a
        # result can arrive after a project swap and resolve against the
        # incoming clip that reuses this id. The registry entry is the
        # identity token; `sender()` is what the connection makes
        # available without giving up the bound-method receiver that keeps
        # this slot on the GUI thread.
        if self._thumb_workers.get(clip_id) is not self.sender():
            return
        clip = next((c for c in self._clips if c.id == clip_id), None)
        if not clip:
            return
        clip.thumbs = images
        clip.thumb_pixmaps = [QPixmap.fromImage(img) for img in images]
        if images and clip.asset.thumb is None:
            clip.asset.thumb = images[len(images) // 2]
            self.clip_bin.set_asset_thumb(clip.asset.id, clip.asset.thumb)
        self.timeline.update()

    def _on_thumb_error(self, _clip_id: str, msg: str) -> None:
        self.status.showMessage(f"Erreur de miniature : {msg}", 4000)

    def _on_waveform_ready(self, clip_id: str, peaks: list, rate: int) -> None:
        if self._wave_workers.get(clip_id) is not self.sender():
            return
        clip = next((c for c in self._clips if c.id == clip_id), None)
        if clip and peaks:
            clip.waveform_peaks = list(peaks)
            clip.waveform_rate = int(rate)
            self.timeline.update()

    def _on_waveform_error(self, _clip_id: str, _msg: str) -> None:
        pass

    # --- navigation helpers ------------------------------------------

    def _current_fps(self) -> float:
        c = self._current_preview_clip()
        if c is None:
            c = self._clips[0] if self._clips else None
        if c is not None and c.asset.fps > 0:
            return float(c.asset.fps)
        return 30.0

    def _step_playhead(self, delta_s: float) -> None:
        if self._play_timer.isActive():
            # Pause so the stepped frame actually stays visible.
            self._toggle_play()
        t = self.timeline.playhead() + delta_s
        t = max(0.0, min(self._total_playback_length(), t))
        self.timeline.set_playhead(t)

    def _next_frame(self) -> None:
        self._step_playhead(1.0 / self._current_fps())

    def _prev_frame(self) -> None:
        self._step_playhead(-1.0 / self._current_fps())

    def _jump_selected_clip_start(self) -> None:
        c = self._selected_clip() or clip_at_timeline(self._clips, self.timeline.playhead())
        if c is not None:
            self.timeline.set_playhead(c.timeline_start)
        else:
            self.timeline.set_playhead(0.0)

    def _jump_selected_clip_end(self) -> None:
        c = self._selected_clip() or clip_at_timeline(self._clips, self.timeline.playhead())
        if c is not None:
            self.timeline.set_playhead(max(0.0, c.timeline_end - 1e-3))
        else:
            self.timeline.set_playhead(self._total_playback_length())

    def _all_clip_edges(self) -> list[float]:
        edges = [0.0, self._total_playback_length()]
        for c in self._clips:
            edges.append(c.timeline_start)
            edges.append(c.timeline_end)
        return sorted(set(edges))

    def _jump_prev_clip_edge(self) -> None:
        t = self.timeline.playhead()
        prev = [e for e in self._all_clip_edges() if e < t - 1e-3]
        if prev:
            self.timeline.set_playhead(prev[-1])

    def _jump_next_clip_edge(self) -> None:
        t = self.timeline.playhead()
        nxt = [e for e in self._all_clip_edges() if e > t + 1e-3]
        if nxt:
            self.timeline.set_playhead(nxt[0])

    def _on_escape_pressed(self) -> None:
        if self.crop_btn.isChecked():
            self.crop_btn.setChecked(False)

    # --- selection / editing -----------------------------------------

    def _selected_clip(self) -> Clip | None:
        sid = self.timeline.selected_id()
        return next((c for c in self._clips if c.id == sid), None)

    def _sync_selected_clip_ui(self) -> None:
        # The settings panel is gone; the transport just shows sequence info.
        pass

    def _on_clip_selected(self, clip_id: str) -> None:
        # Leaving a clip means leaving its crop edit. Auto-confirm rather
        # than discard: what the user can see on screen becomes the
        # document state, and Escape stays the way to throw a draft away.
        # Re-selecting the clip already being edited is not a departure.
        if self._crop_edit_clip_id and self._crop_edit_clip_id != clip_id:
            self._finish_crop_edit(commit=True)
        c = next((c for c in self._clips if c.id == clip_id), None)
        if c and self._preview_clip_id != c.id:
            self._set_preview_clip(c)
        self._sync_selected_clip_ui()
        self._update_audio_volumes()
        self._update_controls_enabled()

    def _on_clip_range_changed(self, _id: str, _s: float, _e: float) -> None:
        self._snapshot()
        self._clips = sort_clips(self._clips)
        self.timeline.set_clips(self._clips)
        self._sync_selected_clip_ui()
        self._update_range_label()

    def _on_clip_moved(self, _id: str, _start: float) -> None:
        self._snapshot()
        self._clips = sort_clips(self._clips)
        self.timeline.set_clips(self._clips)
        self._update_range_label()

    def _open_clip_properties(self, clip_id: str) -> None:
        c = next((c for c in self._clips if c.id == clip_id), None)
        if c is None:
            return
        dlg = ClipPropertiesDialog(c, self)
        if dlg.exec() == QDialog.Accepted:
            vals = dlg.result_values() or {}
            changed = (
                abs(c.speed - vals["speed"]) > 1e-6
                or abs(c.src_start - vals["src_start"]) > 1e-4
                or abs(c.src_end - vals["src_end"]) > 1e-4
                or c.muted != vals["muted"]
                or abs(c.audio_volume - vals["audio_volume"]) > 1e-6
            )
            if not changed:
                return
            self._snapshot()
            c.speed = vals["speed"]
            c.src_start = vals["src_start"]
            c.src_end = vals["src_end"]
            c.muted = vals["muted"]
            c.audio_volume = vals["audio_volume"]
            self.timeline.set_clips(self._clips)
            self._update_range_label()
            self._update_audio_volumes()

    def _split_at_playhead(self) -> None:
        t = self.timeline.playhead()
        # If an added-audio clip is selected, split that first.
        sel_audio_id = self.timeline._added_audio_selected_id
        if sel_audio_id:
            audio = next((a for a in self._added_audios if a.id == sel_audio_id), None)
            if audio is not None and audio.offset <= t < audio.timeline_end:
                self._split_added_audio_at(audio, t)
                return
        c = clip_at_timeline(self._clips, t)
        if c is not None:
            self._snapshot()
            new = split_clip(c, t)
            if new is None:
                self._undo_stack.pop()
                self.status.showMessage("La tête de lecture est trop près du bord d’un clip.", 3000)
                return
            self._clips.append(new)
            self._clips = sort_clips(self._clips)
            self.timeline.set_clips(self._clips)
            self.timeline.select_clip(new.id)
            self._sync_selected_clip_ui()
            self._drive_main_player_from_playhead()
            return
        # No video clip — try any added-audio under the playhead.
        audio = next(
            (a for a in self._added_audios if a.offset <= t < a.timeline_end),
            None,
        )
        if audio is not None:
            self._split_added_audio_at(audio, t)
            return
        self.status.showMessage("La tête de lecture ne se trouve pas sur un clip.", 3000)

    def _split_added_audio_at(self, audio: AddedAudio, t: float) -> None:
        self._snapshot()
        new = split_added_audio(audio, t)
        if new is None:
            self._undo_stack.pop()
            self.status.showMessage("La tête de lecture est trop près du bord d’un clip audio.", 3000)
            return
        new.peaks = audio.peaks
        new.rate = audio.rate
        self._added_audios.append(new)
        self._create_added_player(new)
        self._refresh_added_audio_display()
        self._sync_added_audio_playback()
        self._update_controls_enabled()

    def _merge_added_audio(self, audio: AddedAudio) -> None:
        same_file = sorted(
            [a for a in self._added_audios
             if a.path == audio.path and a.lane == audio.lane],
            key=lambda a: a.offset,
        )
        idx = next((i for i, a in enumerate(same_file) if a.id == audio.id), -1)
        if idx < 0:
            return
        merged = False
        # Try merge with next neighbour first.
        if idx + 1 < len(same_file):
            nxt = same_file[idx + 1]
            if (abs(audio.src_end - nxt.src_start) < 0.05
                    and abs(audio.timeline_end - nxt.offset) < 0.05):
                self._snapshot()
                audio.src_end = nxt.src_end
                self._destroy_added_player(nxt.id)
                self._added_audios = [a for a in self._added_audios if a.id != nxt.id]
                merged = True
        # If not merged with next, try previous.
        if not merged and idx - 1 >= 0:
            prev = same_file[idx - 1]
            if (abs(prev.src_end - audio.src_start) < 0.05
                    and abs(prev.timeline_end - audio.offset) < 0.05):
                self._snapshot()
                prev.src_end = audio.src_end
                self._destroy_added_player(audio.id)
                self._added_audios = [a for a in self._added_audios if a.id != audio.id]
                merged = True
        if merged:
            self._refresh_added_audio_display()
            self._sync_added_audio_playback()
            self._update_controls_enabled()
            self.status.showMessage("Clips audio fusionnés.", 2500)
        else:
            self.status.showMessage(
                "Aucun clip audio adjacent de la même source à fusionner.", 3500,
            )

    def _merge_with_next_clip(self) -> None:
        """Inverse of split — merge the selected clip with the next one
        when they came from the same asset with continuous source/timeline
        endpoints."""
        self._do_merge(direction=+1)

    def _merge_with_previous_clip(self) -> None:
        """Merge the selected clip with the previous one (Shift+M)."""
        self._do_merge(direction=-1)

    def _on_merge_button_clicked(self) -> None:
        """Merge-button entry point that lets the user pick a direction when
        both neighbours are mergeable instead of silently picking 'next'."""
        # Selected audio takes priority over video-at-playhead.
        sel_audio_id = self.timeline._added_audio_selected_id
        if sel_audio_id:
            audio = next((a for a in self._added_audios if a.id == sel_audio_id), None)
            if audio is not None:
                self._merge_added_audio(audio)
                return
        c = self._selected_clip() or (
            clip_at_timeline(self._clips, self.timeline.playhead())
            if self._clips else None
        )
        if c is None:
            self.status.showMessage("Sélectionnez un clip à fusionner.", 3000)
            return
        dirs = self._available_merge_directions(c)
        if not dirs:
            self.status.showMessage(
                "Aucun clip adjacent de la même source à fusionner.", 3500,
            )
            return
        if len(dirs) == 1:
            self._do_merge(direction=+1 if "next" in dirs else -1)
            return
        menu = QMenu(self)
        menu.addAction("Fusionner avec le précédent", self._merge_with_previous_clip)
        menu.addAction("Fusionner avec le suivant", self._merge_with_next_clip)
        pos = self.merge_btn.mapToGlobal(self.merge_btn.rect().bottomLeft())
        menu.exec(pos)

    def _available_merge_directions(self, c: Clip) -> set[str]:
        """Return which sides (`"prev"`, `"next"`) of `c` are mergeable —
        adjacent, same source, continuous src+timeline, same speed."""
        ordered = sort_clips(self._clips)
        idx = next((i for i, cc in enumerate(ordered) if cc.id == c.id), -1)
        if idx < 0:
            return set()
        def compat(left: Clip, right: Clip) -> bool:
            return (
                left.asset.id == right.asset.id
                and abs(left.src_end - right.src_start) < 0.05
                and abs(left.timeline_end - right.timeline_start) < 0.05
                and abs(left.speed - right.speed) < 1e-3
            )
        dirs: set[str] = set()
        if idx + 1 < len(ordered) and compat(c, ordered[idx + 1]):
            dirs.add("next")
        if idx - 1 >= 0 and compat(ordered[idx - 1], c):
            dirs.add("prev")
        return dirs

    def _do_merge(self, direction: int) -> None:
        c = self._selected_clip() or clip_at_timeline(self._clips, self.timeline.playhead())
        if c is None:
            self.status.showMessage("Sélectionnez un clip à fusionner.", 3000)
            return
        ordered = sort_clips(self._clips)
        idx = next((i for i, cc in enumerate(ordered) if cc.id == c.id), -1)
        if idx < 0:
            return
        other_idx = idx + direction
        if other_idx < 0 or other_idx >= len(ordered):
            side = "right" if direction > 0 else "left"
            self.status.showMessage(f"Aucun clip à fusionner à {side}.", 3000)
            return
        other = ordered[other_idx]
        left, right = (other, c) if direction < 0 else (c, other)
        if (
            left.asset.id != right.asset.id
            or abs(left.src_end - right.src_start) > 0.05
            or abs(left.timeline_end - right.timeline_start) > 0.05
            or abs(left.speed - right.speed) > 1e-3
        ):
            self.status.showMessage(
                "Vous ne pouvez fusionner que des clips adjacents issus de la même source.", 3500,
            )
            return
        self._snapshot()
        left.src_end = right.src_end
        self._clips = [cc for cc in self._clips if cc.id != right.id]
        self.timeline.set_clips(self._clips)
        self.timeline.select_clip(left.id)
        self._drive_main_player_from_playhead()
        self._update_range_label()
        self.status.showMessage("Clips fusionnés.", 2500)

    def _delete_selected_clip(self) -> None:
        c = self._selected_clip()
        if c:
            self._delete_clip_by_id(c.id)
            return
        sel_audio_id = self.timeline._added_audio_selected_id
        if sel_audio_id:
            self.timeline._added_audio_selected_id = ""
            self._remove_added_audio(sel_audio_id)
            return

    def _on_clip_move_to_start(self, clip_id: str) -> None:
        self._ripple_move_clip(clip_id, 0.0)

    def _on_clip_move_to_playhead(self, clip_id: str) -> None:
        # The playhead is a target reference here, not something that moves.
        self._ripple_move_clip(clip_id, self.timeline.playhead())

    def _ripple_move_clip(self, clip_id: str, target_start: float) -> None:
        """Send a visual clip to `target_start` as one undoable action.

        This is the zero-drag way to close the leading gap left behind by
        trimming the head off the first clip, which otherwise strands the
        beginning of a long sequence off to the left. `plan_ripple_move`
        owns the position math; this only applies it and republishes.

        AddedAudio is untouched: it is an independent absolute-time layer
        with no stored link to any clip, so moving video must not guess at
        a sync relationship the project does not record.
        """
        plan = plan_ripple_move(self._clips, clip_id, target_start)
        if plan is None:
            return
        self._snapshot()
        self._apply_start_plan(plan)
        self._clips = sort_clips(self._clips)
        self.timeline.set_clips(self._clips)
        self.timeline.select_clip(clip_id)
        self._sync_selected_clip_ui()
        self._update_range_label()
        self._drive_main_player_from_playhead()
        self.status.showMessage("Clip déplacé.", 2000)

    def _apply_start_plan(self, plan: dict[str, float]) -> None:
        """Write the new timeline starts from a position plan.

        Detached clip audio is pinned to absolute timeline time, exactly as
        dragging a clip already treats it. Compensate the offset so no plan
        - ripple move, gap close or ripple delete - slides it out of sync.
        Clips missing from the plan keep their current position.
        """
        for c in self._clips:
            if c.id not in plan:
                continue
            new_start = plan[c.id]
            if not c.linked_audio:
                c.audio_offset += c.timeline_start - new_start
            c.timeline_start = new_start

    def _on_clip_close_gap_left(self, clip_id: str) -> None:
        """Close the empty gap immediately before a visual clip.

        One undoable action: the clip and everything after it slide left by
        exactly the gap width, so deliberate gaps further along survive.
        AddedAudio is untouched - it is an independent absolute-time layer
        with no stored link to any clip.
        """
        plan = plan_close_gap_left(self._clips, clip_id)
        if plan is None:
            self.status.showMessage("Aucun espace à fermer.", 2000)
            return
        self._snapshot()
        self._apply_start_plan(plan)
        self._clips = sort_clips(self._clips)
        self.timeline.set_clips(self._clips)
        self.timeline.select_clip(clip_id)
        self._sync_selected_clip_ui()
        self._update_range_label()
        self._drive_main_player_from_playhead()
        self.status.showMessage("Espace fermé.", 2000)

    def _on_clip_delete_requested(self, clip_id: str) -> None:
        self._delete_clip_by_id(clip_id)

    def _on_clip_ripple_delete(self, clip_id: str) -> None:
        """Delete a visual clip and close the time it occupied.

        Distinct from ordinary Delete, which leaves the vacated span as a
        gap. Both share `_delete_clip_by_id()` so the "last clip removed"
        cleanup (preview, playback, export enablement) is not duplicated;
        the only difference is the position plan handed to it, which makes
        this one undoable action rather than a delete plus a move.
        """
        plan = plan_ripple_delete(self._clips, clip_id)
        if plan is None:
            return
        self._delete_clip_by_id(
            clip_id, start_plan=plan,
            message="Clip supprimé et espace refermé.",
        )
        self._drive_main_player_from_playhead()

    def _delete_clip_by_id(self, clip_id: str, *,
                           start_plan: dict[str, float] | None = None,
                           message: str = "Clip supprimé.") -> None:
        if not any(c.id == clip_id for c in self._clips):
            return
        if self._crop_edit_clip_id == clip_id:
            # The crop owner is going away; committing into it would write
            # to an orphan. Other clips' sessions are unaffected.
            self._finish_crop_edit(commit=False)
        self._snapshot()
        self._clips = [cc for cc in self._clips if cc.id != clip_id]
        if start_plan is not None:
            # Ripple variant: reposition the survivors inside the same
            # snapshot so undo restores the clip and the layout in one step.
            self._apply_start_plan(start_plan)
            self._clips = sort_clips(self._clips)
        self.timeline.set_clips(self._clips)
        self._sync_selected_clip_ui()
        self._update_range_label()
        if not self._clips:
            self._halt_playback_no_clips()
        elif self._preview_clip_id == clip_id:
            self._preview_clip_id = ""
            first = self._clips[0]
            self._set_preview_clip(first)
            self.timeline.select_clip(first.id)
        self.status.showMessage(message, 2500)

    def _halt_playback_no_clips(self) -> None:
        """Called when the timeline's clip list emptied out. Stops the
        video player and the unlinked-clip player; added audio keeps
        playing if there are still entries."""
        self.player.setSource(QUrl())
        self.clip_audio_player.pause()
        self.clip_audio_player.setSource(QUrl())
        self._preview_clip_id = ""
        self._sync_crop_indicator()
        if not self._added_audios:
            # Nothing at all to play — fully stop playback.
            if self._play_timer.isActive():
                self._play_timer.stop()
            self._pause_all_added_players()
            _swap_btn_icon(self.play_btn, "play")
        self._update_controls_enabled()

    def _on_audio_offset_changed(self, _clip_id: str, _offset: float) -> None:
        self._snapshot()
        self._sync_clip_audio_playback()

    def _on_clip_audio_remove_requested(self, clip_id: str) -> None:
        c = next((cc for cc in self._clips if cc.id == clip_id), None)
        if c is None or not c.asset.has_audio:
            return
        self._snapshot()
        c.audio_removed = True
        c.linked_audio = True
        c.audio_offset = 0.0
        self.timeline.set_clips(self._clips)
        self._update_audio_volumes()
        self._sync_clip_audio_playback()
        self.status.showMessage(
            "Audio retiré — cliquez sur le maillon pour le rétablir.", 3500,
        )

    # --- timeline region actions -------------------------------------

    def _on_selection_changed(self, start: float, end: float) -> None:
        if end <= start:
            self.status.clearMessage()
        else:
            self.status.showMessage(f"Zone sélectionnée : {_fmt(start)} → {_fmt(end)}  ({_fmt(end - start)})", 0)

    def _on_region_delete(self, start: float, end: float) -> None:
        self._cancel_crop_edit_for_region_change()
        self._snapshot()
        self._clips = delete_region(self._clips, start, end)
        self._delete_added_audio_region(start, end)
        self.timeline.set_clips(self._clips)
        self._refresh_added_audio_display()
        self.timeline.clear_selection()
        self._sync_selected_clip_ui()
        self._update_range_label()
        if not self._clips:
            self._halt_playback_no_clips()

    def _on_region_crop(self, start: float, end: float) -> None:
        self._cancel_crop_edit_for_region_change()
        self._snapshot()
        self._clips = keep_only_region(self._clips, start, end)
        self._crop_added_audio_to_region(start, end)
        self.timeline.set_clips(self._clips)
        self._refresh_added_audio_display()
        self.timeline.clear_selection()
        self._sync_selected_clip_ui()
        self._update_range_label()
        self.timeline.set_playhead(0.0)

    def _delete_added_audio_region(self, start: float, end: float) -> None:
        if end <= start:
            return
        dur = end - start
        kept: list[AddedAudio] = []
        for a in self._added_audios:
            ae = a.timeline_end
            if ae <= start:
                kept.append(a)
            elif a.offset >= end:
                a.offset -= dur
                kept.append(a)
            elif a.offset >= start and ae <= end:
                self._destroy_added_player(a.id)
            elif a.offset < start and ae > end:
                right = a.clone()
                right.id = __import__("uuid").uuid4().hex[:8]
                right.src_start = a.src_for_timeline(end)
                a.src_end = a.src_for_timeline(start)
                right.offset = start
                kept.append(a)
                kept.append(right)
                self._create_added_player(right)
            elif a.offset < start:
                a.src_end = a.src_for_timeline(start)
                kept.append(a)
            else:
                a.src_start = a.src_for_timeline(end)
                a.offset = start
                kept.append(a)
        self._added_audios = kept

    def _crop_added_audio_to_region(self, start: float, end: float) -> None:
        if end <= start:
            return
        kept: list[AddedAudio] = []
        for a in self._added_audios:
            ae = a.timeline_end
            if ae <= start or a.offset >= end:
                self._destroy_added_player(a.id)
                continue
            new_src_start = a.src_for_timeline(start) if a.offset < start else a.src_start
            new_src_end = a.src_for_timeline(end) if ae > end else a.src_end
            a.src_start = new_src_start
            a.src_end = new_src_end
            a.offset = max(0.0, a.offset - start)
            kept.append(a)
        self._added_audios = kept

    def _on_region_export(self, start: float, end: float) -> None:
        self._region_export_range = (start, end)
        try:
            self._on_export_clicked()
        finally:
            self._region_export_range = None

    # --- player -------------------------------------------------------

    def _on_preview_volume_changed(self, value: int) -> None:
        self._preview_master_volume = max(0.0, min(1.0, int(value) / 100.0))
        self._update_audio_volumes()

    def _on_preview_mute_toggled(self, muted: bool) -> None:
        self._preview_muted = bool(muted)
        self._update_audio_volumes()
        _swap_btn_icon(self.volume_btn, "volume-muted" if muted else "volume")
        self.volume_btn.setToolTip(
            "Activer le son de l’aperçu" if muted else "Couper le son de l’aperçu"
        )

    def _toggle_preview_fullscreen(self) -> None:
        if self._preview_fullscreen_dialog is not None:
            self._preview_fullscreen_dialog.reject()
            return
        dialog = QDialog(self, Qt.Dialog | Qt.FramelessWindowHint)
        dialog.setObjectName("PreviewFullscreenDialog")
        dialog.setWindowTitle("Aperçu vidéo — plein écran")
        layout = QVBoxLayout(dialog)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self._preview_fullscreen_crop_overlay_visible = self.crop_overlay.isVisible()
        self.crop_overlay.hide()
        self.video_view.setParent(dialog)
        layout.addWidget(self.video_view)
        self._preview_fullscreen_dialog = dialog
        dialog.finished.connect(self._restore_preview_fullscreen)
        _swap_btn_icon(self.preview_fullscreen_btn, "exitfullscreen")
        self.preview_fullscreen_btn.setToolTip("Quitter le plein écran (Échap)")
        dialog.showFullScreen()
        dialog.activateWindow()

    def _restore_preview_fullscreen(self, _result: int = 0) -> None:
        dialog = self._preview_fullscreen_dialog
        self._preview_fullscreen_dialog = None
        if self.video_view.parentWidget() is dialog:
            self.video_view.setParent(self.video_container)
            self.video_view.setGeometry(self.video_container.rect())
            self.video_view.show()
        self.crop_overlay.setGeometry(self.video_container.rect())
        self.crop_overlay.setVisible(self._preview_fullscreen_crop_overlay_visible)
        self.crop_overlay.raise_()
        self._position_preview_timecode()
        _swap_btn_icon(self.preview_fullscreen_btn, "fullscreen")
        self.preview_fullscreen_btn.setToolTip("Afficher l’aperçu en plein écran")
        if dialog is not None:
            dialog.deleteLater()

    def _toggle_play(self) -> None:
        if self._play_timer.isActive():
            self._play_timer.stop()
            self.player.pause()
            self._pause_all_added_players()
            self.clip_audio_player.pause()
            _swap_btn_icon(self.play_btn, "play")
            self._play_region = None
            return
        # Need at least one clip OR one added-audio entry to play.
        if not self._clips and not self._added_audios:
            return
        # If a region is selected, play only that region.
        sel_s = self.timeline._sel_start
        sel_e = self.timeline._sel_end
        if sel_e > sel_s:
            self._play_region = (sel_s, sel_e)
            if self.timeline.playhead() < sel_s or self.timeline.playhead() >= sel_e - 1e-3:
                self.timeline.set_playhead(sel_s, emit=False)
        else:
            self._play_region = None
            total = self._total_playback_length()
            if self.timeline.playhead() >= total - 1e-3:
                self.timeline.set_playhead(0.0, emit=False)
        self._update_audio_volumes()
        self._play_last_wall = time.monotonic()
        self._play_timer.start()
        self._drive_main_player_from_playhead()
        self._sync_clip_audio_playback()
        self._sync_added_audio_playback()
        _swap_btn_icon(self.play_btn, "pause")

    def _total_playback_length(self) -> float:
        clip_end = sequence_length(self._clips)
        audio_end = max(
            (a.timeline_end for a in self._added_audios), default=0.0,
        )
        return max(clip_end, audio_end)

    def _on_play_tick(self) -> None:
        now = time.monotonic()
        dt = now - self._play_last_wall
        self._play_last_wall = now
        new_t = self.timeline.playhead() + dt
        if self._play_region is not None:
            end = self._play_region[1]
            if new_t >= end:
                new_t = end
                self.timeline.set_playhead(new_t, emit=False)
                self._toggle_play()
                return
        else:
            total = self._total_playback_length()
            if total > 0 and new_t >= total:
                new_t = total
                self.timeline.set_playhead(new_t, emit=False)
                self._toggle_play()
                return
        self.timeline.set_playhead(new_t, emit=False)
        self._drive_main_player_from_playhead()
        self._sync_clip_audio_playback()
        self._sync_added_audio_playback()
        self._refresh_subtitle_overlay()
        self._update_timecode_display()

    def _drive_main_player_from_playhead(self) -> None:
        """Make the main player mirror where the playhead is on the timeline.
        When the play timer is idle this just seeks so the preview shows the
        right frame; it never auto-plays."""
        t = self.timeline.playhead()
        clip = clip_at_timeline(self._clips, t) if self._clips else None
        if clip is None:
            if self.player.playbackState() == QMediaPlayer.PlayingState:
                self.player.pause()
            self.video_view.set_video_visible(False)
            self.video_view.hide_image()
            # Nothing is on screen, so `_preview_clip_id` no longer
            # describes what the user is looking at: hide rather than
            # keep matting a picture that is not there.
            self.video_view.set_crop_indicator(None)
            return
        if clip.id != self._preview_clip_id:
            self._set_preview_clip(clip)
        else:
            # Same clip id, but the previous tick may have blanked the
            # indicator on a gap - or undo may have re-committed the crop
            # under the same preview. Cheap and idempotent.
            self._sync_crop_indicator()
        if clip.asset.kind == "image":
            # Keep the image pinned on screen. The play timer continues to
            # advance the playhead so the image clip occupies its timeline
            # span just like a video clip would.
            if self.player.playbackState() == QMediaPlayer.PlayingState:
                self.player.pause()
            pm = self._image_pixmaps.get(clip.asset.id)
            if pm is not None:
                self.video_view.show_image(pm, clip.asset.width, clip.asset.height)
            return
        self.video_view.set_video_visible(True)
        src_t = clip.src_for_timeline(t)
        target_ms = int(max(0.0, src_t) * 1000)
        playing = self._play_timer.isActive()
        # Past the trim end? Keep it paused either way.
        past_end = src_t >= clip.src_end - 0.03
        if not playing:
            if self.player.playbackState() == QMediaPlayer.PlayingState:
                self.player.pause()
            # Still seek so the frame preview updates after loading /
            # splitting / undoing — just don't start playback.
            if abs(self.player.position() - target_ms) > self._SYNC_DRIFT_MS:
                self.player.setPosition(target_ms)
            return
        if past_end:
            if self.player.playbackState() == QMediaPlayer.PlayingState:
                self.player.pause()
            return
        if self.player.playbackState() != QMediaPlayer.PlayingState:
            self.player.setPosition(target_ms)
            self.player.play()
        elif abs(self.player.position() - target_ms) > self._SYNC_DRIFT_MS:
            self.player.setPosition(target_ms)

    def _pause_all_added_players(self) -> None:
        for player in self._added_players.values():
            if player.playbackState() == QMediaPlayer.PlayingState:
                player.pause()

    def _current_preview_clip(self) -> Clip | None:
        return next((c for c in self._clips if c.id == self._preview_clip_id), None)

    def _update_audio_volumes(self) -> None:
        clip = self._current_preview_clip()
        clip_muted = clip is None or clip.muted
        # An unlinked clip's embedded audio is silenced on the main player;
        # the detached audio is routed through `clip_audio_player` instead
        # so it obeys `audio_offset`.
        unlinked = (
            clip is not None
            and clip.asset.has_audio
            and not clip.linked_audio
        )
        has_added = bool(self._added_audios)
        clip_gain = clip.audio_volume if clip is not None else 1.0
        master = max(0.0, min(1.0, self._preview_master_volume))
        default_clip_vol = (
            0.0 if clip_muted
            else max(0.0, min(1.0, 0.7 * clip_gain * master))
        )
        added_gain = max(0.0, min(1.0, self.audio_gain.value() * master))
        orig_vol = max(0.0, min(1.0, self.orig_gain.value() * clip_gain * master))

        if not has_added:
            if unlinked:
                self.audio.setVolume(0.0)
                self.clip_audio_output.setVolume(default_clip_vol)
            else:
                self.audio.setVolume(default_clip_vol)
                self.clip_audio_output.setVolume(0.0)
            for out in self._added_outputs.values():
                out.setVolume(0.0)
            self._apply_preview_mute_state()
            return

        if self.audio_replace_cb.isChecked() or clip_muted:
            self.audio.setVolume(0.0)
            self.clip_audio_output.setVolume(0.0)
        elif unlinked:
            self.audio.setVolume(0.0)
            self.clip_audio_output.setVolume(orig_vol)
        else:
            self.audio.setVolume(orig_vol)
            self.clip_audio_output.setVolume(0.0)
        # Each added-audio item scales the global gain by its own volume.
        # QAudioOutput accepts 0.0-1.0, so anything above 100% is clamped in
        # preview only — export keeps the exact value.
        # An explicitly muted item forces its own factor to zero without
        # touching the stored volume, so the master gain cannot revive it.
        item_volumes = {
            a.id: (0.0 if a.muted else a.volume) for a in self._added_audios
        }
        for aid, out in self._added_outputs.items():
            item_vol = item_volumes.get(aid, 1.0)
            out.setVolume(max(0.0, min(1.0, added_gain * item_vol)))
        self._apply_preview_mute_state()

    def _apply_preview_mute_state(self) -> None:
        muted = bool(self._preview_muted)
        for output in (
            self.audio, self.clip_audio_output, *self._added_outputs.values(),
        ):
            output.setMuted(muted)

    _SYNC_DRIFT_MS = 200

    def _sync_clip_audio_playback(self) -> None:
        """Position the unlinked-clip audio player relative to the clip's
        shifted range. Silent outside [start+offset, end+offset]."""
        clip = self._current_preview_clip()
        if (
            clip is None or not clip.asset.has_audio or clip.linked_audio
            or getattr(clip, "audio_removed", False)
        ):
            if self.clip_audio_player.playbackState() == QMediaPlayer.PlayingState:
                self.clip_audio_player.pause()
            return
        # Load the clip's file into the dedicated player if needed.
        src = QUrl.fromLocalFile(str(clip.path))
        if self.clip_audio_player.source() != src:
            self.clip_audio_player.setSource(src)
        if not self._play_timer.isActive():
            if self.clip_audio_player.playbackState() == QMediaPlayer.PlayingState:
                self.clip_audio_player.pause()
            return
        t = self.timeline.playhead()
        audio_start = clip.timeline_start + clip.audio_offset
        audio_end = clip.timeline_end + clip.audio_offset
        in_range = audio_start <= t < audio_end
        if in_range:
            src_t = clip.src_start + max(0.0, (t - audio_start)) * clip.speed
            target_ms = int(src_t * 1000)
            playing = (
                self.clip_audio_player.playbackState() == QMediaPlayer.PlayingState
            )
            if not playing:
                self.clip_audio_player.setPosition(target_ms)
                self.clip_audio_player.play()
            elif abs(self.clip_audio_player.position() - target_ms) > self._SYNC_DRIFT_MS:
                # Scrub landed us somewhere else — resync.
                self.clip_audio_player.setPosition(target_ms)
        else:
            if self.clip_audio_player.playbackState() == QMediaPlayer.PlayingState:
                self.clip_audio_player.pause()

    def _sync_added_audio_playback(self) -> None:
        """Walk every added-audio entry and start/pause its player based on
        whether the playhead is inside that entry's visible range."""
        if not self._is_playing():
            self._pause_all_added_players()
            return
        t = self.timeline.playhead()
        for audio in self._added_audios:
            player = self._added_players.get(audio.id)
            if player is None or audio.duration <= 0:
                continue
            start = audio.offset
            end = audio.timeline_end
            in_range = start <= t < end
            if in_range:
                src_t = audio.src_start + (t - start)
                target_ms = int(max(0.0, src_t) * 1000)
                playing = (
                    player.playbackState() == QMediaPlayer.PlayingState
                )
                if not playing:
                    player.setPosition(target_ms)
                    player.play()
                elif abs(player.position() - target_ms) > self._SYNC_DRIFT_MS:
                    player.setPosition(target_ms)
            else:
                if player.playbackState() == QMediaPlayer.PlayingState:
                    player.pause()

    def _is_playing(self) -> bool:
        """Playback state is driven entirely by `_play_timer`. Qt's media
        player state is not consulted — some backends eagerly flip into
        PlayingState on setSource, which would otherwise falsely kick
        aux audio players on and produce the "cursor frozen, audio playing,
        button says Play" bug."""
        return self._play_timer.isActive()

    def _on_media_status(self, status: QMediaPlayer.MediaStatus) -> None:
        if status != QMediaPlayer.LoadedMedia:
            return
        c = next((c for c in self._clips if c.id == self._preview_clip_id), None)
        if c is None:
            return
        # Re-seek to the playhead's frame once the media has finished
        # loading (backends can overwrite the earlier setPosition).
        t = self.timeline.playhead()
        src_t = c.src_for_timeline(t)
        self.player.setPosition(int(max(0.0, src_t) * 1000))
        # Defensive: never let the player start playback outside the timer.
        if not self._play_timer.isActive():
            self.player.pause()

    def _on_timeline_playhead(self, t: float) -> None:
        # Keep the timecode display in step no matter how the playhead
        # moved — scrub, keyboard step, Home/End, etc. all route here.
        self._update_timecode_display()
        # User-driven playhead changes pause playback — otherwise the timer
        # races the scrub and the preview ends up lagging whatever the user
        # just clicked on.
        if self._play_timer.isActive():
            self._play_timer.stop()
            self.player.pause()
            self._pause_all_added_players()
            self.clip_audio_player.pause()
            _swap_btn_icon(self.play_btn, "play")
        c = clip_at_timeline(self._clips, t)
        if c is None:
            # Playhead moved into a gap or past the last clip — hide the
            # video item so the preview goes black instead of freezing on
            # a stale frame.
            self.video_view.set_video_visible(False)
            self.video_view.hide_image()
            if self.player.playbackState() == QMediaPlayer.PlayingState:
                self.player.pause()
            self._sync_added_audio_playback()
            self._sync_clip_audio_playback()
            self._refresh_subtitle_overlay()
            return
        if c.id != self._preview_clip_id:
            self._set_preview_clip(c)
            self.timeline.select_clip(c.id)
        if c.asset.kind == "image":
            # Image preview is already attached in _set_preview_clip; no
            # seek to perform on the media player. Still sync added audio.
            self._sync_added_audio_playback()
            self._refresh_subtitle_overlay()
            return
        self.video_view.set_video_visible(True)
        src_t = c.src_for_timeline(t)
        target_ms = int(src_t * 1000)
        now = time.monotonic()
        # Throttle: if we seeked recently, buffer the target and flush on a
        # short delay so the final position always lands.
        if now - self._last_seek_wall < 0.06:
            self._pending_seek_ms = target_ms
            if not self._seek_throttle_timer.isActive():
                self._seek_throttle_timer.start(80)
        else:
            self.player.setPosition(target_ms)
            self._last_seek_wall = now
            self._pending_seek_ms = None
        self._sync_added_audio_playback()
        self._sync_clip_audio_playback()
        self._refresh_subtitle_overlay()

    def _flush_pending_seek(self) -> None:
        if self._pending_seek_ms is None:
            return
        self.player.setPosition(self._pending_seek_ms)
        self._last_seek_wall = time.monotonic()
        self._pending_seek_ms = None

    def _update_range_label(self) -> None:
        total = sequence_length(self._clips)
        count = len(self._clips)
        noun = "clip" if count == 1 else "clips"
        self.range_label.setText(f"Séquence : {_fmt(total)}  •  {count} {noun}")
        self._update_preview_time_display()

    def _update_timecode_display(self) -> None:
        """Refresh the playhead readouts without replacing text being edited."""
        if not self.timecode_edit.hasFocus():
            text = _format_timecode(self.timeline.playhead())
            if self.timecode_edit.text() != text:
                self.timecode_edit.setText(text)
        self._update_preview_time_display()

    def _on_preview_seek_moved(self, value: int) -> None:
        total = self._total_playback_length()
        if total <= 0:
            return
        self.timeline.set_playhead(total * value / PREVIEW_SEEK_STEPS)

    def _update_preview_time_display(self) -> None:
        """Keep the preview overlay and scrubber synchronized with the timeline."""
        if not hasattr(self, "timeline"):
            return
        total = self._total_playback_length()
        current = max(0.0, self.timeline.playhead())
        if total > 0:
            current = min(current, total)
        text = (
            f"{_format_preview_timecode(current)} / "
            f"{_format_preview_timecode(total)}"
        )
        label = getattr(self, "preview_timecode", None)
        if label is not None and label.text() != text:
            label.setText(text)
            label.adjustSize()
            self._position_preview_timecode()
        slider = getattr(self, "preview_seek_slider", None)
        if slider is not None:
            slider.blockSignals(True)
            slider.setEnabled(total > 0)
            value = int(round(current / total * PREVIEW_SEEK_STEPS)) if total > 0 else 0
            slider.setValue(max(0, min(PREVIEW_SEEK_STEPS, value)))
            slider.blockSignals(False)

    def _on_timecode_edited(self) -> None:
        parsed = _parse_timecode(self.timecode_edit.text())
        if parsed is None:
            # Roll back to the live playhead so the box never shows garbage.
            self.timecode_edit.setText(_format_timecode(self.timeline.playhead()))
            self.status.showMessage(
                "Code temporel non reconnu. Essayez `1:23.456` ou `0:01:23.456`.", 3500,
            )
            return
        self.timeline.set_playhead(parsed)
        # Normalize the display to the canonical format.
        self.timecode_edit.setText(_format_timecode(self.timeline.playhead()))
        self.timecode_edit.clearFocus()

    # --- crop ---------------------------------------------------------

    def _crop_eligible_clip(self) -> Clip | None:
        """The explicitly selected clip that may own a crop, or ``None``.

        Deliberately not falling back to the preview clip: the preview
        follows the playhead, so a fallback would let Confirm write into a
        clip the user never selected.
        """
        c = self._selected_clip()
        if c is None or c.asset.kind not in ("video", "image"):
            return None
        if c.asset.width <= 0 or c.asset.height <= 0:
            return None
        return c

    def _crop_edit_owner(self) -> Clip | None:
        """The live clip object behind the session's owner id, if any."""
        if not self._crop_edit_clip_id:
            return None
        return next(
            (c for c in self._clips if c.id == self._crop_edit_clip_id), None,
        )

    def _on_crop_toggled(self, checked: bool) -> None:
        if checked:
            clip = self._crop_eligible_clip()
            if clip is None:
                self._uncheck_crop_button()
                self.status.showMessage(
                    "Sélectionnez un clip vidéo ou image dans la chronologie "
                    "pour le recadrer.",
                    3500,
                )
                return
            self._begin_crop_edit(clip)
            self._set_crop_editing_visible(True)
            # Return/Enter is scoped to this widget's focus, never global.
            self.crop_overlay.setFocus(Qt.OtherFocusReason)
            return
        # Turning Crop off by hand is a cancel. The one exception is the
        # lifecycle unchecking the button as part of finishing a session,
        # which has already decided what to do with the draft.
        if not self._crop_finalizing:
            self._finish_crop_edit(commit=False)
        self._set_crop_editing_visible(False)

    def _set_crop_editing_visible(self, editing: bool) -> None:
        self.crop_overlay.setVisible(editing)
        if editing:
            self.crop_overlay.raise_()
        self.crop_aspect_combo.setVisible(editing)
        self.crop_fit_btn.setVisible(editing)
        self.crop_reset_btn.setVisible(editing)
        self.crop_confirm_btn.setVisible(editing)
        # Entering an edit retires the confirmed visualization; leaving one
        # brings it back from whatever is committed *now*, so Confirm and
        # Cancel both resync through the same path and neither can leave a
        # stale rectangle behind.
        self._sync_crop_indicator()

    def _uncheck_crop_button(self) -> None:
        """Drop the Crop button without running the user-cancel path."""
        if not self.crop_btn.isChecked():
            return
        self._crop_finalizing = True
        try:
            self.crop_btn.setChecked(False)
        finally:
            self._crop_finalizing = False

    def _begin_crop_edit(self, clip: Clip) -> None:
        """Open a draft session owned by ``clip``, seeded from its commit.

        A committed rect is restored *after* the preset lock, because
        applying a preset re-centres a maximum-area rectangle and would
        otherwise throw away where the user had put the box.
        """
        self._crop_edit_clip_id = clip.id
        self._crop_edit_start_rect = clip.crop_rect
        # ``crop_rect=None`` means no effective crop no matter what preset
        # metadata says, so the session starts Free at full frame.
        self._crop_edit_start_preset = (
            clip.crop_preset if clip.crop_rect is not None else FREE_PRESET
        )
        self.crop_overlay.set_video_aspect(
            clip.asset.width / max(1, clip.asset.height),
        )
        self._load_crop_draft(
            self._crop_edit_start_rect, self._crop_edit_start_preset,
        )

    def _load_crop_draft(
        self,
        rect: tuple[float, float, float, float] | None,
        preset: str,
    ) -> None:
        """Push committed values into the overlay and the preset selector."""
        if preset not in CROP_ASPECT_PRESETS:
            preset = FREE_PRESET
        self.crop_aspect_combo.blockSignals(True)
        self.crop_aspect_combo.setCurrentIndex(
            self.crop_aspect_combo.findData(preset),
        )
        self.crop_aspect_combo.blockSignals(False)
        self.crop_overlay.set_aspect_ratio_preset(
            CROP_ASPECT_PRESETS.get(preset), preset,
        )
        self.crop_overlay.set_normalized_rect(
            QRectF(0.0, 0.0, 1.0, 1.0) if rect is None else QRectF(*rect),
        )

    def _crop_draft_commit_values(
        self,
    ) -> tuple[tuple[float, float, float, float] | None, str]:
        """The draft as committed model values.

        A full-frame draft canonicalizes to ``(None, Free)``: that is what
        "no crop" means in the committed model, and storing ``(0,0,1,1)``
        would make an uncropped clip look cropped to every consumer.
        """
        r = self.crop_overlay.normalized_rect()
        if r == QRectF(0.0, 0.0, 1.0, 1.0):
            return None, FREE_PRESET
        preset = self.crop_overlay.preset_name()
        if preset not in CROP_ASPECT_PRESETS:
            preset = FREE_PRESET
        return (r.x(), r.y(), r.width(), r.height()), preset

    def _finish_crop_edit(self, *, commit: bool) -> None:
        """Close an open crop session, applying or discarding the draft.

        Confirm resolves the *session owner id*, never the current
        selection: the timeline updates its selection before it emits, so
        asking "what is selected now?" here would write one clip's draft
        into another.
        """
        if not self._crop_edit_clip_id:
            return
        owner = self._crop_edit_owner()
        if commit and owner is not None:
            rect, preset = self._crop_draft_commit_values()
            if (owner.crop_rect, owner.crop_preset) != (rect, preset):
                self._snapshot()
                owner.crop_rect = rect
                owner.crop_preset = preset
        else:
            # Cancel wrote nothing, so there is nothing to roll back in the
            # model; only the overlay needs putting back.
            self._load_crop_draft(
                self._crop_edit_start_rect, self._crop_edit_start_preset,
            )
        self._crop_edit_clip_id = ""
        self._crop_edit_start_rect = None
        self._crop_edit_start_preset = FREE_PRESET
        self._uncheck_crop_button()
        self._set_crop_editing_visible(False)
        self._update_crop_button_status()

    def _on_crop_confirm_clicked(self) -> None:
        self._finish_crop_edit(commit=True)

    def _update_crop_button_status(self) -> None:
        """Show the *selected* clip's committed crop on the Crop button.

        Never the last edited clip, the live overlay, or the preview: the
        button answers "does this clip have a crop?" and nothing else.
        """
        c = self._selected_clip()
        if c is None or c.crop_rect is None:
            self.crop_btn.setText("Recadrer")
            return
        self.crop_btn.setText(f"Recadrer ({compact_preset_label(c.crop_preset)})")

    def _sync_crop_indicator(self) -> None:
        """Point the confirmed-crop visualization at the *previewed* clip.

        Not the selected clip: playback walks the preview from one clip to
        the next without changing the selection, and leaving clip A's
        matte over clip B's picture would misrepresent B's framing. An
        open draft hides the indicator outright so the interactive overlay
        is never stacked on top of a second, static crop rectangle.
        """
        clip = None if self._crop_edit_clip_id else self._current_preview_clip()
        if clip is None or clip.crop_rect is None:
            self.video_view.set_crop_indicator(None)
            return
        self.video_view.set_crop_indicator(
            clip.crop_rect, crop_badge_label(clip.crop_preset),
        )

    def _sync_crop_overlay_aspect(self) -> None:
        """Point the overlay at the edited clip's source aspect, if any."""
        c = self._crop_edit_owner() or self._selected_clip()
        if c is not None:
            self.crop_overlay.set_video_aspect(c.asset.width / max(1, c.asset.height))

    def _on_crop_aspect_index_changed(self, index: int) -> None:
        preset_name = self.crop_aspect_combo.itemData(index)
        if isinstance(preset_name, str):
            self._on_crop_aspect_changed(preset_name)

    def _on_crop_aspect_changed(self, preset_name: str) -> None:
        self._sync_crop_overlay_aspect()
        self.crop_overlay.set_aspect_ratio_preset(
            CROP_ASPECT_PRESETS.get(preset_name), preset_name,
        )

    def _on_crop_fit_clicked(self) -> None:
        self._sync_crop_overlay_aspect()
        self.crop_overlay.fit_to_canvas()

    def _on_crop_reset(self) -> None:
        # Mechanically restoring the selector must not re-apply geometry;
        # the overlay reset below is what defines the post-reset state.
        self.crop_aspect_combo.blockSignals(True)
        self.crop_aspect_combo.setCurrentIndex(
            self.crop_aspect_combo.findData(FREE_PRESET),
        )
        self.crop_aspect_combo.blockSignals(False)
        self.crop_overlay.reset()

    # --- preview context menu ----------------------------------------

    def _show_preview_menu(self, global_pos) -> None:  # noqa: ANN001
        menu = QMenu(self)
        extract_act = menu.addAction("Extraire l’image en JPG…")
        has_clip = self._current_preview_clip() is not None
        extract_act.setEnabled(has_clip)
        chosen = menu.exec(global_pos)
        if chosen is extract_act and has_clip:
            self._extract_current_frame()

    def _extract_current_frame(self) -> None:
        c = self._current_preview_clip()
        if c is None:
            return
        src_t = self.player.position() / 1000.0
        # Default filename: <clip>-frame-<hh_mm_ss>.jpg
        stamp = int(round(src_t))
        minutes, seconds = divmod(stamp, 60)
        hours, minutes = divmod(minutes, 60)
        suggested = str(
            c.path.with_name(f"{c.path.stem}-frame-{hours:02d}_{minutes:02d}_{seconds:02d}.jpg")
        )
        out_path, _ = QFileDialog.getSaveFileName(
            self, "Enregistrer l’image sous…", suggested,
            "JPEG (*.jpg *.jpeg);;PNG (*.png);;Tous les fichiers (*)",
        )
        if not out_path:
            return
        try:
            ff.extract_frame_full(c.path, src_t, Path(out_path))
        except Exception as exc:  # noqa: BLE001
            _show_warning(self, "Échec de l’extraction", str(exc))
            return
        self.status.showMessage(f"Image enregistrée → {Path(out_path).name}", 5000)

    def _crop_pixels(self) -> tuple[int, int, int, int] | None:
        c = self._selected_clip()
        if not self.crop_btn.isChecked() or c is None:
            return None
        r = self.crop_overlay.normalized_rect()
        if r == QRectF(0, 0, 1, 1):
            return None
        sw, sh = c.asset.width, c.asset.height
        x = int(round(r.x() * sw)); y = int(round(r.y() * sh))
        w = int(round(r.width() * sw)); h = int(round(r.height() * sh))
        w -= w % 2; h -= h % 2
        x = max(0, min(sw - w, x - x % 2))
        y = max(0, min(sh - h, y - y % 2))
        if w < 2 or h < 2:
            return None
        return (x, y, w, h)

    # --- added audio ---------------------------------------------------

    def _on_added_audio_dropped(
        self, path: str, drop_t: float = -1.0, lane: int = 1,
    ) -> None:
        self._append_added_audio(
            Path(path), initial_offset=float(drop_t), lane=int(lane),
        )

    def _set_added_audio(self, path: Path) -> None:
        """Historical alias kept for callers that treat dropping audio as
        picking a single mix track. Appends to Audio Track 2 by default."""
        self._append_added_audio(path)

    def _on_added_audio_offset_changed(self, audio_id: str, offset: float) -> None:
        audio = next((a for a in self._added_audios if a.id == audio_id), None)
        if audio is None or abs(audio.offset - offset) < 1e-4:
            return
        self._snapshot()
        audio.offset = max(0.0, float(offset))
        self._sync_added_audio_playback()
        self._update_controls_enabled()

    def _on_added_audio_volume_requested(self, audio_id: str) -> None:
        """Edit one added-audio item's own gain. Cancelling, or accepting the
        value it already has, leaves the undo history untouched."""
        audio = next((a for a in self._added_audios if a.id == audio_id), None)
        if audio is None:
            return
        current = int(round(audio.volume * 100))
        dialog = QInputDialog(self)
        dialog.setWindowTitle("Volume audio")
        dialog.setInputMode(QInputDialog.InputMode.IntInput)
        dialog.setLabelText("Volume (%) :")
        dialog.setIntRange(0, 200)
        dialog.setIntStep(5)
        dialog.setIntValue(current)
        # QInputDialog has no setIntSuffix API; the label already identifies
        # this value as a percentage on every supported Qt version.
        dialog.setOkButtonText("Valider")
        dialog.setCancelButtonText("Annuler")
        if dialog.exec() != QDialog.Accepted:
            return
        pct = dialog.intValue()
        if pct == current:
            return
        self._snapshot()
        audio.volume = pct / 100.0
        self._refresh_added_audio_display()
        self._update_audio_volumes()
        self.status.showMessage(f"Volume de l’audio ajouté réglé à {pct} %.", 3000)

    def _on_added_audio_mute_requested(self, audio_id: str) -> None:
        """Toggle one added-audio item's explicit mute. `volume` is left
        exactly as it was, so unmuting returns to the stored gain rather
        than to 100%. One toggle is one undo point."""
        audio = next((a for a in self._added_audios if a.id == audio_id), None)
        if audio is None:
            return
        self._snapshot()
        audio.muted = not audio.muted
        self._refresh_added_audio_display()
        self._update_audio_volumes()
        self.status.showMessage(
            "Audio ajouté mis en sourdine." if audio.muted else "Son de l’audio ajouté rétabli.", 3000,
        )

    def _on_added_audio_range_changed(self, audio_id: str) -> None:
        self._snapshot()
        tl_audio = next(
            (a for a in self.timeline._added_audios if a.id == audio_id), None,
        )
        app_audio = next(
            (a for a in self._added_audios if a.id == audio_id), None,
        )
        if tl_audio is not None and app_audio is not None:
            app_audio.src_start = tl_audio.src_start
            app_audio.src_end = tl_audio.src_end
            app_audio.offset = tl_audio.offset
        self._refresh_added_audio_display()
        self._sync_added_audio_playback()
        self._update_controls_enabled()

    def _on_added_audio_delete_requested(self, audio_id: str) -> None:
        if audio_id:
            self._remove_added_audio(audio_id)
        else:
            self._clear_all_added_audio()

    def _append_added_audio(
        self, path: Path, initial_offset: float = -1.0, lane: int = 1,
    ) -> None:
        if not path.exists():
            return
        try:
            dur = ff.probe_audio_duration(path)
        except Exception:  # noqa: BLE001
            dur = 0.0
        self._snapshot()
        # Drop-at-cursor when an offset is passed; otherwise append after the
        # last entry on the same lane for a natural back-to-back layout.
        if initial_offset >= 0.0:
            offset = initial_offset
        else:
            offset = max(
                (a.timeline_end for a in self._added_audios if a.lane == lane),
                default=0.0,
            )
        audio = AddedAudio(path=path, duration=dur, offset=offset, lane=int(lane))
        self._added_audios.append(audio)
        self._create_added_player(audio)
        self._kick_off_added_waveform(audio.id, path)
        self._refresh_added_audio_display()
        self._update_audio_volumes()
        self._update_controls_enabled()
        if self._play_timer.isActive():
            self._sync_added_audio_playback()
        self.status.showMessage(f"Audio ajouté : {path.name}", 5000)

    def _remove_added_audio(self, audio_id: str) -> None:
        if not any(a.id == audio_id for a in self._added_audios):
            return
        self._snapshot()
        self._destroy_added_player(audio_id)
        self._added_audios = [a for a in self._added_audios if a.id != audio_id]
        self._refresh_added_audio_display()
        self._update_audio_volumes()
        self._update_controls_enabled()
        if not self._clips and not self._added_audios and self._play_timer.isActive():
            self._toggle_play()
        self.status.showMessage("Clip audio supprimé.", 2500)

    def _clear_all_added_audio(self) -> None:
        if not self._added_audios:
            return
        self._snapshot()
        for aid in list(self._added_players.keys()):
            self._destroy_added_player(aid)
        self._added_audios = []
        self._refresh_added_audio_display()
        self._update_audio_volumes()
        self._update_controls_enabled()
        if not self._clips and self._play_timer.isActive():
            self._toggle_play()
        self.status.showMessage("Tout l’audio ajouté a été supprimé.", 3000)

    def _create_added_player(self, audio: AddedAudio) -> None:
        player = QMediaPlayer(self)
        output = QAudioOutput(self)
        output.setVolume(0.0)
        output.setMuted(self._preview_muted)
        player.setAudioOutput(output)
        player.setSource(QUrl.fromLocalFile(str(audio.path)))
        self._added_players[audio.id] = player
        self._added_outputs[audio.id] = output

    def _destroy_added_player(self, audio_id: str) -> None:
        player = self._added_players.pop(audio_id, None)
        output = self._added_outputs.pop(audio_id, None)
        if player is not None:
            player.stop()
            player.setSource(QUrl())
            player.deleteLater()
        if output is not None:
            output.deleteLater()
        worker = self._added_wave_workers.pop(audio_id, None)
        if worker is not None:
            try:
                worker.cancel()
            except Exception:  # noqa: BLE001
                pass
        thread = self._added_wave_threads.pop(audio_id, None)
        if thread is not None and thread.isRunning():
            thread.quit()
            thread.wait(500)

    def _restore_added_audios(self, audios: list) -> None:
        """Rebuild the added-audio state from an undo snapshot. Tears down
        players for entries no longer present and creates players for new
        ones. Existing entries have their offsets/metadata refreshed in
        place."""
        new_ids = {a.id for a in audios}
        for aid in list(self._added_players.keys()):
            if aid not in new_ids:
                self._destroy_added_player(aid)
        cloned = [a.clone() for a in audios]
        existing_ids = set(self._added_players.keys())
        self._added_audios = cloned
        for a in cloned:
            if a.id not in existing_ids:
                self._create_added_player(a)

    def _on_audio_link_toggled(self, clip_id: str) -> None:
        c = next((cc for cc in self._clips if cc.id == clip_id), None)
        if c is None:
            return
        self._snapshot()
        if c.audio_removed:
            # Clicking the chip on a removed-audio clip restores it.
            c.audio_removed = False
            c.linked_audio = True
            c.audio_offset = 0.0
            self._hard_reset_clip_audio_player()
            self.timeline.set_clips(self._clips)
            self._update_audio_volumes()
            self._sync_clip_audio_playback()
            self.status.showMessage("Audio rétabli.", 3000)
            return
        c.linked_audio = not c.linked_audio
        if c.linked_audio:
            # Relinking: drop the separate audio player cold so it doesn't
            # keep pumping at the previous offset while the main player also
            # plays the embedded track (the "faulty restore" doubling bug).
            c.audio_offset = 0.0
            self._hard_reset_clip_audio_player()
        self.timeline.set_clips(self._clips)
        self._update_audio_volumes()
        self._sync_clip_audio_playback()
        if c.linked_audio:
            self.status.showMessage("Audio relié de nouveau au clip.", 3500)
        else:
            self.status.showMessage(
                "Audio dissocié — faites-le glisser sur la piste audio ou appuyez sur Suppr pour le retirer.",
                5000,
            )

    def _hard_reset_clip_audio_player(self) -> None:
        """Fully stop the unlinked-clip audio player so a following relink
        doesn't leave its old playback state warm."""
        self.clip_audio_player.stop()
        self.clip_audio_player.setPosition(0)
        self.clip_audio_output.setVolume(0.0)

    def _on_added_audio_replace_toggled(self, replace: bool) -> None:
        if self.audio_replace_cb.isChecked() != replace:
            self._snapshot()
            self.audio_replace_cb.setChecked(replace)
            self._update_audio_volumes()
            self.status.showMessage(
                "L’audio ajouté remplacera celui du clip." if replace
                else "L’audio ajouté sera mixé avec celui du clip.",
                3500,
            )

    def _refresh_added_audio_display(self) -> None:
        self.timeline.set_added_audios(self._added_audios)
        self._update_preview_time_display()

    def _kick_off_added_waveform(self, audio_id: str, path: Path) -> None:
        # Cancel any stale worker for this id first (shouldn't usually exist).
        prev = self._added_wave_workers.pop(audio_id, None)
        if prev is not None:
            try:
                prev.cancel()
            except Exception:  # noqa: BLE001
                pass
        thread, worker = start_waveform(audio_id, path)
        worker.finished.connect(
            self._on_added_waveform_ready, Qt.QueuedConnection)
        worker.failed.connect(self._on_added_waveform_error, Qt.QueuedConnection)
        thread.finished.connect(
            lambda aid=audio_id, t=thread: self._added_wave_done(aid, t),
            Qt.QueuedConnection,
        )
        self._added_wave_threads[audio_id] = thread
        self._added_wave_workers[audio_id] = worker
        thread.start()

    def _on_added_waveform_ready(self, audio_id: str, peaks: list,
                                 rate: int) -> None:
        if self._added_wave_workers.get(audio_id) is not self.sender():
            return
        audio = next((a for a in self._added_audios if a.id == audio_id), None)
        if audio is None or not peaks:
            return
        audio.peaks = list(peaks)
        audio.rate = int(rate)
        self._refresh_added_audio_display()

    def _on_added_waveform_error(self, _audio_id: str, _msg: str) -> None:
        pass

    def _added_wave_done(self, audio_id: str, thread: QThread) -> None:
        _forget_worker(self._added_wave_threads, self._added_wave_workers,
                       audio_id, thread)

    # --- export -------------------------------------------------------

    _AUDIO_FORMAT_ORDER = [
        "WAV (audio only)",
        "MP3 (audio only)",
        "Opus (audio only)",
        "FLAC (audio only)",
        "OGG (audio only)",
        "AAC (audio only)",
    ]

    def _populate_format_combo(self, audio_only: bool) -> None:
        previous_signal_state = self.format_combo.blockSignals(True)
        try:
            self.format_combo.clear()

            if audio_only:
                for key in self._AUDIO_FORMAT_ORDER:
                    if key in ff.EXPORT_FORMATS:
                        self.format_combo.addItem(_format_display_label(key), key)
                self.format_combo.setCurrentIndex(
                    self.format_combo.findData("WAV (audio only)"),
                )
            else:
                for key, spec in ff.EXPORT_FORMATS.items():
                    if spec["vcodec"] is not None:
                        self.format_combo.addItem(_format_display_label(key), key)
                self.format_combo.setCurrentIndex(
                    self.format_combo.findData("MP4 (H.264 + AAC)"),
                )
        finally:
            self.format_combo.blockSignals(previous_signal_state)
        self.format_combo.setToolTip(self.format_combo.currentText())

    def _on_export_type_changed(self, _text: str = "") -> None:
        self._populate_format_combo(self._is_audio_only_export())
        # `_populate_format_combo` repopulates with signals blocked, so the
        # format-driven refresh has to be re-run here.
        self._refresh_encoder_availability()
        self._update_controls_enabled()

    def _is_audio_only_export(self) -> bool:
        export_mode = self.export_type_combo.currentData()
        if export_mode is not None:
            return export_mode == "audio_only"
        return self.export_type_combo.currentText() in {"Audio Only", "Audio uniquement"}

    def _selected_format_key(self) -> str:
        key = self.format_combo.currentData()
        return str(key if key is not None else self.format_combo.currentText())

    def _on_format_changed(self, _text: str) -> None:
        self._refresh_encoder_availability()

    # --- video encoder selection ----------------------------------------

    def _build_encoder_combo(self) -> QComboBox:
        """Encoder preference combo. The internal key lives in the item
        data so the visible label can be annotated later without breaking
        lookup or the persisted value."""
        combo = QComboBox()
        combo.setMinimumWidth(260)
        for label, key in zip(ff.ENCODER_OPTIONS, ff.ENCODER_PREFS):
            combo.addItem(label, key)
        idx = combo.findData(load_encoder_pref())
        combo.setCurrentIndex(idx if idx >= 0 else 0)
        combo.setToolTip(
            "Le mode automatique utilise un GPU NVIDIA (NVENC) ou AMD (AMF) "
            "compatible si disponible, sinon le processeur.\n"
            "Vérification de la compatibilité GPU…"
        )
        combo.currentIndexChanged.connect(self._on_encoder_changed)
        return combo

    def _selected_encoder_pref(self) -> str:
        return ff.normalize_encoder_pref(self.encoder_combo.currentData())

    def _on_encoder_changed(self, index: int) -> None:  # noqa: ARG002
        save_encoder_pref(self._selected_encoder_pref())

    def _apply_encoder_caps(self, caps: dict) -> None:
        """Store per-encoder probe results, then refresh the combo.

        Results are kept per encoder (not per vendor) because whether
        hardware is usable depends on the selected format: a build with
        working `h264_nvenc` but no `hevc_nvenc` can accelerate an H.264
        export and not an H.265 one.
        """
        self._encoder_caps = {str(k): bool(v) for k, v in dict(caps).items()}
        self._refresh_encoder_availability()

    def _hardware_capability_for_current_format(self, key: str) -> bool | None:
        """Can `key` ("nvenc"/"amf") encode the selected format?

        Three answers, not two. `None` means *not probed yet*: the encoder
        this format needs has no result in `_encoder_caps` because the
        background probe has not reported it. That is not the same as a
        probe that ran and said no, and treating it as one silently
        rewrites a persisted hardware preference during a slow startup.

        A format with no video stream or no hardware equivalent is a
        settled `False` - there is nothing left to learn about it.
        """
        spec = ff.EXPORT_FORMATS.get(self._selected_format_key())
        if spec is None or spec.get("vcodec") is None:
            return False
        codec = spec.get(f"{key}_codec")
        if not codec:
            return False
        cap = getattr(self, "_encoder_caps", {}).get(codec)
        return None if cap is None else bool(cap)

    def _hardware_available_for_current_format(self, key: str) -> bool:
        """Is `key` *confirmed* usable for the selected format?

        Pending counts as not-yet-confirmed, so this stays the right
        question for "may we claim this hardware is detected?".
        """
        return self._hardware_capability_for_current_format(key) is True

    def _refresh_encoder_availability(self) -> None:
        """Reflect capability + selected format in the combo, GUI thread only.

        Hardware that cannot serve the selected format is disabled and
        labelled, so it can never be picked into a mysterious export
        failure or a silent CPU fallback. If it was the current selection
        (for example a preference carried over from another machine) the
        UI falls back to Automatic without overwriting the stored
        preference, so the choice comes back where it can be honoured.

        Only a *probed* negative does any of that. While an encoder's
        result is still outstanding it is left enabled, unlabelled and
        selected: a format change during startup probing must not decide
        the user's preference is unusable before anything has tested it.
        """
        combo = getattr(self, "encoder_combo", None)
        if combo is None:
            return
        model = combo.model()
        reverted = False
        capability: dict[str, bool | None] = {}
        for key in ("nvenc", "amf"):
            cap = self._hardware_capability_for_current_format(key)
            capability[key] = cap
            # Pending is treated as usable-for-now: it is not yet a reason
            # to take anything away from the user.
            settled_negative = cap is False
            idx = combo.findData(key)
            if idx < 0:
                continue
            label = ff.ENCODER_OPTIONS[ff.ENCODER_PREFS.index(key)]
            combo.setItemText(
                idx, f"{label} — indisponible" if settled_negative else label)
            item = model.item(idx) if hasattr(model, "item") else None
            if item is not None:
                item.setEnabled(not settled_negative)
            if settled_negative and combo.currentIndex() == idx:
                reverted = True
        # These stay strictly "confirmed available" - a pending encoder is
        # never advertised as detected hardware.
        self._nvenc_available = capability["nvenc"] is True
        self._amf_available = capability["amf"] is True
        self._encoder_probe_pending = any(
            cap is None for cap in capability.values())
        if reverted:
            blocked = combo.blockSignals(True)
            try:
                combo.setCurrentIndex(max(0, combo.findData("auto")))
            finally:
                combo.blockSignals(blocked)
        self._refresh_encoder_tooltip()

    _CHECKING_LINE = "Vérification de la compatibilité GPU…"

    def _refresh_encoder_tooltip(self) -> None:
        detected = []
        if getattr(self, "_nvenc_available", False):
            detected.append("NVIDIA (NVENC)")
        if getattr(self, "_amf_available", False):
            detected.append("AMD (AMF)")
        # "Something was found" and "everything has been tested" are
        # independent: one backend can answer while the other is still
        # outstanding. A detected result must not present that partial
        # probe as a finished one, so the checking line survives alongside
        # it until nothing is left pending.
        pending = getattr(self, "_encoder_probe_pending", True)
        if detected:
            still_checking = f"\n{self._CHECKING_LINE}" if pending else ""
            self.encoder_combo.setToolTip(
                "Encodage matériel disponible pour ce format : "
                + " et ".join(detected) + "." + still_checking
                + "\nLe mode automatique privilégie NVENC, puis AMF, puis le processeur."
            )
        elif pending:
            # Nothing detected *yet* is not the same as nothing to detect.
            self.encoder_combo.setToolTip(
                "Le mode automatique utilise un GPU NVIDIA (NVENC) ou AMD (AMF) "
                "compatible si disponible, sinon le processeur.\n"
                + self._CHECKING_LINE
            )
        else:
            self.encoder_combo.setToolTip(
                "Aucun encodeur NVIDIA NVENC ou AMD AMF compatible avec ce "
                "format sur cet ordinateur.\n"
                "Les modes Automatique et Processeur utilisent tous deux le processeur."
            )

    def _build_added_audio_tracks(self) -> list[AudioTrack]:
        """One export track per added-audio item, at its effective gain."""
        return added_audio_tracks(
            self._added_audios,
            replace=self.audio_replace_cb.isChecked(),
            added_gain=self.audio_gain.value(),
            original_gain=self.orig_gain.value(),
        )

    def _on_export_clicked(self) -> None:
        # Export what the user can see. An open crop draft is committed
        # before anything else so the job is built from `Clip.crop_rect`;
        # closing crop mode here also stops `_crop_pixels()` handing the
        # exporter a stale selection-scoped global crop.
        self._finish_crop_edit(commit=True)
        fmt_key = self._selected_format_key()
        spec = ff.EXPORT_FORMATS[fmt_key]
        is_audio_only = spec["vcodec"] is None
        if not self._clips and not (is_audio_only and self._added_audios):
            return
        ext = spec["ext"]
        if self._clips:
            suggested = str(self._clips[0].path.with_suffix(f".edited.{ext}"))
        else:
            suggested = str(self._added_audios[0].path.with_suffix(f".edited.{ext}"))
        out_path, _ = QFileDialog.getSaveFileName(
            self, "Exporter vers…", suggested,
            f"{ext.upper()} (*.{ext});;Tous les fichiers (*)",
        )
        if not out_path:
            return

        job = build_export_job(
            self._project_state(),
            output=out_path,
            fmt_key=fmt_key,
            size=self.resolution_combo.currentData(),
            crop=self._crop_pixels(),
            region=self._region_export_range,
            encoder_pref=self._selected_encoder_pref(),
        )

        # A new attempt invalidates the previous one's reveal target, even
        # if this attempt goes on to fail or be cancelled.
        self._set_last_export_output(None)

        self._last_progress = 0
        self._last_eta = None
        self.progress.setValue(0)
        self._update_export_progress_contrast(0)
        self.progress.setFormat("%p%")
        self.export_eta.setText("Calcul du temps restant…")
        self.export_progress_row.show()
        self.export_btn.setEnabled(False)
        self.cancel_btn.setEnabled(True)
        self.export_log.clear()
        self.status.showMessage("Exportation en cours…")

        thread, worker = start_export(job)
        worker.progress.connect(self._on_progress, Qt.QueuedConnection)
        worker.eta.connect(self._on_eta, Qt.QueuedConnection)
        worker.log.connect(self._on_worker_log, Qt.QueuedConnection)
        worker.finished.connect(self._on_export_done, Qt.QueuedConnection)
        worker.failed.connect(self._on_export_failed, Qt.QueuedConnection)
        worker.cancelled.connect(self._on_export_cancelled, Qt.QueuedConnection)
        thread.finished.connect(self._reset_after_export)
        self._export_thread = thread
        self._export_worker = worker
        self._update_controls_enabled()
        thread.start()

    def _on_cancel_clicked(self) -> None:
        if self._export_worker:
            self._export_worker.cancel()
            self.status.showMessage("Annulation en cours…")

    def _on_details_toggled(self, checked: bool) -> None:
        self._log_panel.setVisible(checked)
        self.details_btn.setText("Détails ▾" if checked else "Détails ▸")

    def _on_copy_log(self) -> None:
        QApplication.clipboard().setText(self.export_log.toPlainText())

    def _stale_export_callback(self) -> bool:
        """True when the signal being handled belongs to a disowned run.

        Deliberately narrow: a callback is stale only when its sender is
        the exact run this window gave up at a project-open commit.
        Anything else is current by definition - including a direct call,
        where `sender()` is None, and a worker driven by something other
        than `_on_export_clicked`. Widening this to "anything that is not
        the current worker" would be the blanket ignore that makes a live
        export stop reporting.
        """
        return self.sender() is not None and \
            self.sender() is self._disowned_export

    def _on_worker_log(self, msg: str) -> None:
        if self._stale_export_callback():
            return
        self.export_log.append(msg)
        # Show the first command line in status bar; suppress noisy stderr lines.
        if msg.startswith("$ "):
            self.status.showMessage(msg, 4000)

    def _on_progress(self, pct: int) -> None:
        if self._stale_export_callback():
            return
        self._last_progress = max(self._last_progress, pct)
        self.progress.setValue(self._last_progress)
        self._update_export_progress_contrast(self._last_progress)
        self._refresh_progress_text()

    def _on_eta(self, seconds: float) -> None:
        if self._stale_export_callback():
            return
        self._last_eta = seconds
        self._refresh_progress_text()

    def _update_export_progress_contrast(self, value: int) -> None:
        """Keep the percentage readable over both the track and blue fill."""
        maximum = self.progress.maximum()
        on_filled_chunk = maximum > 0 and value * 100 >= maximum * 65
        if self.progress.property("progressLabelOnChunk") == on_filled_chunk:
            return
        self.progress.setProperty("progressLabelOnChunk", on_filled_chunk)
        style = self.progress.style()
        style.unpolish(self.progress)
        style.polish(self.progress)
        self.progress.update()

    def _refresh_progress_text(self) -> None:
        # The bar stays intentionally short and predictable; ETA lives beside
        # it in a dedicated label so it can never be hidden by the percentage.
        self.progress.setFormat("%p%")
        if self._last_progress >= 99:
            self.export_eta.setText("Finalisation…")
        elif self._last_eta is None:
            self.export_eta.setText("Calcul du temps restant…")
        else:
            secs = max(0, int(round(self._last_eta)))
            m, s = divmod(secs, 60)
            self.export_eta.setText(f"Temps restant {m}:{s:02d}")

    def _on_export_done(self, out: Path) -> None:
        if self._stale_export_callback():
            # The export really did succeed, but for a session this window
            # no longer holds. Reporting it here would credit the incoming
            # project with a file it never produced, and arm "Show in
            # folder" on it.
            return
        # The encode succeeded, so the export is done either way; only the
        # size is in doubt if the file vanished between ffmpeg finishing
        # and this slot running. Never invent a size, never crash the slot.
        try:
            size_b = out.stat().st_size
        except OSError:
            summary = f"Enregistré : {out.name} (taille indisponible)"
        else:
            size, unit = (size_b / 1024, "Ko")
            if size >= 1024:
                size, unit = (size / 1024, "Mo")
            summary = f"Enregistré : {out.name} ({size:.1f} {unit})"
        self.status.showMessage(summary, 8000)
        self.export_log.append(f"✓ {summary}")
        self._last_progress = 100
        self._last_eta = None
        self.progress.setValue(100)
        self._update_export_progress_contrast(100)
        self.progress.setFormat("%p%")
        self.export_eta.setText("Terminé")
        # Only now, with the export accepted as successful, does the output
        # become a legitimate reveal target.
        self._set_last_export_output(out)

    def _set_last_export_output(self, out: Path | None) -> None:
        self._last_export_output = out
        self.show_folder_btn.setVisible(out is not None)

    def _on_show_in_folder(self) -> None:
        """Open the directory that received the last successful export.

        The file itself may have been moved or deleted since - the folder
        is still the useful destination, so its existence is never
        required. Neither failure below is an *export* problem, so both
        stay in the status bar and the log: no modal, and the action stays
        armed so the user can simply try again.
        """
        out = self._last_export_output
        if out is None:
            return
        folder = out.parent
        if not folder.is_dir():
            self._report_reveal_problem("Le dossier d’exportation n’est plus disponible")
            return
        try:
            _open_local(str(folder))
        except OSError as exc:
            self._report_reveal_problem(
                f"Impossible d’ouvrir le dossier d’exportation : {exc}",
                status="Impossible d’ouvrir le dossier d’exportation",
            )

    def _report_reveal_problem(self, detail: str, status: str = "") -> None:
        self.status.showMessage(status or detail, 8000)
        self.export_log.append(detail)

    def _on_export_failed(self, msg: str) -> None:
        if self._stale_export_callback():
            # A modal about the previous project's export, over the
            # project the user just opened, is the loudest form of this.
            return
        # First line as short status; full detail goes to the log panel.
        short = msg.splitlines()[0][:120] if msg else "Erreur inconnue"
        self.status.showMessage(f"Échec : {short}", 8000)
        self.export_log.append(f"✗ {msg}")
        self.export_eta.setText("Échec")
        # Auto-expand Details so the user can see what went wrong.
        if not self.details_btn.isChecked():
            self.details_btn.setChecked(True)
            self._on_details_toggled(True)
        _show_warning(
            self, "Échec de l’exportation",
            f"{short}\n\nConsultez les détails pour afficher le journal ffmpeg complet.",
        )

    def _on_export_cancelled(self) -> None:
        """The user stopped the export. Routine, so say so quietly.

        No red marker, no modal, and Details is left exactly as the user
        set it - there is nothing to go and read. The control reset is the
        shared `thread.finished -> _reset_after_export` path, same as a
        completed or failed export.
        """
        if self._stale_export_callback():
            return
        self.status.showMessage("Exportation annulée", 8000)
        self.export_log.append("Exportation annulée")
        self._last_eta = None
        self.export_eta.setText("Annulé")

    def _reset_after_export(self) -> None:
        # Deliberately not guarded: this is the outgoing thread releasing
        # the export controls, which a swapped-in project needs to happen
        # whether or not the run still owns the UI. It also runs after the
        # run's last worker signal - `thread.finished` cannot precede
        # them - so dropping the disowned reference here strands nothing.
        self._export_thread = None
        self._export_worker = None
        self._disowned_export = None
        self.cancel_btn.setEnabled(False)
        self._update_controls_enabled()

    # --- misc ---------------------------------------------------------

    def _update_controls_enabled(self) -> None:
        loaded = bool(self._clips)
        has_any = loaded or bool(self._added_audios)
        self.play_btn.setEnabled(has_any)
        audio_only = self._is_audio_only_export()
        exporting = self._export_thread is not None
        can_export = export_controls_enabled(
            has_clips=loaded,
            has_added_audio=bool(self._added_audios),
            audio_only=audio_only,
            exporting=exporting,
        )
        # Resolution and Encoder only apply to visual output: they need
        # visual timeline content, a Project export, and no export in flight.
        visual_enabled = visual_export_controls_enabled(
            has_clips=loaded,
            has_added_audio=bool(self._added_audios),
            audio_only=audio_only,
            exporting=exporting,
        )
        self.resolution_combo.setEnabled(visual_enabled)
        self.encoder_combo.setEnabled(visual_enabled)
        self.encoder_lbl.setEnabled(visual_enabled)
        self.crop_btn.setEnabled(loaded)
        self._update_crop_button_status()
        self.format_combo.setEnabled(can_export)
        self.export_btn.setEnabled(can_export)
        for w in (self.split_btn, self.delete_clip_btn):
            w.setEnabled(has_any)
        self.merge_btn.setEnabled(self._can_merge())
        for w in (self.zoom_slider, self.zoom_out_btn, self.zoom_in_btn):
            w.setEnabled(has_any)

    def _can_merge(self) -> bool:
        sel_audio_id = self.timeline._added_audio_selected_id
        if sel_audio_id:
            audio = next((a for a in self._added_audios if a.id == sel_audio_id), None)
            if audio is not None:
                return self._has_mergeable_audio_neighbour(audio)
        c = self._selected_clip() or (
            clip_at_timeline(self._clips, self.timeline.playhead())
            if self._clips else None
        )
        if c is not None:
            return bool(self._available_merge_directions(c))
        return False

    def _has_mergeable_audio_neighbour(self, audio: AddedAudio) -> bool:
        for a in self._added_audios:
            if a.id == audio.id or a.path != audio.path or a.lane != audio.lane:
                continue
            if (abs(audio.src_end - a.src_start) < 0.05
                    and abs(audio.timeline_end - a.offset) < 0.05):
                return True
            if (abs(a.src_end - audio.src_start) < 0.05
                    and abs(a.timeline_end - audio.offset) < 0.05):
                return True
        return False

    def closeEvent(self, event) -> None:  # noqa: ANN001
        for d in (self._thumb_workers, self._wave_workers, self._added_wave_workers):
            for worker in list(d.values()):
                try:
                    worker.cancel()
                except Exception:  # noqa: BLE001
                    pass
        if self._export_worker is not None:
            try:
                self._export_worker.cancel()
            except Exception:  # noqa: BLE001
                pass
        if self._download_dialog is not None:
            self._download_dialog.cancel_and_wait()
            self._download_dialog.close()
        if self._update_timer is not None:
            self._update_timer.stop()
        self._close_update_progress_dialog()
        for thread, worker in (
            (self._update_check_thread, self._update_check_worker),
            (self._update_download_thread, self._update_download_worker),
        ):
            if worker is not None:
                try:
                    worker.cancel()
                except Exception:  # noqa: BLE001
                    pass
            if thread is not None and thread.isRunning():
                thread.quit()
                if not thread.wait(_CLOSE_JOIN_MS):
                    _survive_media_thread(thread, worker)
        # Every media thread goes through the same rule: joined if it will
        # join, still owned if it will not. Dropping one that is still
        # running - which is what ignoring `wait()`'s result did - lets Qt
        # destroy a live QThread and abort the process.
        for threads, workers in (
            (self._thumb_threads, self._thumb_workers),
            (self._wave_threads, self._wave_workers),
            (self._added_wave_threads, self._added_wave_workers),
        ):
            for key, thread in list(threads.items()):
                _join_or_survive(thread, workers.get(key))
        # Threads a project swap already could not join. Their workers
        # were cancelled when they were retired, but cancel again: a
        # worker that has since re-entered ffmpeg still needs telling.
        for thread, worker in list(self._retired_media):
            try:
                worker.cancel()
            except Exception:  # noqa: BLE001
                pass
            _join_or_survive(thread, worker)
        self._retired_media = []
        if self._export_thread and self._export_thread.isRunning():
            self._export_thread.quit(); self._export_thread.wait(2000)
        self._stop_encoder_probe()
        super().closeEvent(event)

    # --- background hardware encoder probe -------------------------------

    def _start_encoder_probe(self) -> None:
        """Kick off the real NVENC/AMF initialization probes off-thread.

        Starting the thread is cheap, so the UI is interactive immediately;
        the combo just shows every option until the results arrive.
        """
        if self._encoder_probe_thread is not None:
            return
        # A previous window may have aborted probing on its way out; this
        # is a new session, so re-arm before asking anything.
        ff.clear_hardware_probe_abort()
        thread = QThread()
        worker = HardwareProbeWorker()
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.probed.connect(self._apply_encoder_caps, Qt.QueuedConnection)
        worker.finished.connect(thread.quit, Qt.QueuedConnection)
        thread.finished.connect(self._on_encoder_probe_done, Qt.QueuedConnection)
        self._encoder_probe_thread = thread
        self._encoder_probe_worker = worker
        thread.start()

    def _on_encoder_probe_done(self) -> None:
        self._encoder_probe_thread = None
        self._encoder_probe_worker = None

    def _stop_encoder_probe(self) -> None:
        """Shut a still-running probe down before the window goes away.

        `worker.cancel()` kills the probe child, so the worker returns
        almost immediately and the thread joins inside the grace period.
        The parking list is only a last-resort safety net for the case
        where it somehow does not: destroying a running QThread aborts the
        process, so holding the reference is strictly the safer outcome.
        """
        thread = getattr(self, "_encoder_probe_thread", None)
        worker = getattr(self, "_encoder_probe_worker", None)
        if thread is None or not thread.isRunning():
            return
        if worker is not None:
            worker.cancel()
        thread.quit()
        if not thread.wait(ENCODER_PROBE_SHUTDOWN_GRACE_MS):
            _ORPHANED_PROBE_THREADS.append((thread, worker))
        self._encoder_probe_thread = None
        self._encoder_probe_worker = None

    def _check_ffmpeg(self) -> None:
        try:
            ff.require_ffmpeg()
            ff.require_ffprobe()
        except ff.FFmpegMissingError as exc:
            _show_critical(
                self, "Dépendance manquante",
                f"{exc}\n\nffmpeg et ffprobe devraient être fournis avec cette application. "
                "Si vous l’exécutez depuis les sources, installez ffmpeg avec le "
                "gestionnaire de paquets de votre système ou placez les exécutables "
                "à côté de l’application.",
            )

def _fmt(seconds: float) -> str:
    seconds = max(0.0, seconds)
    m = int(seconds // 60)
    s = seconds - m * 60
    return f"{m:02d}:{s:05.2f}"


def _format_preview_timecode(seconds: float) -> str:
    """Compact ``MM:SS.mmm`` readout used on top of the preview image."""
    milliseconds = max(0, int(round(seconds * 1000)))
    minutes, remainder = divmod(milliseconds, 60_000)
    whole_seconds, millis = divmod(remainder, 1000)
    return f"{minutes:02d}:{whole_seconds:02d}.{millis:03d}"


def _format_timecode(seconds: float) -> str:
    """Render a playhead time as ``H:MM:SS.mmm`` — VideoPad's readout format."""
    seconds = max(0.0, seconds)
    h = int(seconds // 3600)
    m = int((seconds % 3600) // 60)
    s = seconds % 60
    return f"{h}:{m:02d}:{s:06.3f}"


def _parse_timecode(raw: str) -> float | None:
    """Parse a user-typed timecode. Accepts any of:

    * ``12.345`` — raw seconds
    * ``MM:SS.mmm`` — minutes + seconds (e.g. ``1:23.456``)
    * ``H:MM:SS.mmm`` — hours + minutes + seconds (e.g. ``0:01:23.456``)

    Returns ``None`` when the input can't be parsed so the caller can
    leave the playhead alone and restore the display."""
    raw = raw.strip()
    if not raw:
        return None
    parts = raw.split(":")
    try:
        if len(parts) == 1:
            return max(0.0, float(parts[0]))
        if len(parts) == 2:
            return max(0.0, int(parts[0]) * 60 + float(parts[1]))
        if len(parts) == 3:
            return max(
                0.0,
                int(parts[0]) * 3600 + int(parts[1]) * 60 + float(parts[2]),
            )
    except ValueError:
        return None
    return None


class ClipPropertiesDialog(QDialog):
    """Small modal shown on double-click / right-click → Properties.

    Edits speed, source trim bounds, and per-clip mute. Values are applied to
    the live Clip object only after the user accepts; cancel discards.
    """

    def __init__(self, clip: Clip, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Propriétés du clip")
        self._clip = clip
        self._accepted = False
        self._result: dict | None = None

        lay = QVBoxLayout(self)
        header = QLabel(
            f"<b>{clip.path.name}</b><br>"
            f"<span style='color:{theme.TEXT_2}'>{clip.asset.width}×{clip.asset.height}"
            f"  •  source {_fmt(clip.asset.duration)}</span>"
        )
        header.setTextFormat(Qt.RichText)
        lay.addWidget(header)

        form = QFormLayout()
        self.speed = QDoubleSpinBox()
        self.speed.setRange(0.25, 4.0); self.speed.setSingleStep(0.25)
        self.speed.setDecimals(2); self.speed.setSuffix("x")
        self.speed.setValue(clip.speed)
        form.addRow("Vitesse", self.speed)

        self.trim_start = QDoubleSpinBox()
        self.trim_start.setRange(0.0, clip.asset.duration)
        self.trim_start.setDecimals(3); self.trim_start.setSuffix(" s")
        self.trim_start.setValue(clip.src_start)
        form.addRow("Début du rognage", self.trim_start)

        self.trim_end = QDoubleSpinBox()
        self.trim_end.setRange(0.0, clip.asset.duration)
        self.trim_end.setDecimals(3); self.trim_end.setSuffix(" s")
        self.trim_end.setValue(clip.src_end)
        form.addRow("Fin du rognage", self.trim_end)

        self.muted = QCheckBox("Couper le son de ce clip")
        self.muted.setChecked(clip.muted)
        form.addRow("", self.muted)

        self.audio_volume = QSpinBox()
        self.audio_volume.setRange(0, 200)
        self.audio_volume.setSingleStep(5)
        self.audio_volume.setSuffix("%")
        self.audio_volume.setValue(int(round(clip.audio_volume * 100)))
        self.audio_volume.setEnabled(clip.asset.has_audio)
        form.addRow("Volume", self.audio_volume)

        lay.addLayout(form)

        row = QHBoxLayout()
        self.reset_btn = QPushButton("Réinitialiser le rognage")
        self.reset_btn.clicked.connect(self._reset_trim)
        row.addWidget(self.reset_btn)
        row.addStretch(1)
        lay.addLayout(row)

        btns = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        _localize_dialog_buttons(btns)
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        lay.addWidget(btns)

    def _reset_trim(self) -> None:
        self.trim_start.setValue(0.0)
        self.trim_end.setValue(self._clip.asset.duration)

    def accept(self) -> None:
        s, e = self.trim_start.value(), self.trim_end.value()
        if e <= s + 0.01:
            _show_information(self, "Rognage invalide", "La fin doit se situer après le début.")
            return
        self._result = {
            "speed": self.speed.value(),
            "src_start": s,
            "src_end": e,
            "muted": self.muted.isChecked(),
            "audio_volume": self.audio_volume.value() / 100.0,
        }
        super().accept()

    def result_values(self) -> dict | None:
        return self._result


class SubtitleStyleDialog(QDialog):
    """Edit font size, colors, outline and position for the active subtitle
    track. Every widget change emits ``stylePreview`` so the caller can
    update the live overlay in real time — the user sees their edits
    before committing. Accepting returns the final dict; cancelling leaves
    it to the caller to revert from their saved snapshot."""

    stylePreview = Signal(dict)

    def __init__(self, sub: SubtitleTrack, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(f"Style des sous-titres — {sub.path.name}")
        self._sub = sub
        self._result: dict | None = None
        self._primary_color = sub.primary_color
        self._outline_color = sub.outline_color

        lay = QVBoxLayout(self)
        form = QFormLayout()

        self.font_family = QComboBox()
        choices = available_subtitle_fonts()
        for fam in choices:
            self.font_family.addItem(fam)
        current = sub.font_family if sub.font_family in choices else choices[0]
        self.font_family.setCurrentText(current)
        self.font_family.setToolTip(
            "Police utilisée dans l’aperçu et pour l’incrustation à l’export. "
            "Seules les polices installées sur ce système sont proposées."
        )
        form.addRow("Police", self.font_family)

        self.font_size = QSpinBox()
        self.font_size.setRange(10, 120)
        self.font_size.setValue(sub.font_size)
        self.font_size.setSuffix(" px")
        self.font_size.setToolTip(
            "Hauteur en pixels de la police à la résolution native de la vidéo. "
            "32–48 px convient à la plupart des vidéos 1080p; augmentez pour la 4K "
            "ou réduisez pour les petits écrans. Aperçu et export restent synchronisés."
        )
        form.addRow("Taille de la police", self.font_size)

        self.primary_btn = QPushButton()
        self._paint_color_button(self.primary_btn, self._primary_color)
        self.primary_btn.clicked.connect(self._pick_primary)
        form.addRow("Couleur du texte", self.primary_btn)

        self.outline_btn = QPushButton()
        self._paint_color_button(self.outline_btn, self._outline_color)
        self.outline_btn.clicked.connect(self._pick_outline)
        form.addRow("Couleur du contour", self.outline_btn)

        self.outline = QSpinBox()
        self.outline.setRange(0, 8)
        self.outline.setValue(sub.outline)
        form.addRow("Épaisseur du contour", self.outline)

        self.position = QComboBox()
        self.position.addItem("Bas", "bottom")
        self.position.addItem("Haut", "top")
        self.position.setCurrentIndex(
            max(0, self.position.findData(sub.position.lower())),
        )
        form.addRow("Position", self.position)

        lay.addLayout(form)

        hint = QLabel(
            "Le style est prévisualisé en direct. Parcourez la chronologie jusqu’à "
            "une réplique pour voir le résultat."
        )
        hint.setObjectName("SubtitleDialogHint")
        hint.setWordWrap(True)
        lay.addWidget(hint)

        btns = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        _localize_dialog_buttons(btns)
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        lay.addWidget(btns)

        # Live preview: re-emit whenever anything changes.
        self.font_family.currentTextChanged.connect(self._emit_preview)
        self.font_size.valueChanged.connect(self._emit_preview)
        self.outline.valueChanged.connect(self._emit_preview)
        self.position.currentIndexChanged.connect(self._emit_preview)

    # --- helpers ------------------------------------------------------

    def _current_values(self) -> dict:
        return {
            "font_family": self.font_family.currentText(),
            "font_size": self.font_size.value(),
            "primary_color": self._primary_color,
            "outline_color": self._outline_color,
            "outline": self.outline.value(),
            "position": str(self.position.currentData()),
        }

    def _emit_preview(self, *_args) -> None:
        self.stylePreview.emit(self._current_values())

    def _pick_primary(self) -> None:
        color = _choose_color_french(
            _parse_qcolor(self._primary_color), self, "Couleur du texte",
        )
        if color.isValid():
            self._primary_color = color.name(QColor.HexRgb).upper()
            self._paint_color_button(self.primary_btn, self._primary_color)
            self._emit_preview()

    def _pick_outline(self) -> None:
        color = _choose_color_french(
            _parse_qcolor(self._outline_color), self, "Couleur du contour",
        )
        if color.isValid():
            self._outline_color = color.name(QColor.HexRgb).upper()
            self._paint_color_button(self.outline_btn, self._outline_color)
            self._emit_preview()

    @staticmethod
    def _paint_color_button(btn: QPushButton, color_hex: str) -> None:
        btn.setText(color_hex)
        btn.setStyleSheet(
            f"QPushButton {{ background:{color_hex}; color:{_contrast_text(color_hex)};"
            f" border:1px solid {theme.BORDER}; border-radius:4px; padding:4px 10px; }}"
        )

    def accept(self) -> None:
        self._result = self._current_values()
        super().accept()

    def result_values(self) -> dict | None:
        return self._result


class SubtitleSyncDialog(QDialog):
    """Nudge the active subtitle's offset with a spinbox + slider. Opened
    modeless so the main window stays playable — scrub, hit Space to
    play, drag the slider, and watch the overlay move in real time."""

    offsetPreview = Signal(int)          # offset in ms (may be negative)

    def __init__(
        self, sub: SubtitleTrack, parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(f"Synchronisation des sous-titres — {sub.path.name}")
        self._saved = sub.offset_ms

        lay = QVBoxLayout(self)
        blurb = QLabel(
            "Faites glisser le curseur pendant la lecture : l’incrustation "
            "se déplace en direct. « Valider » conserve le décalage; « Annuler » l’annule."
        )
        blurb.setWordWrap(True)
        blurb.setObjectName("SubtitleDialogBlurb")
        lay.addWidget(blurb)

        form = QFormLayout()
        self.offset_spin = QDoubleSpinBox()
        self.offset_spin.setRange(-30.0, 30.0)
        self.offset_spin.setDecimals(2)
        self.offset_spin.setSingleStep(0.05)
        self.offset_spin.setSuffix(" s")
        self.offset_spin.setValue(sub.offset_ms / 1000.0)
        form.addRow("Décalage", self.offset_spin)

        self.offset_slider = QSlider(Qt.Horizontal)
        # ±5 s range by default, 10 ms granularity → 1000 steps each side.
        self.offset_slider.setRange(-500, 500)
        self.offset_slider.setValue(int(round(sub.offset_ms / 10)))
        self.offset_slider.setTickInterval(50)
        self.offset_slider.setTickPosition(QSlider.TicksBelow)
        form.addRow("Réglage fin", self.offset_slider)

        lay.addLayout(form)

        hint = QLabel(
            "Appuyez sur Espace dans la fenêtre principale pour lancer ou "
            "mettre en pause la lecture sans fermer cette boîte de dialogue."
        )
        hint.setObjectName("SubtitleDialogHint")
        lay.addWidget(hint)

        row = QHBoxLayout()
        self.reset_btn = QPushButton("Réinitialiser à 0")
        self.reset_btn.clicked.connect(lambda: self.set_offset_ms(0))
        row.addWidget(self.reset_btn)
        row.addStretch(1)
        lay.addLayout(row)

        btns = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        _localize_dialog_buttons(btns)
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        lay.addWidget(btns)

        self._syncing = False
        self.offset_spin.valueChanged.connect(self._on_spin_changed)
        self.offset_slider.valueChanged.connect(self._on_slider_changed)

    def _on_spin_changed(self, val: float) -> None:
        if self._syncing:
            return
        self._syncing = True
        self.offset_slider.setValue(int(round(val * 100)))
        self._syncing = False
        self.offsetPreview.emit(int(round(val * 1000)))

    def _on_slider_changed(self, val: int) -> None:
        if self._syncing:
            return
        self._syncing = True
        self.offset_spin.setValue(val / 100.0)
        self._syncing = False
        self.offsetPreview.emit(int(round(val * 10)))

    def set_offset_ms(self, ms: int) -> None:
        self._syncing = True
        self.offset_spin.setValue(ms / 1000.0)
        self.offset_slider.setValue(int(round(ms / 10)))
        self._syncing = False
        self.offsetPreview.emit(int(ms))

    def current_offset_ms(self) -> int:
        return int(round(self.offset_spin.value() * 1000))


def _parse_qcolor(hexstr: str) -> QColor:
    c = QColor(hexstr)
    if not c.isValid():
        return QColor("#FFFFFF")
    return c


def _contrast_text(hex_rgb: str) -> str:
    """Return black or white depending on perceived brightness of `hex_rgb`."""
    c = _parse_qcolor(hex_rgb)
    # ITU-R BT.601 luma.
    luma = 0.299 * c.redF() + 0.587 * c.greenF() + 0.114 * c.blueF()
    return "#000000" if luma > 0.55 else "#FFFFFF"

from __future__ import annotations

import importlib.util
import os
import re
import shlex
import shutil
import subprocess
import sys
import threading
from collections import deque
from json import dumps as _escape_json_string
from pathlib import Path
from typing import NamedTuple

from PySide6.QtCore import QObject, QStandardPaths, QThread, Qt, Signal, Slot
from PySide6.QtWidgets import (
    QFileDialog,
    QComboBox,
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

_PROGRESS_RE = re.compile(
    r"(?:BOITIER_PROGRESS|\[download\])\s*:?\s*(\d+(?:[.,]\d+)?)\s*%",
    re.IGNORECASE,
)
_ANSI_RE = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]")
_QUOTED_MEDIA_PATH_RE = re.compile(r"[\"']([^\"'\r\n]+\.(?:mp4|mp3))[\"']", re.IGNORECASE)


def _quality_format(max_height: int | None = None) -> str:
    height = f"[height<={max_height}]" if max_height is not None else ""
    return "/".join(
        (
            f"bestvideo[ext=mp4][vcodec^=avc1]{height}+bestaudio[ext=m4a][acodec^=mp4a]",
            f"bestvideo[ext=mp4][vcodec^=avc1]{height}+bestaudio[ext=m4a]",
            f"bestvideo[ext=mp4]{height}+bestaudio[ext=m4a]",
            f"best[ext=mp4][vcodec^=avc1][acodec^=mp4a]{height}",
            f"best[ext=mp4]{height}",
            f"bestvideo{height}+bestaudio",
            f"best{height}",
        ),
    )


QUALITY_FORMATS = {
    "Best": _quality_format(),
    "1080p": _quality_format(1080),
    "720p": _quality_format(720),
    "480p": _quality_format(480),
    "360p": _quality_format(360),
    "240p": _quality_format(240),
    "144p": _quality_format(144),
}
AUDIO_QUALITY_VALUES = {
    "Best": "0",
    "320K": "320K",
    "256K": "256K",
    "192K": "192K",
    "128K": "128K",
    "96K": "96K",
}
VIDEO_QUALITY_OPTIONS = (
    ("Best", "Meilleure qualité"),
    ("1080p", "1080p"),
    ("720p", "720p"),
    ("480p", "480p"),
    ("360p", "360p"),
    ("240p", "240p"),
    ("144p", "144p"),
)
AUDIO_QUALITY_OPTIONS = (
    ("Best", "Meilleure qualité (VBR)"),
    ("320K", "320 kbit/s"),
    ("256K", "256 kbit/s"),
    ("192K", "192 kbit/s"),
    ("128K", "128 kbit/s"),
    ("96K", "96 kbit/s"),
)
DOWNLOAD_MODES = ("video", "audio")

# These keys are persisted in QSettings and consumed by the command builder;
# only their presentation is translated.
AUTH_MODE_LABELS = {
    "None": "Aucun",
    "Browser cookies": "Cookies du navigateur",
    "Cookie file": "Fichier de cookies",
}
AUTH_MODES = tuple(AUTH_MODE_LABELS)
SUPPORTED_BROWSERS = ("brave", "chrome", "chromium", "edge", "firefox", "opera", "safari", "vivaldi", "whale")
QUALITY_LABELS = {
    "Best": "Meilleure qualité",
    "1080p": "1080p",
    "720p": "720p",
    "480p": "480p",
    "360p": "360p",
    "240p": "240p",
    "144p": "144p",
}
CONFIG_NOTE = "La configuration externe de yt-dlp est ignorée (--ignore-config)."


class DownloadInputError(ValueError):
    """An input cannot safely be passed to yt-dlp."""


def browser_specification(browser: str, profile: str = "") -> str:
    if browser not in SUPPORTED_BROWSERS:
        raise DownloadInputError("Choisissez un navigateur pris en charge.")
    # Trim outer whitespace; preserve internal spaces, Unicode and drive colons.
    if len(profile) > 1024 or any(ord(c) < 32 or ord(c) == 127 for c in profile):
        raise DownloadInputError("Le profil ne doit pas contenir de caractères de contrôle.")
    profile = profile.strip()
    if (len(profile) > 1024 or "::" in profile or profile.startswith(("+", ":"))
            or any(ord(c) < 32 or ord(c) == 127 for c in profile)):
        raise DownloadInputError("Utilisez un nom ou un chemin de profil sans caractères de contrôle, « :: » ni signe « + » initial.")
    return browser + (":" + profile if profile else "")


def validate_cookie_file(value: str | Path) -> Path:
    if not str(value).strip():
        raise DownloadInputError("Choisissez un fichier de cookies.")
    try:
        path = Path(value).expanduser().resolve()
        if not path.is_file() or path.stat().st_size > 16 * 1024 * 1024 or not os.access(path, os.R_OK):
            raise DownloadInputError("Choisissez un fichier de cookies ordinaire, lisible et ne dépassant pas 16 Mio.")
        with path.open("rb"):
            pass  # Access check only: cookie contents never enter Cove.
        return path
    except (OSError, ValueError, RuntimeError):
        raise DownloadInputError("Choisissez un fichier de cookies ordinaire, lisible et ne dépassant pas 16 Mio.") from None


def build_download_command(base_command, *, url, quality, output_folder,
                           ffmpeg_path=None, mode="video", auth_mode="None",
                           browser="", browser_profile="", cookie_file="") -> list[str]:
    url = url.strip()
    if not url or url.startswith("-") or any(ord(c) < 32 or ord(c) == 127 for c in url):
        raise DownloadInputError("Saisissez l’URL d’une vidéo ou d’un audio. Elle ne doit pas commencer par « - ».")
    if mode not in DOWNLOAD_MODES:
        raise DownloadInputError("Choisissez Vidéo ou Audio.")
    if auth_mode not in AUTH_MODES:
        raise DownloadInputError("Choisissez un mode d’authentification valide.")

    # Pin-verified yt-dlp 2026.12.12 options. External config is ignored so
    # it cannot enable cookies behind the user's visible consent choice.
    cmd = [
        *base_command,
        "--ignore-config",
        "--newline",
        "--progress",
        "--color", "never",
        "--progress-template", "download:BOITIER_PROGRESS %(progress._percent_str)s",
        "--no-playlist",
    ]
    if mode == "audio":
        cmd.extend([
            "--extract-audio", "--audio-format", "mp3",
            "--audio-quality", AUDIO_QUALITY_VALUES.get(quality, AUDIO_QUALITY_VALUES["Best"]),
            "-f", "bestaudio/best",
        ])
    else:
        cmd.extend([
            "--merge-output-format", "mp4", "--remux-video", "mp4",
            "--format-sort", "vcodec:h264,acodec:aac,ext:mp4:m4a",
            "-f", QUALITY_FORMATS.get(quality, QUALITY_FORMATS["Best"]),
        ])
    cmd.extend([
        "-P", str(output_folder), "-o", "%(title).200B [%(id)s].%(ext)s",
        "--print", "after_move:filepath",
    ])
    if ffmpeg_path:
        cmd.extend(["--ffmpeg-location", ffmpeg_path])
    if auth_mode == "Browser cookies":
        cmd.extend(["--cookies-from-browser", browser_specification(browser, browser_profile)])
    elif auth_mode == "Cookie file":
        cmd.extend(["--cookies", str(validate_cookie_file(cookie_file))])
    return [*cmd, url]


def sanitize(text: str, *, cookie_file="", browser_profile="", extra_literals=()) -> str:
    text = str(text)
    cookie_paths = set(map(str, cookie_file)) if isinstance(cookie_file, (tuple, list, set, frozenset)) else {str(cookie_file)}
    secrets = {*(str(value) for value in cookie_paths), str(browser_profile), str(browser_profile).strip(),
               *(str(value) for value in extra_literals)} - {""}
    patterns = set()
    for secret in secrets:
        path_like = "/" in secret or "\\" in secret or secret in cookie_paths
        variants = {secret, secret.replace("\\", "/"), secret.replace("/", "\\")} if path_like else {secret}
        for value in variants:
            forms = {value, repr(value)[1:-1], repr(repr(value))[1:-1],
                     _escape_json_string(value)[1:-1], _escape_json_string(value, ensure_ascii=False)[1:-1], shlex.quote(value)}
            patterns.update((re.escape(form), re.I if path_like else 0) for form in forms)
        if path_like:
            parts = re.split(r"[\\/]", secret)
            for encode in (str, lambda s: repr(s)[1:-1], lambda s: _escape_json_string(s)[1:-1],
                           lambda s: _escape_json_string(s, ensure_ascii=False)[1:-1],
                           lambda s: repr(repr(s)[1:-1])[1:-1]):
                patterns.add((r"(?:/|\\{1,4})".join(re.escape(encode(part)) for part in parts), re.I))
    literals = [re.compile(f"(?=({pattern}))", flags) for pattern, flags in sorted(patterns, key=lambda p: len(p[0]), reverse=True)]
    # Deferred: isolated parent/basename, NFC/NFD, 8.3 names and U+FFFD bytes.
    argument = re.compile(r"(?P<flag>--cookies(?:-from-browser)?)(?P<separator>['\"]?[ \t]*,[ \t]*|=|[ \t]+)(?P<value>(?:\"[^\"\r\n]*\"|'[^'\r\n]*'|[^\s,'\"\]\)]+)+)", re.I)
    rules = [
        r"(?im)skipping cookie file entry(?: due to)?(?P<value>[^\r\n]+)",
        r"(?im)(?<![\w-])(?:set-cookie|cookie|authorization|proxy-authorization|x-[\w-]*(?:token|auth)[\w-]*)[ \t]*:[ \t]*(?P<value>[^\r\n]+)",
        r"(?i)\b(?:Bearer|Basic)[ \t]+(?P<value>[^\s,;\"']+)",
        r"(?i)\b(?:SID|SIDCC|DSID|HSID|SSID|APISID|SAPISID|LOGIN_INFO|__Secure-[\w-]+|__Host-[\w-]+|YSC|VISITOR_INFO1_LIVE|VISITOR_PRIVACY_METADATA|SESSION_TOKEN|youtube_session_token)[ \t]*=[ \t]*(?P<value>\"[^\"\r\n]*\"|'[^'\r\n]*'|[^\s;,\"']+)",
    ]
    while True:
        protected = [match.span() for match in re.finditer("<redacted>", text)]
        spans = protected.copy()
        for pattern in literals:
            for match in pattern.finditer(text):
                span = (match.start(), match.start() + len(match[1]))
                # A literal inside a token cannot corrupt it; crossing its edge
                # still participates in the union and removes outside text.
                if not any(a <= span[0] and span[1] <= b for a, b in protected):
                    spans.append(span)
        for rule in rules:
            spans.extend(match.span("value") for match in re.finditer(rule, text))
        for match in argument.finditer(text):
            value = match["value"]
            if (match["separator"].isspace() and not value.startswith(("'", '"'))
                    and (value.rstrip(".!?;:").lower() in {"or", "for", "and", "to", "the", "with", "is", "in"}
                         or value in (".", "!", "?", ";"))):
                continue  # R4 prose mentions flags without granting cookie access.
            spans.append(match.span("value"))
        offset = 0
        for line in text.splitlines(keepends=True):
            if line.count("\t") + line.count(r"\t") >= 6:
                spans.append((offset, offset + len(line.rstrip("\r\n"))))
            offset += len(line)
        merged = []
        for start, end in sorted(spans):
            if merged and start <= merged[-1][1]:
                merged[-1] = (merged[-1][0], max(end, merged[-1][1]))
            else:
                merged.append((start, end))
        pieces, cursor = [], 0
        for start, end in merged:
            pieces.extend((text[cursor:start], "<redacted>"))
            cursor = end
        result = "".join([*pieces, text[cursor:]])
        if result == text:
            return result
        text = result  # Fixed point: every change removes non-token characters.


def classify_failure(output: str, auth_mode: str = "None") -> str:
    # Only terminal ERROR lines establish a category; warnings stay in Details.
    error = "\n".join(line for line in output.splitlines() if line.strip().startswith("ERROR:")).lower().replace("’", "'")
    if "not a bot" in error:
        return "BOT_VERIFICATION" if auth_mode == "None" else "AUTH_REJECTED"
    if "cookies are no longer valid" in error or "cookies have expired" in error:
        return "AUTH_REJECTED"
    if any(s in error for s in ("sign in", "login required", "authentication required", "login to")):
        return "AUTH_REQUIRED" if auth_mode == "None" else "AUTH_REJECTED"
    if "netscape format" in error or "invalid cookie file" in error:
        return "COOKIE_FILE_INVALID"
    if any(s in error for s in ("cookie database", "cookies database", "failed to load cookies", "decrypt", "keyring", "cookie file")):
        return "COOKIE_ACCESS_FAILED"
    if "yt-dlp" in error and any(s in error for s in ("not found", "no such file", "not installed", "required")):
        return "YT_DLP_MISSING"
    if "ffmpeg" in error or "postprocessing:" in error:
        return "FFMPEG_ERROR"
    if any(s in error for s in ("video unavailable", "this video is unavailable", "this video is not available",
                                "private video", "video has been removed", "has been removed by the uploader")):
        return "VIDEO_UNAVAILABLE"
    if any(s in error for s in ("unable to download", "timed out", "connection refused", "connection reset", "network is unreachable", "name resolution", "http error")):
        return "NETWORK_ERROR"
    return "GENERIC_DOWNLOAD_ERROR"


def failure_summary(category: str) -> str:
    if category in ("AUTH_REQUIRED", "BOT_VERIFICATION"):
        return "YouTube demande une authentification.\n\nChoisissez « Cookies du navigateur » ou\n« Fichier de cookies », puis réessayez.\n\nL’authentification peut aider, mais YouTube\npeut toujours refuser certaines requêtes ou certains réseaux."
    if category == "AUTH_REJECTED":
        return "YouTube a refusé cette requête malgré\nl’authentification sélectionnée.\n\nVérifiez que la session du navigateur ou le\nfichier de cookies est valide, puis réessayez."
    return {
        "COOKIE_ACCESS_FAILED": "yt-dlp n’a pas pu accéder aux cookies sélectionnés.\nVérifiez la session du navigateur ou les droits d’accès au fichier.",
        "COOKIE_FILE_INVALID": "yt-dlp n’a pas pu utiliser ce fichier de cookies.\nChoisissez un fichier valide au format Netscape.",
        "VIDEO_UNAVAILABLE": "Ce média n’est pas accessible avec cette requête.",
        "NETWORK_ERROR": "Une erreur réseau a interrompu le téléchargement.\nVérifiez votre connexion, puis réessayez.",
        "YT_DLP_MISSING": "yt-dlp est nécessaire pour télécharger des vidéos ou des audios.\nInstallez yt-dlp, puis réessayez.",
        "FFMPEG_ERROR": "Impossible de traiter le média.\nVérifiez que ffmpeg est disponible; consultez les détails.",
    }.get(category, "Le téléchargement a échoué. Consultez les détails du diagnostic yt-dlp.")


def _show_warning(parent: QWidget, title: str, text: str) -> int:
    """Show a download warning with a French dismissal button."""
    box = QMessageBox(QMessageBox.Icon.Warning, title, text,
                      QMessageBox.StandardButton.Ok, parent)
    button = box.button(QMessageBox.StandardButton.Ok)
    if button is not None:
        button.setText("Fermer")
    return box.exec()


def _popen_options(os_name: str) -> dict:
    return {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)} if os_name == "nt" else {}


class DownloadTool(NamedTuple):
    command: list[str]
    source: str


def _yt_dlp_command() -> DownloadTool | None:
    exe_name = "yt-dlp.exe" if os.name == "nt" else "yt-dlp"
    for directory in _yt_dlp_dirs():
        candidate = directory / exe_name
        if candidate.is_file():
            return DownloadTool([str(candidate)], "bundled")

    exe = shutil.which("yt-dlp")
    if exe:
        return DownloadTool([exe], "system")
    if not getattr(sys, "frozen", False) and sys.executable and importlib.util.find_spec("yt_dlp") is not None:
        return DownloadTool([sys.executable, "-m", "yt_dlp"], "python module")
    return None


def _yt_dlp_dirs() -> list[Path]:
    dirs: list[Path] = []
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        dirs.append(Path(meipass))
    if getattr(sys, "frozen", False):
        dirs.append(Path(sys.executable).resolve().parent)
    dirs.append(Path(__file__).resolve().parent.parent.parent / "assets" / "bin")
    return dirs


class DownloadWorker(QObject):
    progress = Signal(int)
    status = Signal(str)
    finished = Signal(Path)
    failed = Signal(str)
    cancelled = Signal()
    details = Signal(str)

    def __init__(
        self,
        url: str,
        quality: str,
        output_folder: Path,
        ffmpeg_path: str | None = None,
        *, mode: str = "video", auth_mode: str = "None", browser: str = "",
        browser_profile: str = "", cookie_file: str = "", extra_literals=(),
    ) -> None:
        super().__init__()
        self._url = url
        self._quality = quality
        self._mode = mode if mode in DOWNLOAD_MODES else "video"
        self._output_folder = output_folder
        self._ffmpeg_path = ffmpeg_path
        self._auth = dict(auth_mode=auth_mode, browser=browser,
                          browser_profile=browser_profile, cookie_file=cookie_file)
        self._cookie_file_input = cookie_file
        self._extra_literals = tuple(extra_literals)
        self._proc: subprocess.Popen[str] | None = None
        self._cancelled = False
        self._termination_requested = False
        self._cleanup_done = False
        self._process_lock = threading.Lock()
        self._cancel_timer: threading.Timer | None = None
        self._kill_requested = False

    def _safe(self, text: str) -> str:
        return sanitize(text, cookie_file=(self._auth["cookie_file"], self._cookie_file_input,
                        self._extra_literals[0] if self._extra_literals else ""),
                        browser_profile=self._auth["browser_profile"], extra_literals=self._extra_literals)

    def _version_details(self, tool: DownloadTool, env: dict) -> str | None:
        version = None
        reason = ""
        try:
            proc = self._start_process([*tool.command, "--ignore-config", "--version"],
                                      stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                      encoding="utf-8", errors="replace", env=env, **_popen_options(os.name))
            output, _ = proc.communicate(timeout=10)
            candidate = output.strip()
            if (proc.returncode == 0 and len(candidate) <= 64
                    and re.fullmatch(r"\d{4}\.\d{1,2}\.\d{1,2}\S*", candidate)):
                version = candidate
            else:
                reason = f"La vérification de la version s’est terminée avec le code {proc.returncode}."
        except subprocess.TimeoutExpired:
            if self._proc is not None:
                self._kill_cancelled_process(self._proc)
            reason = "Le délai de vérification de la version a été dépassé."
        except Exception as exc:  # Automatic downloads remain non-gating.
            reason = self._safe(f"Échec de la vérification de la version : {exc}")
        finally:
            self._finish_cancelled_process()
            with self._process_lock:
                self._proc = None
        source_labels = {"bundled": "inclus", "system": "installé sur le système",
                         "python module": "module Python"}
        source = source_labels.get(tool.source, tool.source)
        info = self._safe(f"yt-dlp {version or 'version inconnue'} ({source})")
        lines = [info, CONFIG_NOTE, f"Exécutable : {tool.command[0]}"]
        if reason:
            lines.append(reason)
        self.details.emit(self._safe("\n".join(lines)))
        return version

    def _start_process(self, command: list[str], **options) -> subprocess.Popen:
        proc = subprocess.Popen(command, **options)
        with self._process_lock:
            self._proc = proc
            self._termination_requested = self._cleanup_done = self._kill_requested = False
        if self._cancelled:
            self.cancel()  # Cancellation may have arrived before handle publication.
        return proc

    @Slot()
    def run(self) -> None:
        outcome, value = "failed", failure_summary("GENERIC_DOWNLOAD_ERROR")
        try:
            if self._cancelled:
                return
            tool = _yt_dlp_command()
            if tool is None:
                value = failure_summary("YT_DLP_MISSING")
                self.details.emit(f"yt-dlp : version inconnue (introuvable)\n{CONFIG_NOTE}")
                return
            cmd = build_download_command(tool.command, url=self._url, quality=self._quality,
                                         output_folder=self._output_folder,
                                         ffmpeg_path=self._ffmpeg_path, mode=self._mode,
                                         **self._auth)
            # Include the canonical path in redaction, too; never read cookies.
            if self._auth["auth_mode"] == "Cookie file":
                self._auth["cookie_file"] = cmd[cmd.index("--cookies") + 1]
            self._output_folder.mkdir(parents=True, exist_ok=True)
            output_snapshot = self._output_snapshot()
            env = os.environ.copy()
            env.update(PYTHONUTF8="1", PYTHONIOENCODING="utf-8")
            self._version_details(tool, env)  # Runs only on this worker thread.
            if self._cancelled:
                return
            self.status.emit("Démarrage du téléchargement…")
            self._start_process(
                cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                encoding="utf-8", errors="replace", bufsize=1, env=env,
                **_popen_options(os.name),
            )
            if self._cancelled:
                return
            assert self._proc.stdout is not None
            out_path, last_pct = None, 0
            recent_output: deque[str] = deque(maxlen=16)
            error_output: deque[str] = deque(maxlen=8)
            for raw_line in self._proc.stdout:
                if self._cancelled:
                    break
                line = raw_line.strip()
                if not line:
                    continue
                pct = self._progress_percent(line)
                if pct is not None:
                    last_pct = max(last_pct, pct)
                    self.progress.emit(last_pct)
                    self.status.emit(f"Téléchargement en cours… {last_pct}%")
                    continue
                maybe_path = self._path_from_line(line)
                if maybe_path is not None:
                    out_path = maybe_path
                if self._is_error_line(line):
                    error_output.append(line)  # Classify before display redaction can alter words.
                if self._is_warning_line(line) or self._is_error_line(line):
                    self.details.emit(self._safe(line))
                recent_output.append(self._safe(line))
                status = self._status_from_output(line)
                if status is not None:
                    self.status.emit(status)

            if self._cancelled:
                return
            rc = self._proc.wait(timeout=3)
            if rc != 0:
                self.details.emit(self._safe(self._failure_message(rc, error_output, recent_output)))
                value = failure_summary(classify_failure("\n".join(error_output), self._auth["auth_mode"]))
                return
            if out_path is None or self._path_from_line(str(out_path)) is None:
                out_path = self._new_output_since(output_snapshot)
            if out_path is None:
                media_name = "MP3" if self._mode == "audio" else "MP4"
                self.details.emit(self._safe(
                    "yt-dlp a terminé sans chemin de fichier exploitable. Sortie récente :\n"
                    + "\n".join(recent_output)
                ))
                value = (
                    f"Téléchargement terminé, mais aucun fichier {media_name} valide "
                    "n’a été retrouvé dans le dossier de destination. Consultez « Détails » pour le diagnostic."
                )
                return
            self.progress.emit(100)
            self.status.emit(self._safe(f"Téléchargement terminé : {out_path.name}"))
            outcome, value = "finished", out_path
        except FileNotFoundError:
            value = failure_summary("YT_DLP_MISSING")
        except DownloadInputError as exc:
            value = str(exc)  # Input validation errors use fixed copy, without input echoes.
        except Exception as exc:  # noqa: BLE001
            self.details.emit(self._safe(f"Exception pendant le téléchargement : {exc}"))
        finally:
            self._finish_cancelled_process()
            self._proc = None
            if self._cancelled:
                self.cancelled.emit()
            elif outcome == "finished":
                self.finished.emit(value)
            else:
                self.failed.emit(value)  # This channel contains only Cove's fixed summaries.

    @Slot()
    def cancel(self) -> None:
        self._cancelled = True
        proc = self._proc
        if proc is None:
            return
        with self._process_lock:
            try:
                if not self._cleanup_done and not self._termination_requested and proc.poll() is None:
                    self._termination_requested = True
                    proc.terminate()
                    self._cancel_timer = threading.Timer(3, self._kill_cancelled_process, args=(proc,))
                    self._cancel_timer.daemon = True
                    self._cancel_timer.start()
            except OSError:
                pass  # The child may exit between poll and terminate.

    def _kill_cancelled_process(self, proc: subprocess.Popen) -> None:
        with self._process_lock:
            try:
                if proc is self._proc and not self._kill_requested and proc.poll() is None:
                    self._kill_requested = True
                    proc.kill()
            except OSError:
                pass  # The child may exit just before kill.

    def _finish_cancelled_process(self) -> None:
        proc = self._proc
        if proc is None:
            return
        try:
            with self._process_lock:
                if self._cleanup_done:
                    return
                self._cleanup_done = True
                if proc.poll() is None and not self._termination_requested:
                    self._termination_requested = True
                    try:
                        proc.terminate()
                    except OSError:
                        pass  # Still reap if the child exited between poll and terminate.
            # Only the worker waits; never hold the state lock across a wait.
            proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            try:
                self._kill_cancelled_process(proc)
                proc.wait(timeout=3)
            except Exception:
                self.details.emit("Le nettoyage du processus enfant n’a pas abouti dans le délai imparti.")
        except Exception:  # Cleanup failures must still produce one terminal signal.
            self.details.emit("Impossible de terminer le nettoyage du processus enfant.")
        finally:
            with self._process_lock:
                if self._cancel_timer is not None:
                    self._cancel_timer.cancel()
                    self._cancel_timer = None

    @staticmethod
    def _progress_percent(line: str) -> int | None:
        clean = _ANSI_RE.sub("", str(line))
        match = _PROGRESS_RE.search(clean)
        if not match:
            return None
        percent = float(match.group(1).replace(",", "."))
        return max(0, min(100, int(percent)))

    @staticmethod
    def _is_warning_line(line: str) -> bool:
        return line.startswith("WARNING:")

    @staticmethod
    def _is_error_line(line: str) -> bool:
        return line.startswith("ERROR:")

    @staticmethod
    def _status_from_output(line: str) -> str | None:
        lowered = line.lower()
        if "[merger]" in lowered or "merging formats" in lowered:
            return "Fusion en cours…"
        if (
            "remux" in lowered
            or "post-process" in lowered
            or "postprocess" in lowered
            or "[movefiles]" in lowered
            or "deleting original file" in lowered
        ):
            return "Finalisation…"
        if line.startswith("[download]"):
            return "Téléchargement en cours…"
        return None

    @staticmethod
    def _failure_message(
        return_code: int,
        error_output: deque[str],
        recent_output: deque[str],
    ) -> str:
        message = f"yt-dlp s’est terminé avec le code {return_code}."
        context = list(dict.fromkeys([*error_output, *recent_output]))
        if context:
            message = f"{message}\n\n" + "\n".join(context)
        return message

    def _output_suffix(self) -> str:
        return ".mp3" if self._mode == "audio" else ".mp4"

    def _path_from_line(self, line: str) -> Path | None:
        clean = _ANSI_RE.sub("", str(line)).strip()
        quoted = _QUOTED_MEDIA_PATH_RE.search(clean)
        raw_path = quoted.group(1) if quoted else clean.strip("\"'")
        if Path(raw_path).suffix.lower() != self._output_suffix():
            return None
        try:
            root = self._output_folder.resolve()
            candidate = Path(raw_path)
            if not candidate.is_absolute():
                candidate = root / candidate
            candidate = candidate.resolve()
            if (candidate.suffix.lower() == self._output_suffix() and candidate.is_file()
                    and candidate.is_relative_to(root)):
                return candidate
        except (OSError, ValueError, RuntimeError):
            pass
        return None

    def _output_snapshot(self) -> dict[Path, tuple[int, int]]:
        """Remember existing outputs so a missing yt-dlp print line can be recovered safely."""
        snapshot: dict[Path, tuple[int, int]] = {}
        try:
            root = self._output_folder.resolve()
            for path in root.iterdir():
                if path.suffix.lower() != self._output_suffix() or not path.is_file():
                    continue
                resolved = path.resolve()
                if resolved.is_relative_to(root):
                    stat = path.stat()
                    snapshot[resolved] = (stat.st_mtime_ns, stat.st_size)
        except (OSError, ValueError, RuntimeError):
            pass
        return snapshot

    def _new_output_since(self, snapshot: dict[Path, tuple[int, int]]) -> Path | None:
        """Find exactly one new/changed expected output in the chosen destination."""
        changed: list[Path] = []
        try:
            root = self._output_folder.resolve()
            for path in root.iterdir():
                if path.suffix.lower() != self._output_suffix() or not path.is_file():
                    continue
                resolved = path.resolve()
                if not resolved.is_relative_to(root):
                    continue
                stat = path.stat()
                if snapshot.get(resolved) != (stat.st_mtime_ns, stat.st_size):
                    candidate = self._path_from_line(str(resolved))
                    if candidate is not None:
                        changed.append(candidate)
        except (OSError, ValueError, RuntimeError):
            return None
        return changed[0] if len(changed) == 1 else None


class DownloadVideoDialog(QDialog):
    downloadFinished = Signal(Path)

    def __init__(self, parent=None, ffmpeg_path: str | None = None, *, settings=None) -> None:  # noqa: ANN001
        super().__init__(parent)
        self.setWindowTitle("Télécharger une vidéo ou un audio")
        self.setModal(False)
        self.resize(620, 460)
        self._ffmpeg_path = ffmpeg_path
        self._settings = settings
        self._thread: QThread | None = None
        self._worker: DownloadWorker | None = None

        root = QVBoxLayout(self)
        root.setContentsMargins(18, 18, 18, 18)
        root.setSpacing(12)

        form = QFormLayout()
        form.setLabelAlignment(Qt.AlignRight)
        form.setFormAlignment(Qt.AlignTop)
        form.setHorizontalSpacing(12)
        form.setVerticalSpacing(10)

        self.mode_combo = QComboBox()
        self.mode_combo.addItem("Vidéo (MP4)", "video")
        self.mode_combo.addItem("Audio uniquement (MP3)", "audio")
        self.mode_combo.setAccessibleName("Type de téléchargement")
        form.addRow("Type", self.mode_combo)

        self.url_edit = QLineEdit()
        self.url_edit.setPlaceholderText("https://…")
        self.url_edit.setAccessibleName("Adresse Web de la vidéo ou de l’audio")
        form.addRow("URL du média", self.url_edit)

        self.quality_label = QLabel("Qualité vidéo")
        self.quality_combo = QComboBox()
        self.quality_combo.setAccessibleName("Qualité ou débit de téléchargement")
        form.addRow(self.quality_label, self.quality_combo)
        self.quality_hint = QLabel()
        self.quality_hint.setWordWrap(True)

        folder_row = QHBoxLayout()
        self.folder_edit = QLineEdit(str(self._default_output_folder()))
        self.folder_edit.setReadOnly(True)
        self.folder_edit.setAccessibleName("Dossier de destination")
        self.folder_btn = QPushButton("Choisir…")
        self.folder_btn.clicked.connect(self._choose_folder)
        folder_row.addWidget(self.folder_edit, stretch=1)
        folder_row.addWidget(self.folder_btn)
        form.addRow("Dossier de destination", folder_row)
        root.addLayout(form)
        root.addWidget(self.quality_hint)
        self.mode_combo.currentIndexChanged.connect(self._media_mode_changed)
        self._media_mode_changed()

        self.advanced_btn = QPushButton("Options avancées ▸")
        self.advanced_btn.setCheckable(True)
        self.advanced_btn.setAccessibleName("Afficher les options avancées de téléchargement")
        self.advanced_options = QWidget(self)
        self.advanced_options.setObjectName("AdvancedDownloadOptions")
        self.advanced_options.hide()
        advanced_form = QFormLayout(self.advanced_options)
        advanced_form.setLabelAlignment(Qt.AlignRight)
        advanced_form.setHorizontalSpacing(12)
        advanced_form.setVerticalSpacing(8)

        self.auth_combo = QComboBox()
        for mode in AUTH_MODES:
            self.auth_combo.addItem(AUTH_MODE_LABELS[mode], mode)
        self.auth_combo.setAccessibleName("Mode d’authentification")
        advanced_form.addRow("Authentification", self.auth_combo)
        self.browser_combo = QComboBox()
        self.browser_combo.addItem("Choisir un navigateur", "")
        for browser in SUPPORTED_BROWSERS:
            self.browser_combo.addItem(browser.capitalize(), browser)
        self.browser_combo.setAccessibleName("Navigateur")
        self.profile_edit = QLineEdit()
        self.profile_edit.setPlaceholderText("Profil (facultatif)")
        self.profile_edit.setAccessibleName("Profil du navigateur")
        self.browser_label = QLabel("Navigateur")
        self.browser_label.setBuddy(self.browser_combo)
        self.profile_label = QLabel("Profil")
        self.profile_label.setBuddy(self.profile_edit)
        advanced_form.addRow(self.browser_label, self.browser_combo)
        advanced_form.addRow(self.profile_label, self.profile_edit)
        self.cookie_edit = QLineEdit()
        self.cookie_edit.setReadOnly(True)
        self.cookie_edit.setAccessibleName("Fichier de cookies")
        self.cookie_btn = QPushButton("Choisir…")
        self.cookie_btn.clicked.connect(self._choose_cookie_file)
        self.cookie_label = QLabel("Fichier de cookies")
        self.cookie_label.setBuddy(self.cookie_edit)
        self.cookie_row = QHBoxLayout()
        self.cookie_row.addWidget(self.cookie_edit, stretch=1)
        self.cookie_row.addWidget(self.cookie_btn)
        advanced_form.addRow(self.cookie_label, self.cookie_row)
        self.cookie_btn.setAccessibleName("Choisir un fichier de cookies")
        self.auth_hint = QLabel()
        self.auth_hint.setWordWrap(True)
        advanced_form.addRow(self.auth_hint)
        self._restore_auth()
        self.auth_combo.currentIndexChanged.connect(self._auth_changed)
        self._auth_changed()
        self.advanced_btn.toggled.connect(self._advanced_options_toggled)
        root.addWidget(self.advanced_btn)
        root.addWidget(self.advanced_options)
        if self.auth_combo.currentData() != "None":
            self.advanced_btn.setChecked(True)

        self.progress_bar = QProgressBar()
        self.progress_bar.setObjectName("DownloadProgressBar")
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.setTextVisible(True)
        self.progress_bar.setFormat("%p%")
        self.progress_bar.setMinimumSize(150, 18)
        self.progress_bar.setAccessibleName("Progression du téléchargement")
        self.progress_bar.setProperty("progressLabelOnChunk", False)
        self.progress_bar.valueChanged.connect(self._update_progress_contrast)
        root.addWidget(self.progress_bar)

        self.status_label = QLabel("Prêt")
        self.status_label.setObjectName("Muted")
        self.status_label.setWordWrap(True)
        root.addWidget(self.status_label)

        self.details_btn = QPushButton("Détails")
        self.details_btn.setCheckable(True)
        self.details_btn.setAccessibleName("Afficher les détails du téléchargement")
        self.details_edit = QPlainTextEdit()
        self.details_edit.setReadOnly(True)
        self.details_edit.setAccessibleName("Détails du téléchargement")
        self.details_edit.setPlainText(CONFIG_NOTE)
        self.details_edit.hide()
        self.details_btn.toggled.connect(self.details_edit.setVisible)
        root.addWidget(self.details_btn)
        root.addWidget(self.details_edit)

        btn_row = QHBoxLayout()
        btn_row.addStretch(1)
        self.cancel_btn = QPushButton("Annuler")
        self.cancel_btn.setEnabled(False)
        self.cancel_btn.clicked.connect(self._cancel_download)
        self.download_btn = QPushButton("Télécharger")
        self.download_btn.setObjectName("PrimaryButton")
        self.download_btn.clicked.connect(self._start_download)
        btn_row.addWidget(self.cancel_btn)
        btn_row.addWidget(self.download_btn)
        root.addLayout(btn_row)

    def _media_mode_changed(self, *_args) -> None:
        mode = self.mode_combo.currentData()
        current = self.quality_combo.currentData()
        if mode == "audio":
            options = AUDIO_QUALITY_OPTIONS
            self.quality_label.setText("Débit audio")
            self.quality_hint.setText(
                "Télécharge un MP3. Le débit choisi ne peut pas dépasser la qualité de la source YouTube."
            )
        else:
            options = VIDEO_QUALITY_OPTIONS
            self.quality_label.setText("Résolution maximale")
            self.quality_hint.setText(
                "Télécharge un MP4 jusqu’à la résolution choisie; si elle n’est pas disponible, yt-dlp prend la meilleure qualité inférieure."
            )
        self.quality_combo.blockSignals(True)
        self.quality_combo.clear()
        for value, label in options:
            self.quality_combo.addItem(label, value)
        index = self.quality_combo.findData(current)
        self.quality_combo.setCurrentIndex(index if index >= 0 else 0)
        self.quality_combo.blockSignals(False)

    def _advanced_options_toggled(self, expanded: bool) -> None:
        self.advanced_options.setVisible(expanded)
        self.advanced_btn.setText("Options avancées ▾" if expanded else "Options avancées ▸")

    def _auth_values(self) -> dict:
        return dict(auth_mode=self.auth_combo.currentData(), browser=self.browser_combo.currentData(),
                    browser_profile=self.profile_edit.text(), cookie_file=self.cookie_edit.text())

    def _restore_auth(self) -> None:
        if self._settings is None:
            return
        try:
            values = [self._settings.value("downloader/" + key, "None" if key == "auth_mode" else "")
                      for key in ("auth_mode", "browser", "browser_profile", "cookie_file")]
            mode, browser, profile, cookie = values
            if (not all(isinstance(v, str) for v in values) or mode not in AUTH_MODES
                    or browser not in ("", *SUPPORTED_BROWSERS) or len(cookie) > 4096
                    or any(ord(c) < 32 for c in cookie)):
                return
            browser_specification(browser or "firefox", profile)  # Syntax only; no cookie access.
            self.auth_combo.setCurrentIndex(self.auth_combo.findData(mode))
            self.browser_combo.setCurrentIndex(max(0, self.browser_combo.findData(browser)))
            self.profile_edit.setText(profile.strip())
            self.cookie_edit.setText(cookie)
        except Exception:
            pass  # Malformed preferences always leave None/empty defaults.

    def _auth_changed(self) -> None:
        mode = self.auth_combo.currentData()
        enabled = not hasattr(self, "download_btn") or self.download_btn.isEnabled()
        for widget in (self.browser_label, self.browser_combo, self.profile_label, self.profile_edit):
            widget.setVisible(mode == "Browser cookies")
            widget.setEnabled(mode == "Browser cookies" and enabled)
        for widget in (self.cookie_label, self.cookie_edit, self.cookie_btn):
            widget.setVisible(mode == "Cookie file")
            widget.setEnabled(mode == "Cookie file" and enabled)
        self.auth_hint.setText({
            "None": "Aucune authentification. Vidéos publiques uniquement.",
            "Browser cookies": "yt-dlp utilisera la session ouverte dans ce navigateur pour ce téléchargement.",
            "Cookie file": "yt-dlp utilisera les cookies de ce fichier et pourra le mettre à jour.",
        }[mode])

    def _choose_cookie_file(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Choisir un fichier de cookies", self.cookie_edit.text())
        if path:
            self.cookie_edit.setText(path)

    def _safe(self, text: str) -> str:
        return sanitize(text, cookie_file=(self.cookie_edit.text(), getattr(self, "_redaction_literals", ("",))[0]), browser_profile=self.profile_edit.text(),
                        extra_literals=getattr(self, "_redaction_literals", ()))

    def _append_details(self, text: str) -> None:
        self.details_edit.appendPlainText(self._safe(text))

    def closeEvent(self, event) -> None:  # noqa: ANN001
        self.cancel_and_wait()
        super().closeEvent(event)

    def cancel_and_wait(self) -> None:
        if self._worker is not None:
            self._worker.cancel()
        if self._thread is not None and self._thread.isRunning():
            self._thread.quit()
            self._thread.wait()

    def _default_output_folder(self) -> Path:
        location = QStandardPaths.writableLocation(QStandardPaths.DownloadLocation)
        if location:
            return Path(location)
        return Path.home() / "Downloads"

    def _choose_folder(self) -> None:
        folder = QFileDialog.getExistingDirectory(
            self,
            "Choisir le dossier de destination",
            self.folder_edit.text(),
        )
        if folder:
            self.folder_edit.setText(folder)

    def _start_download(self) -> None:
        url = self.url_edit.text().strip()
        output_folder = Path(self.folder_edit.text()).expanduser()
        auth = self._auth_values()
        self._redaction_literals = (auth["cookie_file"], auth["browser_profile"])
        try:
            mode = self.mode_combo.currentData()
            cmd = build_download_command(["yt-dlp"], url=url, quality=self.quality_combo.currentData(),
                                         output_folder=output_folder, mode=mode, **auth)
            if auth["auth_mode"] == "Browser cookies":
                auth["browser_profile"] = auth["browser_profile"].strip()
                self.profile_edit.setText(auth["browser_profile"])
            if auth["auth_mode"] == "Cookie file":
                auth["cookie_file"] = cmd[cmd.index("--cookies") + 1]
                self.cookie_edit.setText(auth["cookie_file"])
        except DownloadInputError as exc:
            _show_warning(self, "Entrée de téléchargement invalide", str(exc))
            return
        if self._settings is not None:
            for key, value in auth.items():
                self._settings.setValue("downloader/" + key, value)
        self.details_edit.clear()  # The worker supplies the config note with its diagnostics.
        self.progress_bar.setRange(0, 0)  # Show activity while yt-dlp resolves formats/metadata.
        self._update_progress_contrast(self.progress_bar.value())
        self.status_label.setText("Préparation du téléchargement…")
        self.download_btn.setEnabled(False)
        self.cancel_btn.setEnabled(True)
        self.url_edit.setEnabled(False)
        self.mode_combo.setEnabled(False)
        self.quality_combo.setEnabled(False)
        self.folder_btn.setEnabled(False)
        self.auth_combo.setEnabled(False)
        self.advanced_btn.setEnabled(False)
        self._auth_changed()

        thread = QThread(self)
        worker = DownloadWorker(
            url,
            self.quality_combo.currentData(),
            output_folder,
            self._ffmpeg_path,
            mode=mode,
            **auth, extra_literals=self._redaction_literals,
        )
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.progress.connect(self._on_download_progress, Qt.QueuedConnection)
        worker.status.connect(self.status_label.setText, Qt.QueuedConnection)
        worker.details.connect(self._append_details, Qt.QueuedConnection)
        worker.finished.connect(self._download_finished, Qt.QueuedConnection)
        worker.failed.connect(self._download_failed, Qt.QueuedConnection)
        worker.cancelled.connect(self._download_cancelled, Qt.QueuedConnection)
        worker.finished.connect(thread.quit, Qt.QueuedConnection)
        worker.failed.connect(thread.quit, Qt.QueuedConnection)
        worker.cancelled.connect(thread.quit, Qt.QueuedConnection)
        thread.finished.connect(worker.deleteLater)
        thread.finished.connect(thread.deleteLater)
        thread.finished.connect(self._thread_finished)
        self._thread = thread
        self._worker = worker
        thread.start()

    def _on_download_progress(self, percent: int) -> None:
        """Switch from the startup activity animation to a visible percentage."""
        if self.progress_bar.maximum() == 0:
            self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(max(0, min(100, int(percent))))

    def _update_progress_contrast(self, value: int) -> None:
        """Use the theme's high-contrast ink once the label sits over the fill."""
        maximum = self.progress_bar.maximum()
        on_filled_chunk = maximum > 0 and value * 100 >= maximum * 65
        if self.progress_bar.property("progressLabelOnChunk") == on_filled_chunk:
            return
        self.progress_bar.setProperty("progressLabelOnChunk", on_filled_chunk)
        style = self.progress_bar.style()
        style.unpolish(self.progress_bar)
        style.polish(self.progress_bar)
        self.progress_bar.update()

    def _cancel_download(self) -> None:
        if self._worker is not None:
            self.status_label.setText("Annulation en cours…")
            self._worker.cancel()

    def _download_finished(self, path: Path) -> None:
        self.downloadFinished.emit(path)
        self.accept()

    def _download_failed(self, message: str) -> None:
        # The worker failed signal carries only fixed, input-free Cove copy.
        self.status_label.setText(message)
        _show_warning(self, "Échec du téléchargement", message)
        if self._thread is None:
            self._reset_controls()

    def _download_cancelled(self) -> None:
        self.status_label.setText("Téléchargement annulé")
        if self._thread is None:
            self._reset_controls()

    def _thread_finished(self) -> None:
        self._thread = None
        self._worker = None
        self._reset_controls()

    def _reset_controls(self) -> None:
        if self.progress_bar.maximum() == 0:
            self.progress_bar.setRange(0, 100)
            self.progress_bar.setValue(0)
        self.download_btn.setEnabled(True)
        self.cancel_btn.setEnabled(False)
        self.url_edit.setEnabled(True)
        self.mode_combo.setEnabled(True)
        self.quality_combo.setEnabled(True)
        self.folder_btn.setEnabled(True)
        self.auth_combo.setEnabled(True)
        self.advanced_btn.setEnabled(True)
        self._auth_changed()

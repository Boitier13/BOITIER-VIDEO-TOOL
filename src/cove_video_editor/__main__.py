import argparse
import faulthandler
import os
from pathlib import Path
import sys

# PyInstaller `--windowed` builds detach from the console, which sets
# `sys.stderr` to None. `faulthandler.enable()` without args tries to
# register stderr's fd and raises `RuntimeError: sys.stderr is None`
# before the GUI even starts. Point it at a real file when there's no
# stderr, so crash tracebacks still land somewhere (a log next to the
# user data dir) instead of nuking the app on startup.
if sys.stderr is not None and hasattr(sys.stderr, "fileno"):
    try:
        faulthandler.enable()
    except (RuntimeError, OSError, ValueError):
        pass
else:
    try:
        from .portable import is_portable, portable_data_dir
        if is_portable():
            log_dir = portable_data_dir("boitier-video-tool")
        elif sys.platform == "win32":
            log_dir = os.path.join(
                os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"),
                "BoitierVideoTool",
            )
        else:
            log_dir = os.path.join(os.path.expanduser("~"), ".boitier-video-tool")
        os.makedirs(log_dir, exist_ok=True)
        _fault_log = open(os.path.join(log_dir, "faulthandler.log"), "a", buffering=1)
        faulthandler.enable(file=_fault_log)
    except (OSError, RuntimeError, ValueError):
        pass

# Qt's default media backend on Linux is GStreamer, which crashes on AV1 /
# unusual codecs. PySide6 6.5+ ships an FFmpeg-based backend that covers
# everything we need — opt into it before QApplication touches the plugins.
os.environ.setdefault("QT_MEDIA_BACKEND", "ffmpeg")

from PySide6.QtCore import QTimer  # noqa: E402
from PySide6.QtGui import QIcon  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from . import __version__, theme, updater  # noqa: E402
from .branding import APP_DISPLAY_NAME  # noqa: E402
from .project_io import PROJECT_EXT  # noqa: E402
from .app import ICON_PATH, MainWindow, drain_surviving_media_threads  # noqa: E402


class _FrenchArgumentParser(argparse.ArgumentParser):
    """French user-facing argparse text while preserving option spellings."""
    def format_usage(self):
        return super().format_usage().replace("usage:", "Utilisation :", 1)

    def format_help(self):
        text = super().format_help().replace("usage:", "Utilisation :", 1)
        return text.replace("options:", "Options :", 1)

    def error(self, message):
        message = message.replace(
            "argument --project: expected one argument",
            "l’option --project doit être suivie d’un chemin",
        )
        self.print_usage(sys.stderr)
        self.exit(2, f"{self.prog}: erreur : {message}\n")


class _ProjectPathAction(argparse.Action):
    def __call__(self, parser, namespace, values, option_string=None):
        if getattr(namespace, self.dest, None) is not None:
            parser.error("--project ne peut être indiqué qu’une seule fois")
        setattr(namespace, self.dest, values)


class _VersionAction(argparse.Action):
    """Expose the packaged version even in PyInstaller's windowed builds."""

    def __init__(self, option_strings, dest, **kwargs):
        super().__init__(option_strings, dest, nargs=0, **kwargs)

    def __call__(self, parser, namespace, values, option_string=None):
        report_path = os.environ.get("BOITIER_VERSION_FILE")
        if report_path:
            expected_path = updater.update_data_dir() / "startup-health.ok.version"
            try:
                if Path(report_path).resolve() != expected_path.resolve():
                    parser.exit(1, f"{parser.prog}: impossible de vérifier la version.\n")
                expected_path.parent.mkdir(parents=True, exist_ok=True)
                expected_path.write_text(f"{__version__}\n", encoding="ascii")
            except (OSError, RuntimeError, ValueError):
                parser.exit(1, f"{parser.prog}: impossible de vérifier la version.\n")
        else:
            parser._print_message(f"{APP_DISPLAY_NAME} {__version__}\n", sys.stdout)
        parser.exit()


def _parse_startup_args(
    argv: list[str],
) -> tuple[argparse.ArgumentParser, Path | None, list[str]]:
    """Parse the app's option before Qt consumes its own command-line tokens."""
    launcher = os.path.basename(argv[0])
    prog = "python3 -m cove_video_editor" if launcher == "__main__.py" else launcher
    parser = _FrenchArgumentParser(
        prog=prog, allow_abbrev=False, add_help=False,
        description=f"Démarrer {APP_DISPLAY_NAME}, en ouvrant éventuellement un projet.",
        epilog="Les options Qt comme -platform et -style sont également acceptées. "
               "Les formes -platform, --platform, -style et --style suivies d’un "
               "argument séparé nécessitent une valeur ne commençant pas par « - ». "
               "Les autres options Qt sont transmises sans validation. "
               "Pour un chemin commençant par « - », utilisez --project=CHEMIN.",
    )
    parser.add_argument(
        "-h", "--help", action="help",
        help="Afficher ce message d’aide et quitter.",
    )
    parser.add_argument(
        "--version", action=_VersionAction,
        help=f"Afficher la version de {APP_DISPLAY_NAME} et quitter.",
    )
    parser.add_argument(
        "--project", metavar="CHEMIN", action=_ProjectPathAction,
        help="ouvrir un projet .coveproj existant après l’affichage de la fenêtre",
    )
    args, remainder = parser.parse_known_args(argv[1:])
    qt_value_options = {"-platform", "--platform", "-style", "--style"}
    for index, option in enumerate(remainder):
        if option in qt_value_options:
            if index + 1 >= len(remainder) or remainder[index + 1].startswith("-"):
                parser.error(f"{option} doit être suivi d’une valeur ne commençant pas par « - »")
    path = None
    if args.project is not None:
        if not args.project:
            parser.error("--project CHEMIN ne doit pas être vide")
        # abspath uses the launch directory, preserving symlinks and literal ~.
        path = Path(os.path.abspath(args.project))
        if not os.path.isfile(path):
            parser.error(f"--project doit désigner un fichier existant : {path}")
        if path.suffix.lower() != PROJECT_EXT:
            parser.error(f"--project doit désigner un fichier avec l’extension {PROJECT_EXT} : {path}")
    return parser, path, remainder


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv if argv is None else argv)
    parser, project_path, remainder = _parse_startup_args(argv)
    app = QApplication([argv[0], *remainder])
    leftover = app.arguments()[1:]
    if leftover:
        parser.print_usage(file=sys.stderr)
        print(f"{parser.prog}: erreur : arguments non pris en charge : {' '.join(leftover)}",
              file=sys.stderr)
        print(f"{APP_DISPLAY_NAME} utilise --project CHEMIN; les options Qt "
              "comme -platform/-style sont également acceptées.", file=sys.stderr)
        return 2
    app.setApplicationName(APP_DISPLAY_NAME)
    app.setOrganizationName("BOITIER")
    app.setWindowIcon(QIcon(str(ICON_PATH)))
    theme.apply_theme(app)
    win = MainWindow()
    mode = updater.detect_distribution_mode()
    health_plan = updater.startup_health_plan(__version__, mode)
    try:
        win.show()
        if project_path is not None:
            win.open_startup_project(project_path)
        if health_plan is not None:
            QTimer.singleShot(
                8000,
                lambda plan=health_plan: updater.complete_startup_health_plan(plan),
            )
        code = app.exec()
    finally:
        # A parked media thread needs joining even after the event loop ends.
        drain_surviving_media_threads()
    return code


if __name__ == "__main__":
    sys.exit(main())

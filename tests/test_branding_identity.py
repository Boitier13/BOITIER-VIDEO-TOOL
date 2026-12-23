"""Keep BOITIER's public identity separate from inherited file/API contracts."""
from pathlib import Path
import re
import struct

ROOT = Path(__file__).resolve().parents[1]
DISPLAY_NAME = "Boitier Video Tool"


def test_distribution_identity_changes_without_renaming_import_package():
    project = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert 'name = "boitier-video-tool"' in project
    assert 'boitier-video-tool = "cove_video_editor.__main__:main"' in project
    source_version = (ROOT / "src/cove_video_editor/__init__.py").read_text(encoding="utf-8")
    project_version = re.search(r'^version = "([^"]+)"$', project, re.MULTILINE).group(1)
    assert f'__version__ = "{project_version}"' in source_version
    branding = (ROOT / "src/cove_video_editor/branding.py").read_text(encoding="utf-8")
    assert f'APP_DISPLAY_NAME = "{DISPLAY_NAME}"' in branding
    assert f'description = "{DISPLAY_NAME}:' in project
    assert f'maintainers = [{{ name = "{DISPLAY_NAME} contributors" }}]' in project
    assert 'cove_video_editor = ["assets/*.png"' in project


def test_build_script_defaults_match_the_package_version():
    project = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    version = re.search(r'^version = "([^"]+)"$', project, re.MULTILINE).group(1)
    windows = (ROOT / "build.ps1").read_text(encoding="utf-8")
    linux = (ROOT / "scripts/build-release.sh").read_text(encoding="utf-8")
    wine = (ROOT / "scripts/build-windows-wine.sh").read_text(encoding="utf-8")
    assert f'[string]$Version = "{version}"' in windows
    assert f'VERSION="${{VERSION:-{version}}}"' in linux
    assert f'VERSION="${{VERSION:-{version}}}"' in wine


def test_project_file_contract_remains_compatible():
    source = (ROOT / "src/cove_video_editor/project_io.py").read_text(encoding="utf-8")
    assert 'FORMAT = "cove-video-editor-project"' in source
    assert 'PROJECT_EXT = ".coveproj"' in source


def test_brand_names_and_launcher_assets_match():
    app = (ROOT / "src/cove_video_editor/app.py").read_text(encoding="utf-8")
    entry = (ROOT / "src/cove_video_editor/__main__.py").read_text(encoding="utf-8")
    desktop = (ROOT / "packaging/boitier-video-tool.desktop").read_text(encoding="utf-8")
    installer = (ROOT / "packaging/installer.iss").read_text(encoding="utf-8")
    windows_build = (ROOT / "build.ps1").read_text(encoding="utf-8")
    linux_build = (ROOT / "scripts/build-release.sh").read_text(encoding="utf-8")
    theme = (ROOT / "src/cove_video_editor/theme.py").read_text(encoding="utf-8")
    titlebar = (ROOT / "src/cove_video_editor/titlebar.py").read_text(encoding="utf-8")
    updater = (ROOT / "src/cove_video_editor/updater.py").read_text(encoding="utf-8")

    # Keep stable internal paths/keys so existing preferences and update data survive.
    assert 'SETTINGS_APP = "BOITIER VIDEO TOOL"' in app
    assert 'SETTINGS_APP = "BOITIER VIDEO TOOL"' in theme
    assert 'return root / "BOITIER" / "BOITIER VIDEO TOOL" / "updates"' in updater
    assert "app.setApplicationName(APP_DISPLAY_NAME)" in entry
    assert 'app.setOrganizationName("BOITIER")' in entry
    assert "app.setWindowIcon(QIcon(str(ICON_PATH)))" in entry
    assert 'ICON_PATH = ASSETS_DIR / "boitier_icon.png"' in app
    assert 'self.setWindowIcon(QIcon(str(ICON_PATH)))' in app
    assert '_ICON_PATH = _ASSETS / "boitier_icon.png"' in titlebar
    assert 'self.setWindowTitle(f"{APP_DISPLAY_NAME} v{__version__}")' in app
    assert f"Name={DISPLAY_NAME}" in desktop
    assert "Exec=boitier-video-tool" in desktop
    assert "Icon=boitier-video-tool" in desktop
    assert f"AppName={DISPLAY_NAME}" in installer
    assert f"DefaultGroupName={DISPLAY_NAME}" in installer
    assert f"{{group}}\\{DISPLAY_NAME}" in installer
    assert f"{{autodesktop}}\\{DISPLAY_NAME}" in installer
    assert "UninstallDisplayIcon={app}\\boitier-video-tool.exe" in installer
    assert "SetupIconFile={#IconFile}" in installer
    assert "$App        = \"boitier-video-tool\"" in windows_build
    assert "Image.open('boitier_icon.png').save(" in windows_build
    assert "'--icon', 'boitier_icon.ico'" in windows_build
    assert r'cove_video_editor\assets\boitier_icon.png' in windows_build
    assert 'APP_NAME="boitier-video-tool"' in linux_build
    assert '--add-data "src/cove_video_editor/assets/boitier_icon.png:cove_video_editor/assets"' in linux_build
    assert f'DISPLAY_NAME="{DISPLAY_NAME}"' in linux_build


def test_packaged_brand_icon_is_the_runtime_icon():
    root_icon = ROOT / "boitier_icon.png"
    runtime_icon = ROOT / "src/cove_video_editor/assets/boitier_icon.png"
    content = root_icon.read_bytes()
    assert content == runtime_icon.read_bytes()
    assert content.startswith(b"\x89PNG\r\n\x1a\n")
    width, height = struct.unpack(">II", content[16:24])
    assert width == height and width >= 512

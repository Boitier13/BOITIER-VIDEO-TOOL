"""Keep BOITIER's public identity separate from inherited file/API contracts."""
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]


def test_distribution_identity_changes_without_renaming_import_package():
    project = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert 'name = "boitier-video-tool"' in project
    assert 'boitier-video-tool = "cove_video_editor.__main__:main"' in project
    assert (ROOT / "src/cove_video_editor/__init__.py").is_file()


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
    assert 'SETTINGS_APP = "BOITIER VIDEO TOOL"' in app
    assert 'app.setApplicationName("BOITIER VIDEO TOOL")' in entry
    assert 'app.setOrganizationName("BOITIER")' in entry
    assert 'self.setWindowTitle(f"BOITIER VIDEO TOOL v{__version__}")' in app
    assert "Name=BOITIER VIDEO TOOL" in desktop
    assert "Exec=boitier-video-tool" in desktop
    assert "Icon=boitier-video-tool" in desktop
    assert "AppName=BOITIER VIDEO TOOL" in installer
    assert "boitier-video-tool.exe" in installer
    assert "$App        = \"boitier-video-tool\"" in windows_build
    assert 'APP_NAME="boitier-video-tool"' in linux_build


def test_packaged_brand_icon_is_the_runtime_icon():
    root_icon = ROOT / "boitier_icon.png"
    runtime_icon = ROOT / "src/cove_video_editor/assets/boitier_icon.png"
    assert root_icon.read_bytes() == runtime_icon.read_bytes()
    assert root_icon.read_bytes().startswith(b"\x89PNG\r\n\x1a\n")

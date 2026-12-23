"""Windows self-update support for installed and portable BOITIER builds.

The release manifest is the single version/asset source consumed by the app.
Downloads are verified before a PowerShell helper is allowed to touch the
installed program. The helper keeps an old copy until the new app confirms a
stable startup; on failure it restores and relaunches the previous version.
"""
from __future__ import annotations

import hashlib
import json
import os
import queue
import re
import shutil
import subprocess
import sys
import tempfile
import threading
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable
from urllib.error import HTTPError
from urllib.parse import quote, urlsplit
from urllib.request import Request, urlopen

from PySide6.QtCore import QObject, Signal, Slot


GITHUB_OWNER = "Boitier13"
GITHUB_REPOSITORY = "BOITIER-VIDEO-TOOL"
LATEST_RELEASE_API = (
    f"https://api.github.com/repos/{GITHUB_OWNER}/{GITHUB_REPOSITORY}/releases/latest"
)
MANIFEST_NAME = "latest.json"
MANIFEST_SCHEMA = 1
MAX_RELEASE_RESPONSE_BYTES = 1024 * 1024
MAX_MANIFEST_BYTES = 128 * 1024
MAX_UPDATE_BYTES = 1024 * 1024 * 1024
NETWORK_TIMEOUT_SECONDS = 20
_HEX_SHA256_RE = re.compile(r"[0-9a-f]{64}\Z")
_VERSION_RE = re.compile(r"(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\Z")
_ASSET_NAME_RE = re.compile(r"[A-Za-z0-9._-]{1,180}\Z")
_ALLOWED_REDIRECT_HOSTS = {
    "api.github.com",
    "github.com",
    "objects.githubusercontent.com",
    "release-assets.githubusercontent.com",
}
_LOG_LOCK = threading.Lock()
_LOG_MAX_BYTES = 512 * 1024


class UpdateError(RuntimeError):
    """A public, input-free updater failure; details stay out of UI and logs."""


class UpdateCancelled(UpdateError):
    """A user-cancelled update download."""


class NoPublishedRelease(UpdateError):
    """GitHub has no published release for the updater to check yet."""


@dataclass(frozen=True)
class UpdateInfo:
    version: str
    tag: str
    mode: str
    asset_name: str
    asset_size: int
    sha256: str
    download_url: str


@dataclass(frozen=True)
class StartupHealthPlan:
    version: str
    mode: str
    marker_path: Path


def parse_version(value: str) -> tuple[int, int, int]:
    if not isinstance(value, str):
        raise UpdateError("invalid version")
    match = _VERSION_RE.fullmatch(value)
    if not match:
        raise UpdateError("invalid version")
    return tuple(int(part) for part in match.groups())  # type: ignore[return-value]


def detect_distribution_mode(
    *, executable: str | Path | None = None, frozen: bool | None = None,
    platform: str | None = None,
) -> str:
    """Return development, installed, portable or unsupported without guessing."""
    if frozen is None:
        frozen = bool(getattr(sys, "frozen", False))
    if not frozen:
        return "development"
    if platform is None:
        platform = sys.platform
    if platform != "win32":
        return "unsupported"
    try:
        exe = Path(executable if executable is not None else sys.executable).resolve()
    except (OSError, RuntimeError, ValueError):
        return "unsupported"
    if exe.stem.casefold().endswith("-portable"):
        return "portable"
    # PyInstaller's onedir bundle stores its runtime in _internal next to the
    # installed executable. The portable onefile build uses a temporary _MEI
    # extraction directory and is identified by its stable -Portable name.
    if (exe.parent / "_internal").is_dir():
        return "installed"
    return "unsupported"


def update_data_dir(data_dir: str | Path | None = None) -> Path:
    """A per-user update cache/log location, never the project or install dir."""
    if data_dir is not None:
        return Path(data_dir).expanduser().resolve()
    if sys.platform == "win32":
        root = Path(os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local"))
    elif sys.platform == "darwin":
        root = Path.home() / "Library" / "Application Support"
    else:
        root = Path(os.environ.get("XDG_DATA_HOME") or (Path.home() / ".local" / "share"))
    return root / "BOITIER" / "BOITIER VIDEO TOOL" / "updates"


def write_update_log(
    event: str, *, version: str = "", mode: str = "", percent: int | None = None,
    reason: str = "", data_dir: str | Path | None = None,
) -> None:
    """Append a bounded, plain-text event log; accept only fixed safe fields."""
    allowed_events = {
        "checking", "available", "downloading", "ready", "installing",
        "relaunch after update", "rollback", "idle",
    }
    if event not in allowed_events:
        return
    fields = [event]
    if version and _VERSION_RE.fullmatch(version):
        fields.append(f"version={version}")
    if mode in ("installed", "portable"):
        fields.append(f"mode={mode}")
    if percent is not None and event == "downloading":
        fields.append(f"percent={max(0, min(100, int(percent)))}")
    allowed_reasons = {
        "up-to-date", "deferred", "development-mode", "unsupported-platform",
        "check-failed", "no-published-release", "download-failed",
        "download-cancelled", "launch-failed",
        "startup-version-mismatch", "user-cancelled",
    }
    if reason in allowed_reasons:
        fields.append(f"reason={reason}")
    line = f"{datetime.now(timezone.utc).isoformat(timespec='seconds')} | {' '.join(fields)}\n"
    try:
        path = update_data_dir(data_dir) / "updates.log"
        path.parent.mkdir(parents=True, exist_ok=True)
        with _LOG_LOCK:
            if path.exists() and path.stat().st_size > _LOG_MAX_BYTES:
                rotated = path.with_name("updates.log.1")
                try:
                    rotated.unlink(missing_ok=True)
                    path.replace(rotated)
                except OSError:
                    pass
            with path.open("a", encoding="utf-8", newline="\n") as stream:
                stream.write(line)
                stream.flush()
    except OSError:
        # Logging must never prevent an update check, app launch or rollback.
        pass


def _safe_https_url(url: object, *, expected_path: str | None = None) -> str:
    if not isinstance(url, str) or len(url) > 2048:
        raise UpdateError("invalid asset URL")
    parsed = urlsplit(url)
    if parsed.scheme != "https" or parsed.hostname != "github.com" or parsed.username or parsed.password:
        raise UpdateError("invalid asset URL")
    if expected_path is not None and parsed.path != expected_path:
        raise UpdateError("invalid asset URL")
    if parsed.query or parsed.fragment:
        raise UpdateError("invalid asset URL")
    return url


def _read_response(
    url: str, max_bytes: int, *, opener: Callable = urlopen,
    cancelled: threading.Event | None = None,
) -> bytes:
    if cancelled is not None and cancelled.is_set():
        raise UpdateCancelled("update check cancelled")
    request = Request(
        url,
        headers={
            "Accept": "application/vnd.github+json, application/octet-stream",
            "User-Agent": "BOITIER-VIDEO-TOOL-updater",
            "X-GitHub-Api-Version": "2022-11-28",
        },
    )
    try:
        with opener(request, timeout=NETWORK_TIMEOUT_SECONDS) as response:
            final_url = response.geturl() if hasattr(response, "geturl") else url
            final_host = urlsplit(final_url).hostname
            if urlsplit(final_url).scheme != "https" or final_host not in _ALLOWED_REDIRECT_HOSTS:
                raise UpdateError("unexpected download host")
            status = getattr(response, "status", 200)
            if status is not None and int(status) >= 400:
                if url == LATEST_RELEASE_API and int(status) == 404:
                    raise NoPublishedRelease("no published release")
                raise UpdateError("HTTP response failed")
            payload = response.read(max_bytes + 1)
            if cancelled is not None and cancelled.is_set():
                raise UpdateCancelled("update check cancelled")
    except NoPublishedRelease:
        raise
    except HTTPError as exc:
        if url == LATEST_RELEASE_API and exc.code == 404:
            raise NoPublishedRelease("no published release") from exc
        raise UpdateError("HTTP response failed") from exc
    except UpdateError:
        raise
    except Exception as exc:
        raise UpdateError("network request failed") from exc
    if len(payload) > max_bytes:
        raise UpdateError("response too large")
    return payload


def _json_object(payload: bytes) -> dict:
    try:
        value = json.loads(payload.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise UpdateError("invalid JSON") from exc
    if not isinstance(value, dict):
        raise UpdateError("invalid JSON object")
    return value


def _release_asset(assets: object, name: str) -> dict:
    if not isinstance(assets, list):
        raise UpdateError("invalid release assets")
    matches = [asset for asset in assets if isinstance(asset, dict) and asset.get("name") == name]
    if len(matches) != 1:
        raise UpdateError("release asset missing or ambiguous")
    return matches[0]


def find_latest_update(
    current_version: str, mode: str, *, opener: Callable = urlopen,
    cancelled: threading.Event | None = None,
) -> UpdateInfo | None:
    """Read latest.json from GitHub's latest published release and validate it."""
    current = parse_version(current_version)
    if mode not in ("installed", "portable"):
        raise UpdateError("updates are not supported for this distribution")

    release = _json_object(_read_response(
        LATEST_RELEASE_API, MAX_RELEASE_RESPONSE_BYTES, opener=opener, cancelled=cancelled,
    ))
    tag = release.get("tag_name")
    if (release.get("draft") is not False or release.get("prerelease") is not False
            or not isinstance(tag, str) or not re.fullmatch(r"v[0-9]+\.[0-9]+\.[0-9]+", tag)):
        raise UpdateError("latest release metadata invalid")
    version = tag[1:]
    remote_version = parse_version(version)

    manifest_asset = _release_asset(release.get("assets"), MANIFEST_NAME)
    manifest_path = f"/{GITHUB_OWNER}/{GITHUB_REPOSITORY}/releases/download/{tag}/{MANIFEST_NAME}"
    manifest_url = _safe_https_url(manifest_asset.get("browser_download_url"), expected_path=manifest_path)
    manifest = _json_object(_read_response(
        manifest_url, MAX_MANIFEST_BYTES, opener=opener, cancelled=cancelled,
    ))
    if (type(manifest.get("schema")) is not int or manifest.get("schema") != MANIFEST_SCHEMA
            or manifest.get("version") != version or manifest.get("tag") != tag):
        raise UpdateError("release manifest does not match tag")

    manifest_assets = manifest.get("assets")
    if not isinstance(manifest_assets, dict):
        raise UpdateError("release manifest assets invalid")
    key = "windows-installed" if mode == "installed" else "windows-portable"
    entry = manifest_assets.get(key)
    if not isinstance(entry, dict):
        raise UpdateError("Windows update asset missing")
    suffix = "Setup.exe" if mode == "installed" else "Portable.exe"
    expected_name = f"boitier-video-tool-{version}-{suffix}"
    asset_name = entry.get("name")
    digest = entry.get("sha256")
    size = entry.get("size_bytes")
    if (asset_name != expected_name or not _ASSET_NAME_RE.fullmatch(str(asset_name))
            or not isinstance(digest, str) or not _HEX_SHA256_RE.fullmatch(digest)
            or type(size) is not int or size <= 0 or size > MAX_UPDATE_BYTES):
        raise UpdateError("Windows update asset metadata invalid")
    api_asset = _release_asset(release.get("assets"), expected_name)
    if type(api_asset.get("size")) is not int or api_asset["size"] != size:
        raise UpdateError("Windows update asset size mismatch")
    asset_path = (
        f"/{GITHUB_OWNER}/{GITHUB_REPOSITORY}/releases/download/"
        f"{tag}/{quote(expected_name, safe='._-')}"
    )
    download_url = _safe_https_url(api_asset.get("browser_download_url"), expected_path=asset_path)
    if remote_version <= current:
        return None
    return UpdateInfo(
        version=version,
        tag=tag,
        mode=mode,
        asset_name=expected_name,
        asset_size=size,
        sha256=digest,
        download_url=download_url,
    )


def download_update_asset(
    info: UpdateInfo, data_dir: str | Path | None = None, *,
    opener: Callable = urlopen, cancelled: threading.Event | None = None,
    progress_callback: Callable[[int], None] | None = None,
) -> Path:
    """Download one release asset, enforce its size/SHA-256 and atomically cache it."""
    if info.mode not in ("installed", "portable"):
        raise UpdateError("unsupported update mode")
    parse_version(info.version)
    if info.tag != f"v{info.version}":
        raise UpdateError("invalid update tag")
    suffix = "Setup.exe" if info.mode == "installed" else "Portable.exe"
    if info.asset_name != f"boitier-video-tool-{info.version}-{suffix}":
        raise UpdateError("invalid update asset name")
    if not _ASSET_NAME_RE.fullmatch(info.asset_name) or not _HEX_SHA256_RE.fullmatch(info.sha256):
        raise UpdateError("invalid update asset metadata")
    if not 0 < info.asset_size <= MAX_UPDATE_BYTES:
        raise UpdateError("invalid update asset size")
    expected_path = (
        f"/{GITHUB_OWNER}/{GITHUB_REPOSITORY}/releases/download/"
        f"{info.tag}/{quote(info.asset_name, safe='._-')}"
    )
    url = _safe_https_url(info.download_url, expected_path=expected_path)
    directory = update_data_dir(data_dir)
    directory.mkdir(parents=True, exist_ok=True)
    destination = directory / info.asset_name
    if destination.is_file():
        try:
            if destination.stat().st_size == info.asset_size and _sha256_file(destination) == info.sha256:
                if progress_callback:
                    progress_callback(100)
                return destination
        except OSError:
            pass
        destination.unlink(missing_ok=True)

    request = Request(
        url,
        headers={
            "Accept": "application/octet-stream",
            "User-Agent": "BOITIER-VIDEO-TOOL-updater",
        },
    )
    part = directory / (
        f".{info.asset_name}.{os.getpid()}.{threading.get_ident()}.part"
    )
    digest = hashlib.sha256()
    received = 0
    reported = -1
    try:
        with opener(request, timeout=NETWORK_TIMEOUT_SECONDS) as response:
            final_url = response.geturl() if hasattr(response, "geturl") else url
            final_host = urlsplit(final_url).hostname
            if urlsplit(final_url).scheme != "https" or final_host not in _ALLOWED_REDIRECT_HOSTS:
                raise UpdateError("unexpected download host")
            status = getattr(response, "status", 200)
            if status is not None and int(status) >= 400:
                raise UpdateError("HTTP response failed")
            content_length = response.headers.get("Content-Length") if hasattr(response, "headers") else None
            if content_length:
                try:
                    if int(content_length) != info.asset_size:
                        raise UpdateError("download size mismatch")
                except ValueError as exc:
                    raise UpdateError("invalid content length") from exc
            with part.open("wb") as output:
                while True:
                    if cancelled is not None and cancelled.is_set():
                        raise UpdateCancelled("download cancelled")
                    chunk = response.read(128 * 1024)
                    if not chunk:
                        break
                    received += len(chunk)
                    if received > info.asset_size or received > MAX_UPDATE_BYTES:
                        raise UpdateError("download exceeds expected size")
                    digest.update(chunk)
                    output.write(chunk)
                    # Reserve 99% for post-transfer verification and 100%
                    # for the verified, atomically installed file below.
                    # Reporting 100 on a network chunk made the UI appear
                    # complete while flush/fsync/hash/rename still ran.
                    percent = min(98, int(received * 100 / info.asset_size))
                    if percent != reported and progress_callback:
                        reported = percent
                        progress_callback(percent)
                output.flush()
                os.fsync(output.fileno())
        if received != info.asset_size or digest.hexdigest() != info.sha256:
            raise UpdateError("download integrity check failed")
        if progress_callback:
            # At this point the network response has closed, fsync completed,
            # and the size/hash passed; 99% is reserved for atomic installation.
            progress_callback(99)
        os.replace(part, destination)
        if progress_callback and reported < 100:
            progress_callback(100)
        return destination
    except UpdateCancelled:
        part.unlink(missing_ok=True)
        raise
    except UpdateError:
        part.unlink(missing_ok=True)
        raise
    except Exception as exc:
        part.unlink(missing_ok=True)
        raise UpdateError("network request failed") from exc


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def can_write_directory(path: str | Path) -> bool:
    """Test write access without changing existing app/user files."""
    directory = Path(path)
    probe: Path | None = None
    try:
        directory = directory.resolve()
        directory.mkdir(parents=True, exist_ok=True)
        fd, name = tempfile.mkstemp(prefix=".boitier-update-check-", dir=directory)
        os.close(fd)
        probe = Path(name)
        probe.unlink()
        return True
    except (OSError, RuntimeError, ValueError):
        if probe is not None:
            probe.unlink(missing_ok=True)
        return False


def prepare_pending_update(
    info: UpdateInfo, *, data_dir: str | Path | None = None, backup_path: str | Path | None = None,
) -> tuple[Path, Path]:
    """Create the per-user hand-off marker consumed by the new app/helper."""
    directory = update_data_dir(data_dir)
    directory.mkdir(parents=True, exist_ok=True)
    health = directory / "startup-health.ok"
    pending = directory / "pending-update.json"
    health.unlink(missing_ok=True)
    record = {
        "schema": MANIFEST_SCHEMA,
        "version": info.version,
        "mode": info.mode,
        "health_marker": str(health),
        "created_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    if backup_path is not None:
        record["backup_path"] = str(Path(backup_path).resolve())
    temporary = directory / "pending-update.json.tmp"
    serialized_record = json.JSONEncoder(ensure_ascii=False).encode(record)
    temporary.write_text(serialized_record, encoding="utf-8")
    os.replace(temporary, pending)
    return health, pending


def _under_directory(path: Path, directory: Path) -> bool:
    try:
        return path.resolve().is_relative_to(directory.resolve())
    except (OSError, RuntimeError, ValueError):
        return False


def startup_health_plan(
    current_version: str, mode: str, *, data_dir: str | Path | None = None,
) -> StartupHealthPlan | None:
    """Return a marker to write only after the new UI survives its startup window."""
    if mode not in ("installed", "portable"):
        return None
    directory = update_data_dir(data_dir)
    pending = directory / "pending-update.json"
    try:
        record = json.loads(pending.read_text(encoding="utf-8"))
        if (not isinstance(record, dict) or type(record.get("schema")) is not int
                or record.get("schema") != MANIFEST_SCHEMA
                or record.get("mode") != mode or not isinstance(record.get("version"), str)):
            pending.unlink(missing_ok=True)
            return None
        expected_version = record["version"]
        parse_version(expected_version)
        marker = Path(record.get("health_marker", ""))
        if not _under_directory(marker, directory):
            pending.unlink(missing_ok=True)
            return None
        if marker.exists():
            # A previous instance has already survived the health window; the
            # helper may have exited unexpectedly before its final cleanup.
            if current_version == expected_version:
                write_update_log("relaunch after update", version=current_version, mode=mode, data_dir=data_dir)
                pending.unlink(missing_ok=True)
                marker.unlink(missing_ok=True)
                if mode == "portable":
                    old_exe = Path(sys.executable).with_name(Path(sys.executable).name + ".old")
                    old_exe.unlink(missing_ok=True)
            return None
        if current_version != expected_version:
            write_update_log(
                "rollback", version=expected_version, mode=mode,
                reason="startup-version-mismatch", data_dir=data_dir,
            )
            pending.unlink(missing_ok=True)
            return None
        return StartupHealthPlan(expected_version, mode, marker)
    except (OSError, ValueError, TypeError, json.JSONDecodeError, UpdateError):
        return None


def complete_startup_health_plan(
    plan: StartupHealthPlan, *, data_dir: str | Path | None = None,
) -> bool:
    """Acknowledge a stable update restart; the helper owns backup cleanup."""
    directory = update_data_dir(data_dir)
    if not _under_directory(plan.marker_path, directory):
        return False
    try:
        temporary = plan.marker_path.with_suffix(".tmp")
        temporary.write_text("ok\n", encoding="ascii")
        os.replace(temporary, plan.marker_path)
    except OSError:
        return False
    write_update_log("relaunch after update", version=plan.version, mode=plan.mode, data_dir=data_dir)
    return True


_WINDOWS_UPDATE_HELPER = r'''param(
    [Parameter(Mandatory=$true)][ValidateSet('installed','portable')][string]$Mode,
    [Parameter(Mandatory=$true)][string]$PackagePath,
    [Parameter(Mandatory=$true)][string]$TargetPath,
    [Parameter(Mandatory=$true)][string]$AppDir,
    [Parameter(Mandatory=$true)][string]$BackupPath,
    [Parameter(Mandatory=$true)][string]$ExpectedSha256,
    [Parameter(Mandatory=$true)][string]$Version,
    [Parameter(Mandatory=$true)][string]$HealthPath,
    [Parameter(Mandatory=$true)][string]$PendingPath,
    [Parameter(Mandatory=$true)][string]$LogPath,
    [Parameter(Mandatory=$true)][int]$ParentPid
)
$ErrorActionPreference = 'Stop'

function Write-UpdateLog([string]$Event) {
    try {
        $dir = Split-Path -Parent $LogPath
        if (-not (Test-Path -LiteralPath $dir)) { New-Item -ItemType Directory -Path $dir -Force | Out-Null }
        if ((Test-Path -LiteralPath $LogPath -PathType Leaf) -and ((Get-Item -LiteralPath $LogPath).Length -gt 524288)) {
            $rotated = $LogPath + '.1'
            Remove-Item -LiteralPath $rotated -Force -ErrorAction SilentlyContinue
            Move-Item -LiteralPath $LogPath -Destination $rotated -Force
        }
        $line = [DateTime]::UtcNow.ToString('o') + ' | ' + $Event + [Environment]::NewLine
        [System.IO.File]::AppendAllText($LogPath, $line, (New-Object System.Text.UTF8Encoding($false)))
    } catch { }
}

function Show-UpdateError([string]$Message) {
    try {
        Add-Type -AssemblyName System.Windows.Forms
        [System.Windows.Forms.MessageBox]::Show(
            $Message, 'Mise à jour Boitier Video Tool',
            [System.Windows.Forms.MessageBoxButtons]::OK,
            [System.Windows.Forms.MessageBoxIcon]::Warning
        ) | Out-Null
    } catch { }
}

function Wait-ForParentExit {
    for ($i = 0; $i -lt 360; $i++) {
        if (-not (Get-Process -Id $ParentPid -ErrorAction SilentlyContinue)) { return $true }
        Start-Sleep -Milliseconds 500
    }
    return $false
}

function Restore-InstalledProgram {
    if (-not (Test-Path -LiteralPath $BackupPath -PathType Container)) { return $false }
    if (Test-Path -LiteralPath $AppDir) { Remove-Item -LiteralPath $AppDir -Recurse -Force }
    New-Item -ItemType Directory -Path $AppDir -Force | Out-Null
    Get-ChildItem -LiteralPath $BackupPath -Force | ForEach-Object {
        Copy-Item -LiteralPath $_.FullName -Destination $AppDir -Recurse -Force
    }
    Remove-Item -LiteralPath $BackupPath -Recurse -Force
    return (Test-Path -LiteralPath $TargetPath -PathType Leaf)
}

function Start-RestoredProgram {
    if (Test-Path -LiteralPath $PendingPath) { Remove-Item -LiteralPath $PendingPath -Force }
    if (Test-Path -LiteralPath $HealthPath) { Remove-Item -LiteralPath $HealthPath -Force }
    if (Test-Path -LiteralPath $TargetPath -PathType Leaf) {
        try { Start-Process -FilePath $TargetPath | Out-Null } catch { }
    }
}

function Wait-ForHealthyStartup([System.Diagnostics.Process]$Process) {
    $deadline = [DateTime]::UtcNow.AddSeconds(90)
    while ([DateTime]::UtcNow -lt $deadline) {
        if (Test-Path -LiteralPath $HealthPath -PathType Leaf) { return $true }
        try { $Process.Refresh(); if ($Process.HasExited) { return $false } } catch { return $false }
        Start-Sleep -Milliseconds 500
    }
    return $false
}

function Rollback-Update([string]$Reason) {
    try {
        if ($Mode -eq 'portable') {
            if (Test-Path -LiteralPath $TargetPath -PathType Leaf) { Remove-Item -LiteralPath $TargetPath -Force }
            if (Test-Path -LiteralPath $BackupPath -PathType Leaf) { Move-Item -LiteralPath $BackupPath -Destination $TargetPath -Force }
        } else {
            [void](Restore-InstalledProgram)
        }
    } catch { }
    Write-UpdateLog ("rollback mode=" + $Mode + " version=" + $Version)
    Start-RestoredProgram
    Show-UpdateError 'Le démarrage de la nouvelle version a échoué. L’ancienne version a été restaurée.'
}

try {
    if ($ExpectedSha256 -notmatch '^[0-9a-f]{64}$' -or $Version -notmatch '^[0-9]+\.[0-9]+\.[0-9]+$') {
        throw 'invalid metadata'
    }
    if (-not (Wait-ForParentExit)) { throw 'application did not close' }
    if (-not (Test-Path -LiteralPath $PackagePath -PathType Leaf)) { throw 'package missing' }
    $actual = (Get-FileHash -LiteralPath $PackagePath -Algorithm SHA256).Hash.ToLowerInvariant()
    if ($actual -ne $ExpectedSha256) { throw 'package checksum mismatch' }
    if (Test-Path -LiteralPath $HealthPath) { Remove-Item -LiteralPath $HealthPath -Force }

    if ($Mode -eq 'portable') {
        if (-not (Test-Path -LiteralPath $TargetPath -PathType Leaf)) { throw 'portable target missing' }
        if (Test-Path -LiteralPath $BackupPath) { throw 'previous portable backup still exists' }
        $staging = $TargetPath + '.new'
        if (Test-Path -LiteralPath $staging) { Remove-Item -LiteralPath $staging -Force }
        Copy-Item -LiteralPath $PackagePath -Destination $staging -Force
        $stagedHash = (Get-FileHash -LiteralPath $staging -Algorithm SHA256).Hash.ToLowerInvariant()
        if ($stagedHash -ne $ExpectedSha256) { throw 'staged package checksum mismatch' }
        Move-Item -LiteralPath $TargetPath -Destination $BackupPath
        try {
            Move-Item -LiteralPath $staging -Destination $TargetPath
        } catch {
            Move-Item -LiteralPath $BackupPath -Destination $TargetPath -Force
            throw
        }
        Write-UpdateLog ("installing mode=portable version=" + $Version)
        $app = Start-Process -FilePath $TargetPath -PassThru
        if (Wait-ForHealthyStartup $app) {
            Write-UpdateLog ("relaunch after update version=" + $Version + " mode=portable")
            Remove-Item -LiteralPath $BackupPath -Force
            Remove-Item -LiteralPath $PendingPath -Force -ErrorAction SilentlyContinue
            Remove-Item -LiteralPath $HealthPath -Force -ErrorAction SilentlyContinue
            Remove-Item -LiteralPath $PackagePath -Force -ErrorAction SilentlyContinue
            Write-UpdateLog 'idle'
            exit 0
        }
        try { $app.Refresh(); if (-not $app.HasExited) { Stop-Process -Id $app.Id -Force } } catch { }
        Rollback-Update 'portable startup failed'
        exit 1
    }

    if (-not (Test-Path -LiteralPath $TargetPath -PathType Leaf)) { throw 'installed target missing' }
    if (Test-Path -LiteralPath $BackupPath) { Remove-Item -LiteralPath $BackupPath -Recurse -Force }
    New-Item -ItemType Directory -Path $BackupPath -Force | Out-Null
    Get-ChildItem -LiteralPath $AppDir -Force | ForEach-Object {
        Copy-Item -LiteralPath $_.FullName -Destination $BackupPath -Recurse -Force
    }
    if (-not (Test-Path -LiteralPath (Join-Path $BackupPath (Split-Path -Leaf $TargetPath)) -PathType Leaf)) {
        throw 'installed backup incomplete'
    }
    Write-UpdateLog ("installing mode=installed version=" + $Version)
    $installer = Start-Process -FilePath $PackagePath -ArgumentList @('/BOITIERAUTOUPDATE=1') -Wait -PassThru
    if ($installer.ExitCode -ne 0) { throw 'installer failed or was cancelled' }
    $versionFile = $HealthPath + '.version'
    if (Test-Path -LiteralPath $versionFile) { Remove-Item -LiteralPath $versionFile -Force }
    $env:BOITIER_VERSION_FILE = $versionFile
    try {
        $versionProcess = Start-Process -FilePath $TargetPath -ArgumentList @('--version') -Wait -PassThru
        $versionExit = $versionProcess.ExitCode
    } finally {
        Remove-Item Env:BOITIER_VERSION_FILE -ErrorAction SilentlyContinue
    }
    $installedVersion = ''
    if (Test-Path -LiteralPath $versionFile -PathType Leaf) {
        $installedVersion = (Get-Content -LiteralPath $versionFile -Raw).Trim()
        Remove-Item -LiteralPath $versionFile -Force
    }
    if ($versionExit -ne 0 -or $installedVersion -ne $Version) {
        Rollback-Update 'installer did not install expected version'
        exit 1
    }
    $app = Start-Process -FilePath $TargetPath -PassThru
    if (Wait-ForHealthyStartup $app) {
        Write-UpdateLog ("relaunch after update version=" + $Version + " mode=installed")
        Remove-Item -LiteralPath $BackupPath -Recurse -Force -ErrorAction SilentlyContinue
        Remove-Item -LiteralPath $PendingPath -Force -ErrorAction SilentlyContinue
        Remove-Item -LiteralPath $HealthPath -Force -ErrorAction SilentlyContinue
        Remove-Item -LiteralPath $PackagePath -Force -ErrorAction SilentlyContinue
        Write-UpdateLog 'idle'
        exit 0
    }
    try { $app.Refresh(); if (-not $app.HasExited) { Stop-Process -Id $app.Id -Force } } catch { }
    Rollback-Update 'installed startup failed'
    exit 1
} catch {
    if ($Mode -eq 'installed' -and (Test-Path -LiteralPath $BackupPath -PathType Container)) {
        try { [void](Restore-InstalledProgram) } catch { }
    } elseif ($Mode -eq 'portable' -and (Test-Path -LiteralPath $BackupPath -PathType Leaf)) {
        try {
            if (Test-Path -LiteralPath $TargetPath) { Remove-Item -LiteralPath $TargetPath -Force }
            Move-Item -LiteralPath $BackupPath -Destination $TargetPath -Force
        } catch { }
    }
    Write-UpdateLog ("idle reason=launch-failed mode=" + $Mode + " version=" + $Version)
    Start-RestoredProgram
    Show-UpdateError 'La mise à jour n’a pas pu être appliquée. L’ancienne version reste disponible.'
    exit 1
}
'''


def _quote_args(args: list[str]) -> str:
    return subprocess.list2cmdline(args)


def launch_windows_update_helper(
    info: UpdateInfo, package_path: str | Path, executable: str | Path,
    *, data_dir: str | Path | None = None, parent_pid: int | None = None,
    elevate: bool = False,
) -> Path:
    """Hand the verified installer/EXE to an out-of-process transactional helper."""
    if sys.platform != "win32":
        raise UpdateError("Windows updates are only available on Windows")
    if info.mode not in ("installed", "portable"):
        raise UpdateError("unsupported update mode")
    try:
        package = Path(package_path).resolve()
        target = Path(executable).resolve()
    except (OSError, RuntimeError, ValueError) as exc:
        raise UpdateError("update paths are invalid") from exc
    if not package.is_file():
        raise UpdateError("update package verification failed")
    app_dir = target.parent
    if info.mode == "portable" and not can_write_directory(app_dir):
        raise UpdateError("portable application directory is not writable")
    backup = (Path(str(app_dir) + ".update-old") if info.mode == "installed"
              else Path(str(target) + ".old"))
    located_powershell = shutil.which("powershell.exe")
    powershell = located_powershell or str(
        Path(os.environ.get("WINDIR", r"C:\Windows"))
        / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
    )
    if located_powershell is None and not Path(powershell).is_file():
        raise UpdateError("PowerShell is unavailable")

    try:
        directory = update_data_dir(data_dir)
        directory.mkdir(parents=True, exist_ok=True)
        health, pending = prepare_pending_update(info, data_dir=directory, backup_path=backup)
    except (OSError, RuntimeError, ValueError) as exc:
        raise UpdateError("update helper could not be prepared") from exc
    script = directory / "apply-update.ps1"
    log_path = directory / "updates.log"
    args = [
        "-NoProfile", "-WindowStyle", "Hidden", "-ExecutionPolicy", "Bypass",
        "-File", str(script), "-Mode", info.mode,
        "-PackagePath", str(package), "-TargetPath", str(target),
        "-AppDir", str(app_dir), "-BackupPath", str(backup),
        "-ExpectedSha256", info.sha256, "-Version", info.version,
        "-HealthPath", str(health), "-PendingPath", str(pending),
        "-LogPath", str(log_path), "-ParentPid", str(parent_pid or os.getpid()),
    ]
    try:
        script.write_text(_WINDOWS_UPDATE_HELPER, encoding="utf-8-sig")
        write_update_log("installing", version=info.version, mode=info.mode, data_dir=directory)
        if elevate:
            import ctypes

            result = ctypes.windll.shell32.ShellExecuteW(
                None, "runas", powershell, _quote_args(args), None, 0,
            )
            if int(result) <= 32:
                raise UpdateError("elevated helper was not started")
        else:
            subprocess.Popen(
                [powershell, *args],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                close_fds=True,
            )
    except UpdateError:
        pending.unlink(missing_ok=True)
        health.unlink(missing_ok=True)
        raise
    except (OSError, ValueError, TypeError) as exc:
        pending.unlink(missing_ok=True)
        health.unlink(missing_ok=True)
        raise UpdateError("update helper could not be started") from exc
    return pending


def _start_daemon_operation(events: queue.Queue, operation: Callable[[], object]) -> None:
    """Run blocking network I/O outside Qt so a closing window never strands QThread."""
    def run() -> None:
        try:
            events.put(("result", operation()))
        except NoPublishedRelease:
            events.put(("no-release", None))
        except UpdateCancelled:
            events.put(("cancelled", None))
        except Exception:
            # No exception text reaches the UI or logs; it could contain a URL,
            # response body or other data that should not be persisted.
            events.put(("error", None))

    threading.Thread(
        target=run, name="boitier-update-network", daemon=True,
    ).start()


class UpdateCheckWorker(QObject):
    available = Signal(object)
    upToDate = Signal()
    noPublishedRelease = Signal()
    failed = Signal()
    finished = Signal()

    def __init__(self, current_version: str, mode: str, *, data_dir: str | Path | None = None) -> None:
        super().__init__()
        self._current_version = current_version
        self._mode = mode
        self._data_dir = data_dir
        self._cancelled = threading.Event()

    @Slot()
    def run(self) -> None:
        current_version = self._current_version
        mode = self._mode
        data_dir = self._data_dir
        cancelled = self._cancelled
        write_update_log("checking", mode=mode, data_dir=data_dir)
        try:
            events: queue.Queue = queue.Queue()
            _start_daemon_operation(
                events,
                lambda: find_latest_update(
                    current_version, mode, cancelled=cancelled,
                ),
            )
            while True:
                if cancelled.is_set():
                    write_update_log("idle", reason="user-cancelled", mode=mode, data_dir=data_dir)
                    return
                try:
                    outcome, info = events.get(timeout=0.025)
                except queue.Empty:
                    continue
                if cancelled.is_set() or outcome == "cancelled":
                    write_update_log("idle", reason="user-cancelled", mode=mode, data_dir=data_dir)
                elif outcome == "no-release":
                    write_update_log(
                        "idle", reason="no-published-release", mode=mode, data_dir=data_dir,
                    )
                    self.noPublishedRelease.emit()
                elif outcome == "error":
                    write_update_log("idle", reason="check-failed", mode=mode, data_dir=data_dir)
                    self.failed.emit()
                elif info is None:
                    write_update_log(
                        "idle", version=current_version, mode=mode,
                        reason="up-to-date", data_dir=data_dir,
                    )
                    self.upToDate.emit()
                else:
                    write_update_log("available", version=info.version, mode=mode, data_dir=data_dir)
                    self.available.emit(info)
                return
        except Exception:
            write_update_log("idle", reason="check-failed", mode=mode, data_dir=data_dir)
            self.failed.emit()
        finally:
            self.finished.emit()

    def cancel(self) -> None:
        self._cancelled.set()


class UpdateDownloadWorker(QObject):
    progress = Signal(int)
    downloaded = Signal(str)
    failed = Signal()
    cancelled = Signal()
    finished = Signal()

    def __init__(
        self, info: UpdateInfo, *, data_dir: str | Path | None = None,
    ) -> None:
        super().__init__()
        self._info = info
        self._data_dir = data_dir
        self._cancelled = threading.Event()

    @Slot()
    def run(self) -> None:
        info = self._info
        data_dir = self._data_dir
        cancelled = self._cancelled
        last_logged = -5
        write_update_log(
            "downloading", version=info.version, mode=info.mode,
            percent=0, data_dir=data_dir,
        )
        events: queue.Queue = queue.Queue()

        def download() -> Path:
            return download_update_asset(
                info, data_dir, cancelled=cancelled,
                progress_callback=lambda percent: events.put(("progress", percent)),
            )

        try:
            _start_daemon_operation(events, download)
            while True:
                if cancelled.is_set():
                    write_update_log(
                        "idle", reason="download-cancelled", mode=info.mode, data_dir=data_dir,
                    )
                    self.cancelled.emit()
                    return
                try:
                    outcome, value = events.get(timeout=0.025)
                except queue.Empty:
                    continue
                if outcome == "progress":
                    percent = int(value)
                    if percent < 100:
                        self.progress.emit(percent)
                    if percent < 100 and (percent >= 99 or percent - last_logged >= 5):
                        last_logged = percent
                        write_update_log(
                            "downloading", version=info.version, mode=info.mode,
                            percent=percent, data_dir=data_dir,
                        )
                    continue
                if cancelled.is_set() or outcome == "cancelled":
                    write_update_log(
                        "idle", reason="download-cancelled", mode=info.mode, data_dir=data_dir,
                    )
                    self.cancelled.emit()
                elif outcome == "error":
                    write_update_log(
                        "idle", reason="download-failed", mode=info.mode, data_dir=data_dir,
                    )
                    self.failed.emit()
                else:
                    # The file worker has returned only after verification,
                    # fsync and atomic replacement. Keep 100% until this
                    # result is consumed and the ready state is recorded.
                    write_update_log(
                        "downloading", version=info.version, mode=info.mode,
                        percent=100, data_dir=data_dir,
                    )
                    write_update_log(
                        "ready", version=info.version, mode=info.mode, data_dir=data_dir,
                    )
                    self.progress.emit(100)
                    self.downloaded.emit(str(value))
                return
        except Exception:
            write_update_log(
                "idle", reason="download-failed", mode=info.mode, data_dir=data_dir,
            )
            self.failed.emit()
        finally:
            self.finished.emit()

    def cancel(self) -> None:
        self._cancelled.set()

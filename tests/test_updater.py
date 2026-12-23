from __future__ import annotations

import hashlib
import io
import json
import threading
from pathlib import Path
from urllib.error import HTTPError

import pytest

from cove_video_editor import __version__, updater


class _Response(io.BytesIO):
    status = 200

    def __init__(self, payload: bytes, url: str, headers: dict[str, str] | None = None):
        super().__init__(payload)
        self._url = url
        self.headers = headers or {}

    def geturl(self) -> str:
        return self._url

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        self.close()


def _release_fixture(version: str = "2.7.0", mode: str = "installed"):
    tag = "v" + version
    suffix = "Setup.exe" if mode == "installed" else "Portable.exe"
    name = f"boitier-video-tool-{version}-{suffix}"
    payload = b"test release asset"
    digest = hashlib.sha256(payload).hexdigest()
    path = f"/{updater.GITHUB_OWNER}/{updater.GITHUB_REPOSITORY}/releases/download/{tag}"
    manifest = {
        "schema": 1,
        "version": version,
        "tag": tag,
        "assets": {
            "windows-installed": {
                "name": f"boitier-video-tool-{version}-Setup.exe",
                "size_bytes": len(payload),
                "sha256": digest,
            },
            "windows-portable": {
                "name": f"boitier-video-tool-{version}-Portable.exe",
                "size_bytes": len(payload),
                "sha256": digest,
            },
        },
    }
    manifest_url = f"https://github.com{path}/latest.json"
    asset_url = f"https://github.com{path}/{name}"
    release = {
        "tag_name": tag,
        "draft": False,
        "prerelease": False,
        "assets": [
            {"name": "latest.json", "browser_download_url": manifest_url},
            {"name": name, "size": len(payload), "browser_download_url": asset_url},
        ],
    }
    responses = {
        updater.LATEST_RELEASE_API: json.dumps(release).encode(),
        manifest_url: json.dumps(manifest).encode(),
        asset_url: payload,
    }
    return release, manifest, responses, payload, name, asset_url


def _opener_for(responses: dict[str, bytes]):
    def opener(request, timeout=None):
        url = request.full_url
        if url not in responses:
            raise AssertionError(f"Unexpected URL: {url}")
        payload = responses[url]
        headers = {"Content-Length": str(len(payload))}
        return _Response(payload, url, headers)
    return opener


@pytest.mark.parametrize(("mode", "expected"), [
    ("installed", "installed"), ("portable", "portable"),
])
def test_detects_only_known_frozen_windows_layouts(tmp_path, mode, expected):
    exe_dir = tmp_path / "app"
    exe_dir.mkdir()
    exe = exe_dir / ("boitier-video-tool-portable.exe" if mode == "portable" else "boitier-video-tool.exe")
    exe.touch()
    if mode == "installed":
        (exe_dir / "_internal").mkdir()

    assert updater.detect_distribution_mode(executable=exe, frozen=True, platform="win32") == expected
    assert updater.detect_distribution_mode(executable=exe, frozen=False, platform="win32") == "development"
    assert updater.detect_distribution_mode(executable=exe, frozen=True, platform="linux") == "unsupported"


def test_unknown_frozen_layout_is_not_guessed(tmp_path):
    exe = tmp_path / "renamed.exe"
    exe.touch()
    assert updater.detect_distribution_mode(executable=exe, frozen=True, platform="win32") == "unsupported"


def test_windowed_version_action_writes_only_to_the_update_data_folder(tmp_path, monkeypatch):
    if updater.sys.platform == "win32":
        monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    else:
        monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))
    report = updater.update_data_dir() / "startup-health.ok.version"
    monkeypatch.setenv("BOITIER_VERSION_FILE", str(report))
    from cove_video_editor.__main__ import _parse_startup_args

    with pytest.raises(SystemExit) as exit_info:
        _parse_startup_args(["boitier-video-tool", "--version"])

    assert exit_info.value.code == 0
    assert report.read_text(encoding="ascii") == f"{__version__}\n"


def test_version_action_rejects_a_report_path_outside_update_data(tmp_path, monkeypatch):
    if updater.sys.platform == "win32":
        monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    else:
        monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))
    outside = tmp_path / "version.txt"
    monkeypatch.setenv("BOITIER_VERSION_FILE", str(outside))
    from cove_video_editor.__main__ import _parse_startup_args

    with pytest.raises(SystemExit) as exit_info:
        _parse_startup_args(["boitier-video-tool", "--version"])

    assert exit_info.value.code == 1
    assert not outside.exists()


@pytest.mark.parametrize("mode", ["installed", "portable"])
def test_latest_published_manifest_selects_the_correct_windows_asset(mode):
    _release, _manifest, responses, _payload, name, _url = _release_fixture(mode=mode)
    info = updater.find_latest_update(__version__, mode, opener=_opener_for(responses))

    assert info is not None
    assert info.mode == mode
    assert info.version == "2.7.0"
    assert info.tag == "v2.7.0"
    assert info.asset_name == name
    assert info.asset_size == len(b"test release asset")
    assert info.sha256 == hashlib.sha256(b"test release asset").hexdigest()


def test_current_or_newer_version_does_not_offer_update():
    _release, _manifest, responses, *_ = _release_fixture()
    assert updater.find_latest_update("2.7.0", "installed", opener=_opener_for(responses)) is None
    assert updater.find_latest_update("2.8.0", "installed", opener=_opener_for(responses)) is None


def test_manifest_is_required_and_bound_to_release_tag():
    release, _manifest, responses, *_ = _release_fixture()
    release["assets"] = [asset for asset in release["assets"] if asset["name"] != "latest.json"]
    broken = {updater.LATEST_RELEASE_API: json.dumps(release).encode()}
    with pytest.raises(updater.UpdateError):
        updater.find_latest_update(__version__, "installed", opener=_opener_for(broken))

    release, manifest, responses, *_ = _release_fixture()
    manifest["version"] = "2.6.1"
    manifest_url = release["assets"][0]["browser_download_url"]
    responses[manifest_url] = json.dumps(manifest).encode()
    with pytest.raises(updater.UpdateError, match="does not match tag"):
        updater.find_latest_update(__version__, "installed", opener=_opener_for(responses))


def test_missing_latest_release_is_distinct_from_a_network_failure():
    def not_found(request, timeout=None):
        raise HTTPError(request.full_url, 404, "Not Found", None, None)

    with pytest.raises(updater.NoPublishedRelease):
        updater.find_latest_update(__version__, "portable", opener=not_found)


def test_check_worker_logs_no_release_without_reporting_network_failure(tmp_path, monkeypatch):
    def no_release(*_args, **_kwargs):
        raise updater.NoPublishedRelease("no published release")

    monkeypatch.setattr(updater, "find_latest_update", no_release)
    worker = updater.UpdateCheckWorker(__version__, "portable", data_dir=tmp_path)
    worker.run()

    text = (tmp_path / "updates.log").read_text(encoding="utf-8")
    assert "reason=no-published-release" in text
    assert "reason=check-failed" not in text


def test_draft_or_prerelease_is_never_selected():
    release, _manifest, responses, *_ = _release_fixture()
    release["draft"] = True
    responses[updater.LATEST_RELEASE_API] = json.dumps(release).encode()
    with pytest.raises(updater.UpdateError):
        updater.find_latest_update(__version__, "installed", opener=_opener_for(responses))

    release["draft"] = False
    release["prerelease"] = True
    responses[updater.LATEST_RELEASE_API] = json.dumps(release).encode()
    with pytest.raises(updater.UpdateError):
        updater.find_latest_update(__version__, "installed", opener=_opener_for(responses))


def test_download_stream_verifies_hash_and_reports_progress(tmp_path):
    _release, _manifest, responses, payload, name, url = _release_fixture(mode="portable")
    info = updater.find_latest_update(__version__, "portable", opener=_opener_for(responses))
    assert info is not None
    percents: list[int] = []

    def record_progress(percent: int) -> None:
        percents.append(percent)
        if percent == 100:
            assert (tmp_path / name).is_file()
            assert not list(tmp_path.glob("*.part"))

    result = updater.download_update_asset(
        info, tmp_path, opener=_opener_for({url: payload}),
        progress_callback=record_progress,
    )

    assert result == tmp_path / name
    assert result.read_bytes() == payload
    assert percents[-2:] == [99, 100]
    assert 100 not in percents[:-1], (
        "100% is emitted only after integrity verification and atomic rename"
    )
    assert not list(tmp_path.glob("*.part"))


def test_download_rejects_bad_sha_and_removes_partial_file(tmp_path):
    _release, _manifest, responses, payload, _name, url = _release_fixture()
    info = updater.find_latest_update(__version__, "installed", opener=_opener_for(responses))
    assert info is not None
    bad = updater.UpdateInfo(**{**info.__dict__, "sha256": "0" * 64})
    percents: list[int] = []

    with pytest.raises(updater.UpdateError, match="integrity"):
        updater.download_update_asset(
            bad, tmp_path, opener=_opener_for({url: payload}),
            progress_callback=percents.append,
        )

    assert 100 not in percents
    assert not list(tmp_path.glob("*.part"))
    assert not (tmp_path / info.asset_name).exists()


def test_update_worker_emits_100_only_after_the_ready_state(tmp_path, monkeypatch):
    package = tmp_path / "update.exe"
    download_url = (
        "https://github.com/Boitier13/BOITIER-VIDEO-TOOL/releases/download/"
        "v2.7.0/boitier-video-tool-2.7.0-Portable.exe"
    )
    info = updater.UpdateInfo(
        "2.7.0", "v2.7.0", "portable", "boitier-video-tool-2.7.0-Portable.exe",
        1, "a" * 64, download_url,
    )
    events: list[tuple[str, object]] = []

    def fake_download(_info, _data_dir, *, cancelled, progress_callback):
        progress_callback(98)
        progress_callback(99)
        progress_callback(100)
        return package

    def record_log(event, **_fields):
        events.append(("log", event))

    monkeypatch.setattr(updater, "download_update_asset", fake_download)
    monkeypatch.setattr(updater, "write_update_log", record_log)
    worker = updater.UpdateDownloadWorker(info, data_dir=tmp_path)
    worker.progress.connect(lambda value: events.append(("progress", value)))
    worker.downloaded.connect(lambda path: events.append(("downloaded", path)))
    worker.finished.connect(lambda: events.append(("finished", None)))

    worker.run()

    assert events.index(("log", "ready")) < events.index(("progress", 100))
    assert events.index(("progress", 100)) < events.index(("downloaded", str(package)))
    assert [value for kind, value in events if kind == "progress"] == [98, 99, 100]
    assert events[-1] == ("finished", None)


def test_download_can_be_cancelled_without_leaving_partial_files(tmp_path):
    _release, _manifest, responses, payload, _name, url = _release_fixture()
    info = updater.find_latest_update(__version__, "installed", opener=_opener_for(responses))
    assert info is not None
    cancelled = threading.Event()
    cancelled.set()

    with pytest.raises(updater.UpdateCancelled):
        updater.download_update_asset(
            info, tmp_path, opener=_opener_for({url: payload}), cancelled=cancelled,
        )

    assert not list(tmp_path.glob("*.part"))


def test_pending_update_and_health_marker_are_in_per_user_update_folder(tmp_path, monkeypatch):
    install = tmp_path / "Program Files" / "BOITIER VIDEO TOOL"
    install.mkdir(parents=True)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "user-data"))
    monkeypatch.setattr(updater.sys, "platform", "win32")
    info = updater.UpdateInfo(
        "2.6.0", "v2.6.0", "portable", "boitier-video-tool-2.6.0-Portable.exe",
        1, "a" * 64, "https://github.com/Boitier13/BOITIER-VIDEO-TOOL/releases/download/v2.6.0/asset.exe",
    )

    health, pending = updater.prepare_pending_update(info, backup_path=install)

    assert health.parent == pending.parent
    assert pending.is_file()
    assert "Program Files" not in str(pending)
    plan = updater.startup_health_plan("2.6.0", "portable", data_dir=pending.parent)
    assert plan is not None and plan.marker_path == health
    assert updater.complete_startup_health_plan(plan, data_dir=pending.parent)
    assert health.read_text(encoding="ascii") == "ok\n"
    assert any("relaunch after update" in line for line in (pending.parent / "updates.log").read_text().splitlines())


def test_update_log_contains_only_fixed_fields_and_never_raw_error_text(tmp_path):
    updater.write_update_log(
        "idle", reason="check-failed", data_dir=tmp_path,
    )
    updater.write_update_log(
        "checking", data_dir=tmp_path,
    )
    updater.write_update_log(
        "authorization: Bearer SECRET", reason="check-failed", data_dir=tmp_path,
    )
    text = (tmp_path / "updates.log").read_text(encoding="utf-8")
    assert "idle reason=check-failed" in text
    assert "checking" in text
    assert "SECRET" not in text
    assert "authorization" not in text


def test_portable_helper_has_transactional_replacement_and_no_silent_setup():
    source = updater._WINDOWS_UPDATE_HELPER
    assert "Wait-ForHealthyStartup" in source
    assert "Rollback-Update" in source
    assert "Move-Item -LiteralPath $TargetPath -Destination $BackupPath" in source
    assert "BOITIERAUTOUPDATE=1" in source
    assert "$env:BOITIER_VERSION_FILE = $versionFile" in source
    assert "-SILENT" not in source.upper()
    assert "VERYSILENT" not in source.upper()


def test_inno_setup_skips_duplicate_launch_for_updater_and_uses_french():
    installer = Path(__file__).resolve().parents[1] / "packaging" / "installer.iss"
    source = installer.read_text(encoding="utf-8")
    assert 'Name: "french"' in source
    assert "Check: ShouldLaunchBOITIER" in source
    assert "{param:BOITIERAUTOUPDATE|0}" in source

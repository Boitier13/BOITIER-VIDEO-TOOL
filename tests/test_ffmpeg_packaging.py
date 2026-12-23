"""Offline verification tests for the Linux FFmpeg release bundle."""
import hashlib
import io
import json
import os
from functools import lru_cache
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = "scripts/build-release.sh"
ORACLE = {
    "schema": 1,
    "repository": "FFmpeg-Builds/FFmpeg-Builds",
    "tag": "autobuild-2026-11-30-12-45",
    "asset": "ffmpeg-N-129410-g7deb6639f9-linux64-gpl.tar.xz",
    "sha256": "d6f0959892078e58b7e1c7f90c00a8385c69bbcbfbce7a26f53892523ab972d7",
}


@lru_cache(maxsize=1)
def _bash_available() -> bool:
    """Treat Windows' WSL launcher shim as unavailable Bash."""
    if os.name == "nt":
        return False
    binary = shutil.which("bash")
    if not binary:
        return False
    try:
        result = subprocess.run(
            [binary, "--version"], capture_output=True, text=True, timeout=5,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    return result.returncode == 0 and "GNU bash" in (result.stdout + result.stderr)


def _fetch_block() -> str:
    source = (ROOT / SCRIPT).read_text(encoding="utf-8")
    assert "# BEGIN ffmpeg pin" in source, "missing verified FFmpeg fetch helper"
    return source.split("# BEGIN ffmpeg pin", 1)[1].split("# END ffmpeg pin", 1)[0]


def _archive_bytes() -> bytes:
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:xz") as archive:
        for name, content in (
            ("bundle/bin/ffmpeg", b"synthetic ffmpeg"),
            ("bundle/bin/ffprobe", b"synthetic ffprobe"),
        ):
            entry = tarfile.TarInfo(name)
            entry.size = len(content)
            archive.addfile(entry, io.BytesIO(content))
    return buffer.getvalue()


def test_literal_ffmpeg_pin_oracle():
    pin_path = ROOT / "packaging/ffmpeg-pins.json"
    assert pin_path.is_file(), "Linux builds need a checked-in FFmpeg pin"
    assert json.loads(pin_path.read_text(encoding="utf-8")) == ORACLE


def test_linux_build_uses_pinned_verified_github_asset():
    source = (ROOT / SCRIPT).read_text(encoding="utf-8")
    assert "packaging/ffmpeg-pins.json" in source
    assert "johnvansickle.com/ffmpeg/releases" not in source
    assert "tar -tJf" in source
    assert "sha256sum" in _fetch_block()


@pytest.mark.parametrize(
    "case",
    (
        "match", "wrong-digest", "truncated", "invalid-archive", "curl-failure",
        "missing-asset", "invalid-json", "missing-file", "schema", "tag", "sha",
        "name", "repository", "bool-schema", "uppercase-sha", "tag-control",
    ),
)
def test_verified_ffmpeg_fetch(tmp_path, case):
    if not _bash_available():
        pytest.skip("a working Bash runtime is unavailable")

    archive = _archive_bytes()
    expected = hashlib.sha256(archive).hexdigest()
    payload = archive
    if case == "wrong-digest":
        payload = b"wrong archive bytes"
    elif case == "truncated":
        payload = archive[:32]
    elif case == "invalid-archive":
        payload = b"not an xz-compressed tar archive"
        expected = hashlib.sha256(payload).hexdigest()

    pin = dict(ORACLE, sha256=expected)
    if case == "schema":
        pin["schema"] = 2
    elif case == "tag":
        pin["tag"] = "latest"
    elif case == "sha":
        pin["sha256"] = "xyz"
    elif case == "name":
        pin["asset"] = "../ffmpeg.tar.xz"
    elif case == "repository":
        pin["repository"] = "other/repo\n"
    elif case == "bool-schema":
        pin["schema"] = True
    elif case == "uppercase-sha":
        pin["sha256"] = expected.upper()
    elif case == "tag-control":
        pin["tag"] += "\n"

    manifest = tmp_path / "pins.json"
    if case != "missing-file":
        manifest.write_text("{" if case == "invalid-json" else json.dumps(pin))
    destination = tmp_path / "ffmpeg.tar.xz"
    downloaded = tmp_path / "download-payload"
    downloaded.write_bytes(payload[:20] if case == "curl-failure" else payload)
    calls = tmp_path / "curl-args.json"
    curl = tmp_path / "curl"
    curl.write_text(
        f"#!{sys.executable}\n"
        + '''import json, os, pathlib, sys
args = sys.argv[1:]
pathlib.Path(os.environ["CALLS"]).write_text(json.dumps(args))
target = pathlib.Path(args[args.index("-o") + 1])
case = os.environ["CASE"]
if case != "missing-asset":
    target.write_bytes(pathlib.Path(os.environ["PAYLOAD"]).read_bytes())
sys.exit(22 if case in ("curl-failure", "missing-asset") else 0)
''',
        encoding="utf-8",
    )
    curl.chmod(0o755)
    env = dict(
        os.environ,
        PATH=str(tmp_path) + os.pathsep + os.environ["PATH"],
        CALLS=str(calls),
        PAYLOAD=str(downloaded),
        CASE=case,
    )
    command = (
        'set -euo pipefail\nFFMPEG_PINS="$1"\n'
        + _fetch_block()
        + '\nfetch_ffmpeg "$2" || exit 1'
    )
    result = subprocess.run(
        ["bash", "-c", command, "test", str(manifest), str(destination)],
        env=env,
        capture_output=True,
        text=True,
        timeout=15,
    )

    success = case == "match"
    assert (result.returncode == 0) == success, result.stdout + result.stderr
    if success:
        assert destination.read_bytes() == archive
        verified_message = (
            f"ffmpeg {ORACLE['tag']} {ORACLE['asset']} sha256 {expected} verified"
        )
        assert verified_message in result.stdout
    else:
        assert not destination.exists(), (
            "never leave an unverified archive for packaging"
        )
        assert "ffmpeg" in result.stderr
        if case in ("wrong-digest", "truncated", "curl-failure", "missing-asset"):
            assert expected in result.stderr and "actual" in result.stderr
        if case == "invalid-archive":
            assert "archive validation failed" in result.stderr

    downloaded_cases = (
        "match", "wrong-digest", "truncated", "invalid-archive", "curl-failure",
        "missing-asset",
    )
    if case in downloaded_cases:
        args = json.loads(calls.read_text(encoding="utf-8"))
        assert args[-1] == (
            f"https://github.com/{ORACLE['repository']}/releases/download/"
            f"{ORACLE['tag']}/{ORACLE['asset']}"
        )
        for flag in ("--fail", "--location", "--silent", "--show-error"):
            assert flag in args
        assert args[args.index("--retry") + 1] == "3"
        assert args[args.index("--max-time") + 1] == "600"
    else:
        assert not calls.exists(), "invalid pin data must fail before downloading"
    assert not list(tmp_path.glob(destination.name + ".tmp.*")), (
        "remove partial downloads"
    )


@pytest.mark.skipif(
    not _bash_available(), reason="a working Bash runtime is unavailable"
)
def test_linux_release_build_script_has_valid_bash_syntax():
    result = subprocess.run(
        ["bash", "-n", str(ROOT / SCRIPT)], capture_output=True, text=True, timeout=10,
    )
    assert result.returncode == 0, result.stderr

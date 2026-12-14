"""Downloader format, audio-mode and output-recovery regression tests."""
from __future__ import annotations

from pathlib import Path

import pytest
from PySide6.QtWidgets import QApplication

from cove_video_editor import downloader as d


_app = None


@pytest.fixture(scope="module", autouse=True)
def qt_application():
    global _app
    _app = QApplication.instance() or QApplication([])


def _command(tmp_path: Path, **overrides) -> list[str]:
    values = {
        "url": "https://www.youtube.com/watch?v=example",
        "quality": "Best",
        "output_folder": tmp_path,
    }
    values.update(overrides)
    return d.build_download_command(["yt-dlp"], **values)


def _argument_value(command: list[str], option: str) -> str:
    return command[command.index(option) + 1]


def test_both_modes_request_machine_readable_progress(tmp_path):
    for mode in d.DOWNLOAD_MODES:
        command = _command(tmp_path, mode=mode)
        assert "--newline" in command
        assert "--progress" in command
        assert _argument_value(command, "--color") == "never"
        assert _argument_value(command, "--progress-template") == (
            "download:BOITIER_PROGRESS %(progress._percent_str)s"
        )


@pytest.mark.parametrize(("line", "expected"), [
    ("[download] 25.5% of 8.00MiB at 1.00MiB/s ETA 00:06", 25),
    ("BOITIER_PROGRESS   74.8%", 74),
    ("\x1b[34mBOITIER_PROGRESS 100.0%\x1b[0m", 100),
    ("BOITIER_PROGRESS N/A%", None),
])
def test_progress_parser_accepts_machine_template_and_default_output(line, expected):
    assert d.DownloadWorker._progress_percent(line) == expected


def test_video_options_cover_requested_resolutions(tmp_path):
    for height in (360, 240, 144):
        assert f"{height}p" in d.QUALITY_FORMATS
        assert f"[height<={height}]" in d.QUALITY_FORMATS[f"{height}p"]
        assert "--remux-video" in _command(tmp_path, quality=f"{height}p")


@pytest.mark.parametrize("quality,expected", d.AUDIO_QUALITY_VALUES.items())
def test_audio_command_extracts_mp3_at_selected_quality(tmp_path, quality, expected):
    command = _command(tmp_path, mode="audio", quality=quality)

    assert "--extract-audio" in command
    assert _argument_value(command, "--audio-format") == "mp3"
    assert _argument_value(command, "--audio-quality") == expected
    assert _argument_value(command, "-f") == "bestaudio/best"
    assert "--remux-video" not in command
    assert "--merge-output-format" not in command
    assert command[-1] == "https://www.youtube.com/watch?v=example"


def test_audio_command_keeps_explicit_authentication_and_ffmpeg(tmp_path):
    command = _command(
        tmp_path,
        mode="audio",
        quality="96K",
        ffmpeg_path="C:/Tools/ffmpeg.exe",
        auth_mode="Browser cookies",
        browser="edge",
    )
    assert _argument_value(command, "--ffmpeg-location") == "C:/Tools/ffmpeg.exe"
    assert _argument_value(command, "--cookies-from-browser") == "edge"
    assert _argument_value(command, "--audio-quality") == "96K"


def test_unknown_mode_is_rejected(tmp_path):
    with pytest.raises(d.DownloadInputError, match="Choisissez Vidéo ou Audio"):
        _command(tmp_path, mode="unknown")


def test_dialog_switches_between_video_and_audio_quality_choices():
    dialog = d.DownloadVideoDialog()
    try:
        assert dialog.mode_combo.currentData() == "video"
        assert dialog.quality_label.text() == "Résolution maximale"
        assert [dialog.quality_combo.itemData(i) for i in range(dialog.quality_combo.count())] == [
            "Best", "1080p", "720p", "480p", "360p", "240p", "144p",
        ]

        dialog.mode_combo.setCurrentIndex(dialog.mode_combo.findData("audio"))
        assert dialog.quality_label.text() == "Débit audio"
        assert [dialog.quality_combo.itemData(i) for i in range(dialog.quality_combo.count())] == [
            "Best", "320K", "256K", "192K", "128K", "96K",
        ]
        assert "MP3" in dialog.quality_hint.text()
        assert "source YouTube" in dialog.quality_hint.text()
    finally:
        dialog.close()


def test_output_path_parser_accepts_relative_and_quoted_paths(tmp_path):
    output = tmp_path / "Downloads"
    output.mkdir()
    video = output / "my video.mp4"
    video.write_bytes(b"video")
    worker = d.DownloadWorker("url", "360p", output)

    assert worker._path_from_line(video.name) == video.resolve()
    assert worker._path_from_line(f'yt-dlp saved "{video}"') == video.resolve()


def test_audio_worker_accepts_only_mp3_output(tmp_path):
    mp3 = tmp_path / "song.mp3"
    mp4 = tmp_path / "song.mp4"
    mp3.write_bytes(b"audio")
    mp4.write_bytes(b"video")
    worker = d.DownloadWorker("url", "96K", tmp_path, mode="audio")

    assert worker._path_from_line(str(mp3)) == mp3.resolve()
    assert worker._path_from_line(str(mp4)) is None


def test_output_recovery_finds_a_new_file_but_not_an_old_neighbor(tmp_path):
    old = tmp_path / "old.mp4"
    old.write_bytes(b"old")
    worker = d.DownloadWorker("url", "360p", tmp_path)
    before = worker._output_snapshot()
    assert worker._new_output_since(before) is None

    new = tmp_path / "new.mp4"
    new.write_bytes(b"downloaded")
    assert worker._new_output_since(before) == new.resolve()


def test_output_recovery_does_not_guess_when_multiple_files_appear(tmp_path):
    worker = d.DownloadWorker("url", "360p", tmp_path)
    before = worker._output_snapshot()
    (tmp_path / "one.mp4").write_bytes(b"one")
    (tmp_path / "two.mp4").write_bytes(b"two")

    assert worker._new_output_since(before) is None


def test_audio_output_recovery_uses_mp3_extension(tmp_path):
    worker = d.DownloadWorker("url", "96K", tmp_path, mode="audio")
    before = worker._output_snapshot()
    song = tmp_path / "song.mp3"
    song.write_bytes(b"audio")

    assert worker._new_output_since(before) == song.resolve()

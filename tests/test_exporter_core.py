"""Focused regression tests for the desktop export path."""
from __future__ import annotations

import array
import math
import shutil
import subprocess
from pathlib import Path

import pytest

from cove_video_editor import exporter as ex
from cove_video_editor.clip import AddedAudio, Clip, MediaAsset
from cove_video_editor.project_io import ProjectState


def job(tmp_path: Path, **kwargs) -> ex.ExportJob:
    asset = MediaAsset(tmp_path / "clip.mp4", 3, 320, 240, 25, True)
    return ex.ExportJob(
        [Clip(asset)], tmp_path / "out.mp4", "MP4 (H.264 + AAC)",
        encoder_pref="cpu", **kwargs,
    )


def test_kill_owns_only_live_child(tmp_path):
    from unittest.mock import Mock

    worker = ex.ExportWorker(job(tmp_path))
    worker.kill()
    process = Mock()
    process.poll.return_value = None
    worker._proc = process
    worker.kill()
    process.kill.assert_called_once_with()
    process.poll.return_value = 0
    worker.kill()
    process.kill.assert_called_once_with()


def test_default_argv_and_popen_compatibility(tmp_path, monkeypatch):
    monkeypatch.setattr(ex.ff, "require_ffmpeg", lambda: "/fake/ffmpeg")
    j = job(tmp_path)
    worker = ex.ExportWorker(j)
    graph = (
        "[0:v]trim=start=0.000:end=3.000,setpts=PTS-STARTPTS,"
        "scale=320:240:force_original_aspect_ratio=decrease:force_divisible_by=2,"
        "pad=320:240:(ow-iw)/2:(oh-ih)/2:color=black,setsar=1,format=yuv420p[v0];"
        "[0:a]atrim=start=0.000:end=3.000,asetpts=PTS-STARTPTS[a0];"
        "[v0][a0]concat=n=1:v=1:a=1[vc][ac]"
    )
    assert worker._build_command() == [
        "/fake/ffmpeg", "-nostdin", "-y", "-hide_banner", "-progress", "pipe:1",
        "-nostats", "-loglevel", "error", "-i", str(j.clips[0].path),
        "-filter_complex", graph, "-map", "[vc]", "-map", "[ac]", "-c:v",
        "libx264", "-crf", "20", "-preset", "medium", "-c:a", "aac", "-b:a",
        "192k", "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(j.output),
    ]

    def spawn(_cmd, **kwargs):
        assert "pass_fds" not in kwargs
        raise OSError("spawn observed")

    monkeypatch.setattr(ex.subprocess, "Popen", spawn)
    with pytest.raises(OSError, match="spawn observed"):
        worker._execute(worker._build_command())


def test_gui_audio_job_argv_matches_manual_job(tmp_path, monkeypatch):
    monkeypatch.setattr(ex.ff, "require_ffmpeg", lambda: "/fake/ffmpeg")
    base = job(tmp_path)
    audio = AddedAudio(tmp_path / "music.wav", duration=3, volume=0.8, lane=1)
    state = ProjectState(
        assets=[base.clips[0].asset], clips=base.clips, added_audios=[audio],
        added_gain=0.5, original_gain=0.7,
    )
    built = ex.build_export_job(
        state, output=base.output, fmt_key=base.fmt_key, encoder_pref="cpu",
    )
    manual = job(
        tmp_path,
        audio_tracks=[ex.AudioTrack(
            audio.path, volume=0.4, original_volume=0.7, duration=3,
        )],
    )
    assert ex.ExportWorker(built)._build_command() == ex.ExportWorker(manual)._build_command()


# Frozen GUI filtergraphs from the earlier desktop exporter. These guard
# audio mixing, crop and replace paths that remain in the application.
BASELINE_VIDEO = (
    "[0:v]trim=start=0.000:end=3.000,setpts=PTS-STARTPTS,"
    "scale=320:240:force_original_aspect_ratio=decrease:force_divisible_by=2,"
    "pad=320:240:(ow-iw)/2:(oh-ih)/2:color=black,setsar=1,format=yuv420p[v0]"
)
BASELINE_CROP = (
    "[0:v]trim=start=0.000:end=3.000,setpts=PTS-STARTPTS,crop=256:192:32:24,"
    "scale=256:192:force_original_aspect_ratio=decrease:force_divisible_by=2,"
    "pad=256:192:(ow-iw)/2:(oh-ih)/2:color=black,setsar=1,format=yuv420p[v0]"
)
BASELINE_CONCAT = (
    ";[0:a]atrim=start=0.000:end=3.000,asetpts=PTS-STARTPTS[a0];"
    "[v0][a0]concat=n=1:v=1:a=1[vc][ac]"
)
BASELINE_EXTRA = (
    "atrim=start=1.000:end=3.500,asetpts=PTS-STARTPTS,adelay=500:all=1,"
    "apad=whole_dur=3.000,volume=0.400[extra_a0]"
)
BASELINE_MIX = (
    ";[ac]volume=0.700[orig_a];"
    "[orig_a][extra_a0]amix=inputs=2:duration=longest:dropout_transition=0[mix_a]"
)
BASELINE_GRAPHS = {
    "video_only": BASELINE_VIDEO + BASELINE_CONCAT,
    "audio_only": (
        "anullsrc=channel_layout=stereo:sample_rate=48000,atrim=duration=3.000,"
        "asetpts=PTS-STARTPTS[a0];[a0]concat=n=1:v=0:a=1[ac];[0:a]"
    ) + BASELINE_EXTRA + BASELINE_MIX,
    "mix": BASELINE_VIDEO + BASELINE_CONCAT + ";[1:a]" + BASELINE_EXTRA + BASELINE_MIX,
    "crop": BASELINE_CROP + BASELINE_CONCAT + ";[1:a]" + BASELINE_EXTRA + BASELINE_MIX,
    "replace": BASELINE_VIDEO + BASELINE_CONCAT + ";[1:a]" + BASELINE_EXTRA,
}
BASELINE_COMMAND_PREFIX = [
    "-nostdin", "-y", "-hide_banner", "-progress", "pipe:1", "-nostats", "-loglevel", "error",
]
BASELINE_VIDEO_ENCODING = [
    "-c:v", "libx264", "-crf", "20", "-preset", "medium", "-c:a", "aac", "-b:a", "192k",
    "-pix_fmt", "yuv420p", "-movflags", "+faststart", "/golden/graph-output",
]
BASELINE_COMMANDS = {
    "video_only": BASELINE_COMMAND_PREFIX + [
        "-i", "/golden/clip.mp4", "-filter_complex", "GRAPH", "-map", "[vc]", "-map", "[ac]",
    ] + BASELINE_VIDEO_ENCODING,
    "audio_only": BASELINE_COMMAND_PREFIX + [
        "-i", "/golden/music.wav", "-filter_complex", "GRAPH", "-map", "[mix_a]",
        "-c:a", "pcm_s16le", "/golden/graph-output",
    ],
    "mix": BASELINE_COMMAND_PREFIX + [
        "-i", "/golden/clip.mp4", "-i", "/golden/music.wav", "-filter_complex", "GRAPH",
        "-map", "[vc]", "-map", "[mix_a]",
    ] + BASELINE_VIDEO_ENCODING,
    "crop": BASELINE_COMMAND_PREFIX + [
        "-i", "/golden/clip.mp4", "-i", "/golden/music.wav", "-filter_complex", "GRAPH",
        "-map", "[vc]", "-map", "[mix_a]",
    ] + BASELINE_VIDEO_ENCODING,
}


@pytest.mark.parametrize("mode", ["video_only", "audio_only", "mix", "crop", "replace"])
def test_filtergraph_matches_desktop_export_baseline(mode, monkeypatch):
    monkeypatch.setattr(ex.ff, "require_ffmpeg", lambda: "/fake/ffmpeg")
    root = Path("/golden")
    base = job(root)
    base.clips[0].asset.id, base.clips[0].id = "asset", "clip"
    audio = AddedAudio(
        root / "music.wav", duration=4, src_start=1, src_end=3.5,
        offset=0.5, volume=0.8, id="audio",
    )
    if mode == "crop":
        base.clips[0].crop_rect = (0.1, 0.1, 0.8, 0.8)
    state = ProjectState(
        assets=[base.clips[0].asset],
        clips=[] if mode == "audio_only" else base.clips,
        added_audios=[] if mode == "video_only" else [audio],
        replace_added_audio=mode == "replace", added_gain=0.5, original_gain=0.7,
    )
    fmt = "WAV (audio only)" if mode == "audio_only" else base.fmt_key
    args = dict(output=root / "graph-output", fmt_key=fmt, encoder_pref="cpu")
    new = ex.ExportWorker(ex.build_export_job(state, **args))._build_command()
    old_graph, new_graph = BASELINE_GRAPHS[mode], new[new.index("-filter_complex") + 1]
    assert new_graph == old_graph + (";[ac]anullsink" if mode == "replace" else "")
    if mode != "replace":
        old = ["/fake/ffmpeg"] + BASELINE_COMMANDS[mode]
        old[old.index("GRAPH")] = old_graph
        # The frozen baseline uses POSIX spellings. Convert only its path
        # placeholders to the current platform's Path representation so the
        # argv regression remains meaningful on Windows as well.
        golden_paths = {
            "/golden/clip.mp4": str(root / "clip.mp4"),
            "/golden/music.wav": str(root / "music.wav"),
            "/golden/graph-output": str(root / "graph-output"),
        }
        old = [golden_paths.get(arg, arg) for arg in old]
        assert new == old


def _run_ffmpeg(args: list[str]) -> None:
    subprocess.run(
        ["ffmpeg", "-v", "error", "-nostdin", *args],
        check=True, capture_output=True, timeout=30,
    )


def _make_test_media(root: Path) -> tuple[Path, Path]:
    video = root / "clip.mp4"
    _run_ffmpeg([
        "-f", "lavfi", "-i", "color=c=red:s=320x240:r=25:d=3",
        "-f", "lavfi", "-i", "sine=frequency=440:duration=3:sample_rate=48000",
        "-shortest", "-c:v", "mpeg4", "-c:a", "aac", "-y", str(video),
    ])
    music = root / "music.wav"
    _run_ffmpeg([
        "-f", "lavfi", "-i", "sine=frequency=660:duration=2:sample_rate=48000",
        "-f", "lavfi", "-i", "sine=frequency=880:duration=2:sample_rate=48000",
        "-filter_complex", "[0:a][1:a]concat=n=2:v=0:a=1[a]", "-map", "[a]",
        "-y", str(music),
    ])
    return video, music


def _pcm(path: Path) -> array.array:
    data = subprocess.run(
        ["ffmpeg", "-v", "error", "-nostdin", "-i", str(path), "-vn", "-ac", "1",
         "-ar", "48000", "-f", "s16le", "-"],
        check=True, capture_output=True, timeout=30,
    ).stdout
    samples = array.array("h")
    samples.frombytes(data)
    return samples


def _tone_amplitude(samples: array.array, frequency: int, start: float = 0.8, end: float = 1.8) -> float:
    segment = samples[int(start * 48000):int(end * 48000)]
    assert segment
    step = 2 * math.pi * frequency / 48000
    real = sum(x * math.cos(step * i) for i, x in enumerate(segment))
    imag = sum(x * math.sin(step * i) for i, x in enumerate(segment))
    return 2 * math.hypot(real, imag) / len(segment)


@pytest.mark.parametrize("replace", [True, False])
def test_video_audio_is_preserved_or_mixed_as_requested(tmp_path, replace, monkeypatch):
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        pytest.skip("FFmpeg CLI is not installed")
    monkeypatch.setattr(ex.ff, "require_ffmpeg", lambda: ffmpeg)
    source, music = _make_test_media(tmp_path)
    asset = MediaAsset(source, 3, 320, 240, 25, True)
    state = ProjectState(
        assets=[asset], clips=[Clip(asset)],
        added_audios=[AddedAudio(music, duration=4)],
        replace_added_audio=replace,
    )
    render = ex.build_export_job(
        state, output=tmp_path / "result.mp4", fmt_key="MP4 (H.264 + AAC)",
        encoder_pref="cpu",
    )
    worker, failed, finished = ex.ExportWorker(render), [], []
    worker.failed.connect(failed.append)
    worker.finished.connect(finished.append)
    worker.run()
    assert not failed, failed
    assert finished == [render.output]
    samples = _pcm(render.output)
    assert _tone_amplitude(samples, 660) > (3500 if replace else 1700)
    if replace:
        assert _tone_amplitude(samples, 440) < 30
    else:
        assert _tone_amplitude(samples, 440) > 1700

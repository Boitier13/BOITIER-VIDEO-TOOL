"""Subtitle source-format routing through project load and FFmpeg export."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from cove_video_editor.clip import (
    Clip,
    MediaAsset,
    SubtitleTrack,
    parse_sub_cues,
)
from cove_video_editor.exporter import (
    ExportJob,
    ExportWorker,
    build_export_job,
)
from cove_video_editor import ffmpeg_utils as ff
from cove_video_editor.project_io import (
    ProjectState,
    load_project,
    save_project,
)


VIDEO = "MP4 (H.264 + AAC)"
ASS_SOURCE = (
    "[Script Info]\n"
    "ScriptType: v4.00+\n"
    "PlayResX: 320\n"
    "PlayResY: 180\n\n"
    "[V4+ Styles]\n"
    "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, "
    "OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, "
    "ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, "
    "MarginL, MarginR, MarginV, Encoding\n"
    "Style: Default,Arial,24,&H00FFFFFF,&H000000FF,&H00000000,&H00000000,"
    "0,0,0,0,100,100,0,0,1,2,0,2,10,10,10,1\n\n"
    "[Events]\n"
    "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, "
    "Effect, Text\n"
    "Dialogue: 0,0:00:00.50,0:00:01.50,Default,,0,0,0,,ASS caption\n"
)
SSA_SOURCE = (
    "[Script Info]\n"
    "ScriptType: v4.00\n"
    "PlayResX: 320\n"
    "PlayResY: 180\n\n"
    "[V4 Styles]\n"
    "Format: Marked, Name, Fontname, Fontsize, PrimaryColour, "
    "SecondaryColour, TertiaryColour, BackColour, Bold, Italic, BorderStyle, "
    "Outline, Shadow, Alignment, MarginL, MarginR, MarginV, AlphaLevel, Encoding\n"
    "Style: *Default,Arial,24,&H00FFFFFF,&H000000FF,&H00000000,&H00000000,"
    "0,0,1,2,0,2,10,10,10,0,1\n\n"
    "[Events]\n"
    "Format: Marked, Start, End, Style, Name, MarginL, MarginR, MarginV, "
    "Effect, Text\n"
    "Dialogue: Marked=0,0:00:00.50,0:00:01.50,*Default,,0,0,0,,SSA caption\n"
)


def _video_clip() -> Clip:
    asset = MediaAsset(
        path=Path("synthetic.mp4"), duration=2.0, width=320, height=180,
        fps=30.0, has_audio=False,
    )
    return Clip(asset=asset, src_start=0.0, src_end=2.0)


def _graph_for(job: ExportJob, tmp_dir: Path) -> tuple[ExportWorker, str]:
    worker = ExportWorker(job)
    worker._tmp_dir = tmp_dir
    graph, _video_label, _audio_label = worker._build_filtergraph(
        [("clip", 0.0, 2.0, job.clips[0])],
        {job.clips[0].id: 0},
        [],
        tgt_w=320,
        tgt_h=180,
        is_audio_only=False,
        needs_audio=False,
    )
    return worker, graph


class NativeSubtitleSourceExportTests(unittest.TestCase):
    def test_ass_and_ssa_sources_never_enter_the_srt_cue_parser(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            srt_like = "\n1\n00:00:01,000 --> 00:00:02,000\nNot a native event\n"
            for suffix, source_text in ((".ass", ASS_SOURCE), (".ssa", SSA_SOURCE)):
                with self.subTest(suffix=suffix):
                    source = tmp / f"caption{suffix}"
                    source.write_text(source_text + srt_like, encoding="utf-8")
                    self.assertEqual(parse_sub_cues(source), [])

    def test_ass_and_ssa_export_copies_the_original_script(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            for suffix, source_text in ((".ass", ASS_SOURCE), (".ssa", SSA_SOURCE)):
                with self.subTest(suffix=suffix):
                    source = tmp / f"caption{suffix}"
                    source.write_bytes(source_text.encode("utf-8"))
                    sub = SubtitleTrack(path=source, active=True, cues=[])
                    job = ExportJob(
                        clips=[_video_clip()], output=tmp / "out.mp4",
                        fmt_key=VIDEO, subtitles=sub,
                    )

                    worker = ExportWorker(job)
                    worker._tmp_dir = tmp
                    with patch(
                        "cove_video_editor.exporter._render_ass",
                        side_effect=AssertionError("native scripts must not be rendered"),
                    ):
                        copied = worker._resolve_subtitle_path(sub, 320, 180)

                    self.assertNotEqual(copied, source)
                    self.assertEqual(copied.suffix, suffix)
                    self.assertEqual(copied.read_bytes(), source.read_bytes())
                    self.assertIn("Dialogue:", copied.read_text(encoding="utf-8"))

    def test_ass_and_ssa_filtergraph_applies_signed_offset_and_restores_pts(self) -> None:
        cases = (
            (".ass", ASS_SOURCE, 250, "-0.250", "+0.250"),
            (".ssa", SSA_SOURCE, -325, "+0.325", "-0.325"),
        )
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            for suffix, source_text, offset, shift, restore in cases:
                with self.subTest(suffix=suffix, offset=offset):
                    source = tmp / f"caption{suffix}"
                    source.write_text(source_text, encoding="utf-8")
                    sub = SubtitleTrack(
                        path=source, active=True, offset_ms=offset, cues=[],
                    )
                    job = ExportJob(
                        clips=[_video_clip()], output=tmp / "out.mp4",
                        fmt_key=VIDEO, subtitles=sub,
                    )
                    worker, graph = _graph_for(job, tmp)

                    copied = next(
                        p for p in tmp.glob(f"*{suffix}") if p != source
                    )
                    escaped = ff.escape_filter_arg(str(copied))
                    self.assertIn(f"setpts=PTS{shift}/TB[v_sub_shifted]", graph)
                    self.assertIn(
                        f"[v_sub_shifted]subtitles='{escaped}':"
                        "original_size=320x180[v_sub_burned]",
                        graph,
                    )
                    self.assertIn(
                        f"[v_sub_burned]setpts=PTS{restore}/TB[v_sub]",
                        graph,
                    )
                    self.assertEqual(graph.count("subtitles="), 1)

    def test_srt_and_vtt_keep_generated_style_and_cue_offset_path(self) -> None:
        samples = (
            (".srt", "1\n00:00:01,000 --> 00:00:02,000\nCaption\n"),
            (".vtt", "WEBVTT\n\n00:00:01.000 --> 00:00:02.000\nCaption\n"),
        )
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            for suffix, text in samples:
                with self.subTest(suffix=suffix):
                    case_tmp = tmp / suffix.removeprefix(".")
                    case_tmp.mkdir()
                    source = case_tmp / f"caption{suffix}"
                    source.write_text(text, encoding="utf-8")
                    cues = parse_sub_cues(source)
                    self.assertEqual(len(cues), 1)
                    sub = SubtitleTrack(
                        path=source, active=True, cues=cues, offset_ms=250,
                        font_family="DejaVu Sans", font_size=26,
                        primary_color="#12AB34",
                    )
                    job = ExportJob(
                        clips=[_video_clip()], output=case_tmp / "out.mp4",
                        fmt_key=VIDEO, subtitles=sub,
                    )
                    _worker, graph = _graph_for(job, case_tmp)
                    generated = next(case_tmp.glob("*.ass"))
                    rendered = generated.read_text(encoding="utf-8")

                    self.assertIn("Style: Default,DejaVu Sans,26,", rendered)
                    self.assertIn("&H0034AB12&", rendered)
                    self.assertIn(
                        "Dialogue: 0,0:00:01.25,0:00:02.25,Default,,0,0,0,,Caption",
                        rendered,
                    )
                    self.assertIn("subtitles=", graph)
                    self.assertNotIn("setpts=PTS-0.250/TB[v_sub_shifted]", graph)

    def test_native_ass_and_ssa_survive_project_round_trip_and_reach_export(self) -> None:
        cases = ((".ass", ASS_SOURCE, 250), (".ssa", SSA_SOURCE, -325))
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            for suffix, source_text, offset in cases:
                with self.subTest(suffix=suffix):
                    case_tmp = tmp / suffix.removeprefix(".")
                    case_tmp.mkdir()
                    source = case_tmp / f"saved{suffix}"
                    source.write_text(source_text, encoding="utf-8")
                    media = case_tmp / "video.mp4"
                    media.write_bytes(b"media placeholder")
                    asset = MediaAsset(
                        path=media, duration=2.0, width=320, height=180,
                        fps=30.0, has_audio=False,
                    )
                    original = SubtitleTrack(
                        path=source, active=True, offset_ms=offset, cues=[],
                    )
                    state = ProjectState(
                        assets=[asset], clips=[Clip(asset=asset, src_end=2.0)],
                        subtitles=[original],
                    )
                    project = case_tmp / "saved.coveproj"
                    save_project(project, state)
                    reopened = load_project(project)
                    sub = reopened.subtitles[0]
                    sub.cues = parse_sub_cues(sub.path)

                    self.assertEqual(sub.cues, [])
                    self.assertEqual(sub.path, source)
                    self.assertTrue(sub.active)
                    self.assertEqual(sub.offset_ms, offset)

                    job = build_export_job(
                        reopened, output=case_tmp / "out.mp4", fmt_key=VIDEO,
                    )
                    export_tmp = case_tmp / "export-temp"
                    export_tmp.mkdir()
                    _worker, graph = _graph_for(job, export_tmp)
                    copied = next(export_tmp.glob(f"*{suffix}"))

                    self.assertIsNotNone(job.subtitles)
                    self.assertEqual(job.subtitles.offset_ms, offset)
                    self.assertIn("Dialogue:", copied.read_text(encoding="utf-8"))
                    self.assertIn(
                        f"subtitles='{ff.escape_filter_arg(str(copied))}'", graph,
                    )


if __name__ == "__main__":
    unittest.main()

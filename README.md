# Boitier Video Tool

A lightweight offline video editor - a VideoPad-style timeline with multi-clip
video, multiple audio tracks, trim / split / crop / region operations,
burn-in subtitles, and a one-shot ffmpeg export. Built with
[PySide6](https://wiki.qt.io/Qt_for_Python). Fully offline, no cloud, no
accounts.

Boitier Video Tool is an independently maintained derivative of
[Cove Video Editor](https://github.com/Sin213/cove-video-editor). The original
MIT license and copyright notice remain in `LICENSE`. The internal Python
import package (`cove_video_editor`) and `.coveproj` format are retained for
compatibility.

One codebase, native builds for Windows and Linux: a Windows installer and
portable exe, plus a Linux AppImage and `.deb`. A validated `vX.Y.Z` tag runs
the test suite and export smoke test, builds all four artifacts, and smoke-checks
package startup on clean Linux and Windows runners before publishing a GitHub
Release with checksums and the Windows updater's `latest.json` manifest.

![Python](https://img.shields.io/badge/python-3.10%2B-orange?style=flat-square&logo=python)
![Platforms](https://img.shields.io/badge/platforms-Windows%20%7C%20Linux-informational?style=flat-square)
![License](https://img.shields.io/badge/license-MIT-green?style=flat-square)
![Inherited baseline](https://img.shields.io/badge/inherited%20baseline-v2.5.0-informational?style=flat-square)

> **Screenshot:** `docs/screenshot.png` is an inherited Cove-branded capture
> and is intentionally not shown until a Boitier Video Tool-branded capture is available.

---

## What's new in v2.6.2

- **Clearer export controls:** export settings have room for their full labels, with progress and ETA separated from the controls and actions.
- **Blue, high-contrast theme:** the application accent now matches the crop-preview blue, with darker light-theme text and legible white progress labels.
- **Reliable update progress:** 100% is reported only after the downloaded package is verified, atomically installed in the update cache, and marked ready.

## What's new in v2.6.1

- **Brand and icon refresh:** the exact product name is now used throughout the app, settings, CLI, documentation, and installers.
- **Consistent app icon:** the provided image is used by the window, title bar, Windows executables and installer shortcuts, and Linux launchers.
- Existing preferences and updater data remain compatible with installations from v2.6.0.

## What's new in v2.6.0

- **Automatic Windows updates:** installed and portable builds check published
  releases after startup and once per day, download in the background only
  after consent, and install only after a second confirmation. The previous
  copy remains available until the updated app completes its startup health
  check; a failed launch triggers rollback. Development and non-Windows builds
  do not run the updater.
- **Verified release manifest:** every published release includes `latest.json`
  with exact Windows asset names, sizes, and SHA-256 hashes. The release workflow
  validates monotonic semantic versions and publishes only after the Linux and
  Windows tests and clean-runner smoke checks pass.

## What's new in v2.5.1

- **More download resolutions:** choose a maximum of 1080p, 720p, 480p,
  360p, 240p, or 144p. The downloader selects the best available format at
  or below the chosen height and outputs MP4.
- **Audio-only downloads:** download an MP3 from a supported media URL at
  best VBR quality or a selected bitrate from 320 to 96 kbit/s. Encoding
  cannot improve on the quality of the source stream.
- **Updated YouTube extractor:** release builds bundle SHA-256-verified
  yt-dlp 2026.12.12.
- **Reliable local downloads:** locate the new MP4 or MP3 if yt-dlp omits its
  final path line. Downloads stay in the chosen folder and are not imported
  into the project or timeline automatically; import them later only if desired.
- **Visible progress:** request stable, newline-delimited progress from yt-dlp,
  show activity while it prepares the download, then display the percentage in
  both the progress bar and status text.

## Inherited v2.5.0 baseline

The numbered history below describes the upstream Cove codebase and is retained for context; Boitier Video Tool-specific changes begin with this independent project.


- **Open a project from the command line** - `--project <file>` opens a
  `.coveproj` on launch. See
  [Open a project from the command line](#open-a-project-from-the-command-line).
- **Downloader cookie authentication (opt-in)** - use cookies from a browser
  or a cookies file for sites that need a login. Cookie paths and values are
  redacted from logs and errors.
- **Pinned, verified yt-dlp** - release builds bundle a SHA-256-verified copy,
  selected automatically. Cookie authentication is under the downloader's
  **Advanced options**.

## What's new in v2.2.0

- **Collapsible export log** - a "Details ▸" toggle next to the export
  controls reveals the full ffmpeg command, live progress lines, and any
  stderr output. Auto-expands on failure; collapses cleanly when not needed.
  One-click "Copy log" for pasting into bug reports.
- **Export deadlock fix** - stderr is now drained on a background thread so
  VP9/WebM and other verbose encoders can no longer fill the OS pipe buffer
  and hang the export at "starting…".
- **AVI/MP3 image-clip fix** - still images exported to AVI now produce valid
  audio (44 100 Hz, fltp, stereo) so libmp3lame no longer bails with "Could
  not open encoder before EOF".
- **`-nostdin` + `DEVNULL`** - ffmpeg never waits for terminal input, making
  automated and headless exports fully reliable.
- **Smoke-test script** (`scripts/smoke-export-formats.py`) - exercises all
  9 export formats against video, no-audio, still-image, gap, and added-audio
  timelines; validates stream presence and packet count via ffprobe.

## What's new in v2.1.3

- **Per-clip volume control** - the clip properties dialog (double-click any
  clip on the timeline) now has a "Volume" field, 0-200% in 5% steps.
  Applied live in the preview and baked into export via an ffmpeg
  `volume=` filter on that clip's audio chain. 100% (1.0) is a no-op and
  emits no filter; the field is disabled for clips with no audio track.
- **Mute + volume are independent** - muting still wins (0 output);
  volume mixes into the original-track gain control for live monitoring
  so the preview matches what the exporter writes.

## What's new in v2.1.0

- **Download media workflow** - a toolbar button opens a native PySide6
  download dialog. Paste a URL, choose a destination, and yt-dlp saves the
  file there. Downloads are not automatically added to the project or timeline;
  import them through the normal media controls only if you want to edit them.
  Builds bundle yt-dlp 2026.12.12 with SHA-256 verification (Linux x86_64 and
  Windows x86_64). Boitier Video Tool selects its bundled copy automatically; source installs
  can use an installed yt-dlp when no bundle is present.
- **Editor-friendly MP4 preference** - the downloader prefers H.264 video
  with AAC audio in an MP4 container so the result imports cleanly into
  the editor without re-encoding if you choose to import it.
- **Preview layout resize fix (issue #1)** - the preview pane now resizes
  correctly when the window is resized or the timeline track divider is
  dragged.

## What's new in v2.0.0 - The Redesign

v2.0.0 is a ground-up visual redesign. Every pixel of the editor has been
rethought to inherit the original Cove family aesthetic (Nexus / Downloader) - the
editing model and ffmpeg pipeline underneath are unchanged, just cleaner
and more legible on top.

**New look**

- **Frameless window with custom titlebar** - the Boitier Video Tool camera icon
  replaces the inherited Cove skull art; centered title + version pill,
  minimize / maximize / close on the right.
  Edge-drag resize handled via `QWindow.startSystemResize` so X11, Wayland,
  and Windows all behave correctly.
- **Light/dark appearance settings** - the light palette is the first-run
  default, and the previous dark-teal palette remains available as Sombre.
  The choice is saved and applied to the editor, including its custom-painted
  timeline and title bar. Nunito is bundled for the interface; JetBrains Mono
  remains the typeface for timecodes and numeric labels.
- **Tabbed file bin** - Video / Audio / Images / Subs live side-by-side
  with live count badges. No hidden tabs; everything fits at any sane
  window width.
- **VideoPad-style tile selection** - darker inner tile + accent border +
  readable filename, instead of the old fade-to-invisible selection state.
- **Icon-only transport cluster** - Rewind / Play-Pause / End grouped in a
  bordered pill, monospace timecode next to it, Split / Merge / Delete /
  Crop tool buttons after the divider.
- **Primary teal Export button** - the only accent-tinted action in the
  bottom bar, so it's obvious what to click when the timeline's ready.
- **Teal playhead with glow** over a crisp `#0a1013` ruler, clip bodies in
  the dark-teal family, audio lanes in warm amber, chain chip in accent
  (linked) or red (unlinked). Waveforms rendered in teal for clip audio
  and amber for added audio.

**Subtitles that actually match on export**

- **SRT/VTT preview and burn-in are now 1:1.** Previously libass silently
  scaled SRTs up by ~2.5× on export (PlayRes 288 → output height) - no more
  guess-the-size-and-re-export loop. The exporter emits a full ASS file
  with `PlayResX` / `PlayResY` matching the output resolution, so a 36-px
  font in the Style dialog is 36 px in the exported video. ASS/SSA instead
  use the original script and its authored styling for burn-in.
- **Font picker** in the SRT/VTT Style dialog - Arial, Helvetica, Liberation Sans,
  DejaVu Sans, Roboto, Open Sans, Noto Sans, Inter, Verdana, Tahoma,
  Trebuchet MS, Georgia, Times New Roman, Courier New, Liberation Mono,
  JetBrains Mono, Impact, Comic Sans MS. The list is filtered to what's
  installed on the current system. `FontName` flows through to libass, so
  preview and export use the same typeface.
- **Outer-only outline** - the overlay is built from a `QPainterPath` with
  the outline drawn behind the fill layer, so glyph interiors stay solid
  (no more wireframe-looking text).

**Cross-platform build from Linux**

- New `scripts/build-windows-wine.sh` cross-builds `Setup.exe` and
  `Portable.exe` from a Linux host under Wine (installs Windows Python,
  PySide6, PyInstaller, and Inno Setup 6 into a dedicated prefix and
  drives the same Inno Setup script `build.ps1` uses). Native
  `build.ps1` on Windows is still the canonical path; the wine script is
  a convenience for Linux maintainers who want to ship a Windows
  artifact without leaving their desk.
- `faulthandler.enable()` is now guarded - fixes the `RuntimeError:
  sys.stderr is None` crash the PyInstaller `--windowed` portable hit on
  first launch.

---

## Features

### Timeline

- **Multi-clip video track** - drag any number of videos onto the timeline,
  place them at the cursor, snap to playhead / clip edges / t=0 while dragging.
  Overlaps auto-resolve to the right.
- **Unlimited audio tracks**
  - **Audio Track 1** - sits next to the clip audio; drop independent audio
    clips here to fill gaps between video clips.
  - **Audio Track 2 and beyond** - dedicated overlay lanes for sound effects,
    music, or anything you want mixed on top. A fresh empty lane auto-appears
    below the last used one so you always have a drop target.
- **Drag the teal playhead** anywhere on the ruler to scrub; click inside the
  tracks to move it too. Playhead-aware snapping while moving clips.
- **Region select / delete / crop / export** - shift-drag any time range; delete
  it (ripple), keep only it (crop-to-selection), or export just that slice.
- **Split at playhead** (`S`) - cut the clip under the playhead into two.
- **Per-clip trim handles** on the video row, with the right edge anchored so
  the trim feels like VideoPad. Thumbnails follow the trimmed range.
- **Drag the video/audio divider** to resize video vs. audio track heights
  without losing screen real estate.
- **Scroll wheel zooms** around the cursor; **shift+scroll** pans horizontally.
- **Undo** up to 80 steps (`Ctrl+Z`, `Ctrl+Y` to redo).

### Audio model

- **Linked clip audio** (teal) - plays locked to the video.
- **Unlink** (chain chip) → audio becomes **amber** and draggable along the
  audio row. The video moves independently; the audio's absolute position is
  preserved when you move the video.
- **Delete an unlinked clip's audio** with `Delete` - the track shows
  `(audio deleted - chain chip to restore)`; click the chain chip to bring it
  back.
- **Waveforms** are rendered from real peak data with linear interpolation at
  high zoom, not a scaled bitmap.
- **Multiple added-audio clips per lane** - drop as many as you want. Each is
  independently selectable, draggable, deletable, and keeps its natural
  duration (no loops, no stretches).

### Playback

- **Timer-driven playhead** - playback works over gaps (preview goes black and
  audio keeps going) and on audio-only timelines (no video clip required).
- **Dedicated player for unlinked audio** - plays at the offset, silent
  outside the shifted range.
- **Aux players resync on scrub** so moving the playhead during playback
  doesn't leave audio stuck on the old position.
- **Black preview in gaps** - the video item hides when the playhead isn't on
  any clip, instead of freezing on the last frame.

### Media bin

- **Drag files** directly from the OS anywhere on the window or timeline, or
  click into the empty-tab drop zone to open a file picker.
- **Placeholder thumbnails** show a play-triangle (video), speaker (audio),
  mountains (image), or CC glyph (subs) until the real thumb is extracted -
  tiles never look like bare text.
- **Delete** removes the asset and any clips/audios that used it.
- **Drag a bin tile onto the timeline** - video lands at the drop x, audio
  lands on the lane under the cursor.

### Editing

- **Crop tool** - toggle an overlay on the preview, drag corners/edges to
  size, drag inside to move, reset with one click. Exports respect the crop.
- **Clip properties dialog** (double-click a clip) - fine-tune speed
  (0.25×-4×), trim start / end with numeric input, or mute the clip.
- **Region context menu** (right-click) - delete, crop-to-selection, or export
  only the selected region.

### Subtitles

- **SRT / VTT import** - drop onto the Subs tab. Double-click a row to make
  it the active burn-in track.
- **ASS / SSA import and burn-in** - the original script is passed to
  libass for export, preserving its dialogue events and authored styling.
  Boitier Video Tool's live preview and Sync/Style controls are unavailable for these
  formats; pre-sync them in a subtitle editor.
- **Live preview** for SRT / VTT at the playhead, exactly matching what
  libass burns into the export (1:1 - same font, size, position, outline).
- **Style dialog** for SRT / VTT - font family (filtered to installed fonts),
  font size, text color, outline color, outline width, top / bottom position.
- **Sync dialog** for SRT / VTT - nudge the track by ± N ms; offset is baked
  into the generated ASS on export so preview and burn-in stay in lockstep.

### Export

- **MP4 (H.264 + AAC), MP4 (H.265), MKV, WebM (VP9 + Opus), MOV, AVI, GIF,
  MP3, WAV** - all driven from the same ffmpeg filtergraph.
- **Region export** - export only the selected range by piping the final map
  through `-ss` / `-t`.
- **Audio Track 1 + 2+ mix** - every added-audio clip is `atrim`'d to its own
  duration, `adelay`'d to its offset, `apad`'ed to the timeline length, then
  `amix`'d together. Optional "replace original audio" swap.
- **Subtitle burn-in** via libass: PlayRes-matched ASS generated for SRT/VTT;
  original source scripts used for ASS/SSA.
- **Live progress + ETA** from `ffmpeg -progress pipe:1` with EMA smoothing.
- **Bundled ffmpeg** - no separate install required in the release builds.

---

## Install a prebuilt release

Validated Boitier Video Tool artifacts are attached to the
[Boitier Video Tool Releases page](https://github.com/Boitier13/BOITIER-VIDEO-TOOL/releases)
after all CI and clean-runner checks pass:

| OS      | Artifact                                      | Notes                                        |
| ------- | --------------------------------------------- | -------------------------------------------- |
| Windows | `boitier-video-tool-<version>-Setup.exe`       | Inno Setup installer (Start Menu + Desktop)  |
| Windows | `boitier-video-tool-<version>-Portable.exe`    | Single-file, no install                      |
| Linux   | `Boitier-Video-Tool-<version>-x86_64.AppImage` | `chmod +x` and run                           |
| Linux   | `boitier-video-tool_<version>_amd64.deb`       | `sudo apt install ./boitier-video-tool_*.deb` |

`ffmpeg` and `ffprobe` are **bundled inside every artifact** - no additional
installs needed.

> **Windows SmartScreen** may warn on first launch because the exe isn't
> signed. Click **More info → Run anyway**.

### Mises à jour automatiques (Windows)

Les versions Windows installées et portables vérifient les releases stables
environ 12 secondes après le démarrage, puis une fois par jour. Une mise à jour
n’est téléchargée qu’après confirmation; l’installation et le redémarrage
demandent une seconde confirmation. L’installateur Inno Setup reste interactif
et aucune installation silencieuse n’est lancée. La nouvelle version doit
démarrer avec succès avant
que l’ancienne copie soit supprimée; sinon, elle est restaurée. Les builds de
développement et les versions non Windows n’effectuent pas de mise à jour.

Le journal de mise à jour ne contient ni URL ni secret. Comme les fichiers
temporaires, il reste dans le profil de l’utilisateur, séparé des fichiers du
programme. Chaque release
publiée inclut `latest.json`, avec la version, la taille et le SHA-256 des
exécutables Windows; la CI refuse de publier si ce manifeste manque.

---

## Keyboard + mouse cheatsheet

| Action                              | Shortcut                                |
| ----------------------------------- | --------------------------------------- |
| Play / pause                        | `Space`                                 |
| Next / previous frame               | `.` / `,`                               |
| Split at playhead                   | `S`                                     |
| Merge selected clip with next / previous | `M` / `Shift+M`                    |
| Jump to selected clip start / end   | `[` / `]`                               |
| Previous / next clip edge           | `Alt+,` / `Alt+.`                       |
| Jump to sequence start / end        | `Home` / `End`                          |
| Delete selected region / audio / clip | `Delete` / `Backspace`                |
| Undo / Redo                         | `Ctrl+Z` / `Ctrl+Y`                     |
| Exit crop mode                      | `Esc`                                   |
| Region-select                       | Shift-drag, or drag in empty timeline   |
| Seek                                | Click anywhere on the ruler, or drag    |
| Zoom in / out                       | Mouse wheel                             |
| Pan horizontally                    | Shift + wheel                           |
| Resize video vs. audio track heights | Drag the divider between them          |

---

## Running from source (Linux)

Python 3.10+. On Arch:

```bash
sudo pacman -S python pyside6 ffmpeg
python -m venv .venv
.venv/bin/pip install -r requirements.txt
PYTHONPATH=src .venv/bin/python -m cove_video_editor
```

On Debian / Ubuntu:

```bash
sudo apt install python3 python3-pyside6.qtwidgets ffmpeg
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
PYTHONPATH=src .venv/bin/python -m cove_video_editor
```

### Open a project from the command line

Run these examples from the repository checkout root (`PYTHONPATH=src` uses its
`src` directory). They use Linux/macOS shell syntax and were exercised only on
Linux. If you installed dependencies in the project venv, replace `python3`
with `.venv/bin/python`.

```bash
PYTHONPATH=src python3 -m cove_video_editor --project "/absolute/path/my project.coveproj"
PYTHONPATH=src python3 -m cove_video_editor --project="/absolute/path/my project.coveproj"
PYTHONPATH=src python3 -m cove_video_editor --help
```

Relative paths use the directory where you launch Boitier Video Tool. For a
filename starting with `-`, use the equals form: `--project=-draft.coveproj`.
Starting without arguments still works; each run starts a separate
Boitier Video Tool process. Qt options such as `-platform offscreen`,
`--platform offscreen` and `-style fusion` pass through.
Unknown options or stray arguments are rejected with exit code 2.

You can also use **Project -> Open Project...** in the GUI. **Save** updates the
open `.coveproj`; **Save As** creates a separate project file. Project files
reference the media sources and do not modify them.

---

## Running from source (Windows)

Python 3.10+ from [python.org](https://www.python.org/downloads/) (tick
**"Add python.exe to PATH"** during install).

```powershell
py -m venv .venv
.venv\Scripts\pip install -r requirements.txt

# ffmpeg via winget…
winget install Gyan.FFmpeg
# …or drop ffmpeg.exe + ffprobe.exe somewhere on PATH.

$env:PYTHONPATH = "src"
.venv\Scripts\python -m cove_video_editor
```

---

## Building Boitier Video Tool artifacts yourself

PyInstaller can't cross-compile natively, so the recipe depends on your host.
Both Linux scripts download ffmpeg automatically.

### Linux - AppImage + .deb

```bash
VERSION=2.6.2 bash scripts/build-release.sh
# Output in release/:
#   Boitier-Video-Tool-2.6.2-x86_64.AppImage
#   boitier-video-tool_2.6.2_amd64.deb
```

`SKIP_DEB=1 VERSION=2.6.2 bash scripts/build-release.sh` builds just the
AppImage.

### Windows - Setup.exe + Portable.exe (native)

Requires [Inno Setup 6](https://jrsoftware.org/isdl.php) (pre-installed on
GitHub Actions' `windows-latest`).

```powershell
.\build.ps1 -Version 2.6.2
# Output in release\:
#   boitier-video-tool-2.6.2-Setup.exe
#   boitier-video-tool-2.6.2-Portable.exe
```

### Windows - Setup.exe + Portable.exe (from Linux, via Wine)

`scripts/build-windows-wine.sh` reuses the legacy build-only prefix
`$HOME/.wine-covebuild` to preserve existing local setup. On first run it
provisions Python 3.12 for Windows, PySide6, Pillow, PyInstaller, and Inno
Setup 6; subsequent runs reuse those tools.

```bash
VERSION=2.6.2 bash scripts/build-windows-wine.sh
# Output in release/:
#   boitier-video-tool-2.6.2-Setup.exe
#   boitier-video-tool-2.6.2-Portable.exe
```

### Automated release via GitHub Actions

Push a tag matching `vX.Y.Z` (for example, `v2.6.2`) to run
`.github/workflows/release.yml`. The tag must match `pyproject.toml` and
`cove_video_editor.__version__`, and be greater than the latest published
release. CI reuses the unit/export smoke tests, builds both platforms, then
smoke-installs/starts the AppImage, `.deb`, Setup and Portable packages on fresh
runners. Only after every check passes does it publish a GitHub Release with
SHA-256 sidecars and a generated `latest.json` manifest for the Windows updater.

### Tests and clean-runner checks

`.github/workflows/tests.yml` runs on branch pushes and pull requests, testing
Python 3.10 and 3.12 on Ubuntu, plus the downloader and media-import tests on a
clean Windows runner. The Python 3.12 Ubuntu job also runs
`scripts/smoke-export-formats.py`, which exercises the supported export formats
against generated media and validates the results with `ffprobe`. Release builds
reuse this workflow before packaging; a separate pair of fresh runners smoke-test
the resulting Linux and Windows installers before the release is published.

For a local run, install FFmpeg and the Qt runtime libraries listed in the
workflow, then from the repository root:

```bash
python -m venv .venv
.venv/bin/python -m pip install -r requirements-test.txt
.venv/bin/python -m pip install -e .
QT_QPA_PLATFORM=offscreen PYTHONPATH=src .venv/bin/python -m pytest -q
QT_QPA_PLATFORM=offscreen PYTHONPATH=src .venv/bin/python scripts/smoke-export-formats.py
```

`requirements-test.txt` includes the application dependencies and `pytest`.
The source import path intentionally remains `cove_video_editor`; the installed
console command is `boitier-video-tool`.

---

## How it works

```
src/cove_video_editor/
├── __main__.py        entry point + theme install + FFmpeg backend selection
├── theme.py           centralized palette + QSS + font resolution
├── titlebar.py        frameless TitleBar widget + system-resize helper
├── app.py             MainWindow: players, timer-driven playback, undo, export glue
├── timeline_widget.py timeline canvas: ruler, video, audio lanes, chain chip
├── clip.py            Clip, AddedAudio, MediaAsset, SubtitleTrack + region ops
├── clip_bin.py        left-side media library with drag source
├── crop_overlay.py    draggable crop rect with rule-of-thirds guides
├── thumbnails.py      QThread workers for thumbnails + peak waveforms
├── exporter.py        ffmpeg filtergraph + ASS writer + progress loop
├── ffmpeg_utils.py    ffprobe wrapper + format table + binary resolution
├── downloader.py      yt-dlp download dialog + pinned binary verification
└── assets/            Boitier Video Tool runtime icon (legacy Cove asset retained)

boitier_icon.png                 Native package icon source

packaging/
├── installer.iss                  Inno Setup script
├── launcher.py                    PyInstaller entry point
├── yt-dlp-pins.json               pinned yt-dlp release + SHA-256 per platform
└── boitier-video-tool.desktop     Linux desktop entry

build.ps1                          Windows Setup.exe + Portable.exe builder
scripts/build-release.sh           Linux AppImage + .deb builder
scripts/build-windows-wine.sh      Windows builder from Linux via Wine
.github/workflows/tests.yml       Unit and multi-format export CI
.github/workflows/release.yml      Gated cross-platform release CI
```

Playback is driven by a `QTimer`; the main `QMediaPlayer` is a passive
renderer whose position is slaved to the timeline. A dedicated second player
handles unlinked-clip audio (shifted to the user's offset), and each added
audio clip has its own `QMediaPlayer` that plays in its range and pauses
outside it - so the playhead can scrub across gaps, audio-only spans, or
past the last video, with the preview going black.

Export is one ffmpeg invocation per job: each clip becomes an input, a
`filter_complex` graph trims / crops / scales / speed-adjusts / concatenates
them, and each audio track is placed with `atrim + adelay + apad` before
being `amix`'d with the clip audio (or replacing it). SRT/VTT cues are
re-materialized into a temp ASS file with `PlayResX/PlayResY` set to the
output resolution so `Fontsize` is in output pixels and matches the editor's
live preview. Native ASS/SSA scripts are copied intact into the export temp
directory; their stored sync offset is applied around the libass filter.
Progress is parsed from `ffmpeg -progress pipe:1`; ETA is
derived from elapsed time vs. completion percentage with an EMA smoother.

---

## Credits

- [Qt for Python (PySide6)](https://wiki.qt.io/Qt_for_Python) - UI toolkit.
- [FFmpeg](https://ffmpeg.org/) - every video frame, audio sample, and filter.
- [libass](https://github.com/libass/libass) (inside ffmpeg) - subtitle burn-in.
- [Inno Setup](https://jrsoftware.org/isinfo.php) - the `Setup.exe` installer.
- [Nunito](https://github.com/googlefonts/nunito) ([SIL Open Font License](src/cove_video_editor/assets/fonts/OFL.txt)) and [JetBrains Mono](https://www.jetbrains.com/lp/mono/) - bundled/interface typefaces.

---

## Licensing

- Boitier Video Tool is an independent derivative of Cove Video Editor, distributed under the retained **MIT** license in `LICENSE`; the original copyright notice remains intact.
- The bundled `ffmpeg` / `ffprobe` binaries are the **gyan.dev
  release-essentials** (Windows) and a pinned **FFmpeg-Builds/FFmpeg-Builds** GPL
  build (Linux; see `packaging/ffmpeg-pins.json`), both **GPLv3**. Boitier Video Tool
  shells out to these binaries
  rather than linking, so the app's MIT licensing stands. If you redistribute
  release artifacts, comply with the ffmpeg GPL terms - most commonly by
  keeping `FFMPEG-LICENSE.txt` alongside the binary and pointing recipients
  at [ffmpeg.org](https://ffmpeg.org/) for sources.

# Handoff — BOITIER VIDEO TOOL

## Current state

- Repository: `/home/user/BOITIER-VIDEO-TOOL`
- Branch: `arena/5e70c8ae-boitier-video-tool` (active; based on `ff09caef76e7fd01b7933c782595952237b02bed`)
- Worktree contains the current changes; they have not been committed or pushed.
- Work was completed in the user-selected order; stages 1–5 are implemented or reviewed. The GitHub-hosted workflow and clean-package runs are still pending.

## Completed work

### 1. BOITIER identity

- Updated application/window titles, user-facing project/subtitle text, Qt settings identity, launcher/package names, installers, desktop entry, and release artifacts to BOITIER VIDEO TOOL.
- Added a new BOITIER camera/play icon for the app and native packages. The old Cove icon remains in package data but is no longer selected as the app or installer icon.
- Preserved upstream attribution and the original `LICENSE` notice in `CONTRIBUTORS.md` and the README.
- Deliberately retained the internal Python package (`cove_video_editor`), project extension (`.coveproj`), and serialized project identifier (`cove-video-editor-project`) for compatibility. The legacy Wine build prefix also remains unchanged.
- Aligned local build-script version defaults with `pyproject.toml` (`2.5.0`). The README marks old release notes as inherited Cove history and omits the old-branded screenshot.

### 2–3. Automated tests, export smoke test, and clean package checks

- Added `requirements-test.txt` and `.github/workflows/tests.yml`. Branch pushes and pull requests run pytest on Ubuntu with Python 3.10 and 3.12; the Python 3.12 job also runs `scripts/smoke-export-formats.py` across the supported formats.
- Made the tests workflow reusable. The release workflow calls it before building packages.
- Added clean-runner release checks: Linux validates AppImage startup and installs/runs the `.deb`; Windows silently installs Setup and runs startup checks on both installed and Portable executables. GitHub Release creation is gated on those checks.
- These clean-runner workflows are configured but have **not yet run against this worktree**. No release package was built locally.

### 4. Documentation and handoff

- Updated README branding, artifact names, version examples, CI/release flow, compatibility notes, and local test/smoke commands.
- Replaced the obsolete audio-editing handoff with this project/status handoff.

### 5. Safe UI simplification review

- Shortened the subtitle-tab hint in `src/cove_video_editor/clip_bin.py`; the existing Sync and Style tooltips still explain SRT/VTT versus ASS/SSA behavior.
- Traced the hidden audio mix controls: they feed undo/redo snapshots, project save/load, live preview gain, and export-track construction. They are backing state, not dead UI, so they were retained.
- Confirmed the hidden crop controls are shown during crop editing, the export log is controlled by Details, and Show in folder is revealed only after a successful export. These are conditional affordances, not removable duplicates.
- No editing, export, audio, subtitle, or project behavior was removed or changed.

## Verification performed in this sandbox

- `117 passed` across `tests/test_branding_identity.py` and `tests/test_yt_dlp_packaging.py`.
- `python -m compileall -q src tests` passed.
- `bash -n scripts/build-release.sh scripts/build-windows-wine.sh` passed.
- Both GitHub workflow YAML files parsed; embedded Bash commands passed `bash -n`; workflow dependencies were checked so release publishing waits for both package validation jobs.
- `git diff --check` passed.
- The full Qt suite and export smoke test were not run locally: this sandbox lacks PySide6/`libGL.so.1` and FFmpeg. The only full-suite result currently available is the user-reported earlier Windows run (2,085 passed, 8 skipped, 13 subtests).

## Outstanding checks and standing constraint

- Run the configured GitHub Actions workflows on this branch, then verify clean-runner Linux and Windows packages before treating artifact validation as complete.
- Verify whether the application can migrate or read the previous Cove `QSettings` preferences; this compatibility check has not yet been run.
- The user explicitly directed that any function or logic whose deletion poses a risk must be kept. No coupled behavior was removed in stage 5; do not repeat the previously reverted deletion experiments in `clip.py`, `clip_bin.py`, or `exporter.py`.

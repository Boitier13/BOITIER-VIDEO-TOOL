"""Optional marker for identifying the last test before a native crash.

CI sets ``PYTEST_LAST_TEST_FILE`` so a separate workflow step can report the
active test when a Qt/C-extension segfault prevents pytest from writing JUnit.
Normal local runs do not create any files.
"""
from __future__ import annotations

import os
from pathlib import Path


def pytest_runtest_logstart(nodeid: str, location: tuple[str, int, str]) -> None:
    """Persist the current node id before its fixtures and test body run."""
    marker = os.environ.get("PYTEST_LAST_TEST_FILE")
    if marker:
        Path(marker).write_text(nodeid, encoding="utf-8")
    stage_file = os.environ.get("PYTEST_STARTUP_TIMER_STAGE_FILE")
    if stage_file:
        Path(stage_file).write_text(f"pytest-logstart: {nodeid}", encoding="utf-8")

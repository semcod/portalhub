"""Optional browser smoke test (skipped unless explicitly asked for).

The default suite stays fast, offline and dependency free. To run the real
browser checks:

    PORTALHUB_UI_SMOKE=http://127.0.0.1:18880/ python3 -m pytest tests/test_ui_smoke.py
"""

from __future__ import annotations

import importlib.util
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
BASE_URL = os.environ.get("PORTALHUB_UI_SMOKE", "")

pytestmark = pytest.mark.skipif(
    not BASE_URL,
    reason="set PORTALHUB_UI_SMOKE=http://127.0.0.1:18880/ to run the browser smoke test",
)


def test_browser_smoke_against_a_running_instance():
    if importlib.util.find_spec("playwright") is None:
        pytest.skip("playwright is not installed")
    if not (shutil.which("google-chrome") or shutil.which("chromium")):
        pytest.skip("no Chrome/Chromium on PATH")
    done = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "ui_smoke.py"), "--base-url", BASE_URL],
        capture_output=True, text=True, timeout=420, cwd=ROOT,
    )
    assert done.returncode == 0, done.stdout[-4000:] + done.stderr[-2000:]

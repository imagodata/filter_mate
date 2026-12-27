# -*- coding: utf-8 -*-
"""The Python the archive ships passes the flake8 plugins.qgis.org runs on it.

The archive of 5.2.0 was refused twice in two days for one line each time (E126 brought by #280, E501 by #295):
the check only ran when an archive was validated (``scripts/publish_qgis.py --validate-only``), days after the
line was merged. Here it runs with the unit tests, with the arguments of the validation itself.
"""
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import publish_qgis  # noqa: E402

# What scripts/prepare_plugin_zip.sh leaves out of an archive and holds Python.
LEFT_OUT = "tests,scripts,website,docs,knowledge,dist,build,logs,.git,.github,.claude,.serena,_bmad,_bmad-output,__pycache__,venv,.venv"


def _flake8():
    """The flake8 at hand: the one of this Python, else the one of the machine."""
    for command in ([sys.executable, "-m", "flake8"], [shutil.which("flake8") or ""], [shutil.which("python3") or "", "-m", "flake8"]):
        if not command[0]:
            continue
        try:
            if subprocess.run(command + ["--version"], capture_output=True, text=True, timeout=60).returncode == 0:
                return command
        except (OSError, subprocess.SubprocessError):
            continue
    return None


def test_the_python_of_the_archive_passes_the_flake8_of_the_validation():
    flake8 = _flake8()
    if flake8 is None:
        pytest.skip("no flake8 on this machine")
    run = subprocess.run(flake8 + publish_qgis.FLAKE8_ARGS + ["--exclude=" + LEFT_OUT, "."], cwd=ROOT,
                         capture_output=True, text=True, timeout=600)
    assert run.returncode in (0, 1), run.stderr[-2000:]
    found = [line for line in run.stdout.splitlines() if line.strip()]
    assert not found, "plugins.qgis.org would refuse the archive:\n  " + "\n  ".join(found[:40])

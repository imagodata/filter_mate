# -*- coding: utf-8 -*-
"""No Python package of a tree where the texts of the agent are in words (scripts/build_wheel.sh, publish_pypi.sh).

A version uploaded to PyPI cannot be taken back. Nothing is built nor sent here: uv and uvx are stand-ins that leave
a mark, and the trees are small ones."""
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

pytestmark = [pytest.mark.unit, pytest.mark.skipif(os.name == "nt" or not shutil.which("bash"), reason="bash")]

ROOT = Path(__file__).resolve().parents[2]


def _tree(tmp_path, *scripts, sizes=False):
    """A checkout with ``scripts`` of the repository and an agent of one file."""
    tree = tmp_path / "tree"
    (tree / "scripts").mkdir(parents=True)
    (tree / "core" / "agent").mkdir(parents=True)
    for name in scripts:
        shutil.copy(ROOT / "scripts" / name, tree / "scripts" / name)
    (tree / "metadata.txt").write_text("[general]\nversion=1.0.0\n", encoding="utf-8")
    (tree / "core" / "agent" / "system_prompt.py").write_text('TEXT = "in words"\n', encoding="utf-8")
    if sizes:
        (tree / "core" / "agent" / "served_sizes.json").write_text("{}", encoding="utf-8")
    subprocess.run(["git", "init", "-q"], cwd=tree, check=True)
    subprocess.run(["git", "add", "-A"], cwd=tree, check=True)
    return tree


def _run(tmp_path, script, *arguments):
    """``script`` with stand-ins for the builder and the uploader; what it answered, and whether one was called."""
    tools, mark = tmp_path / "tools", tmp_path / "called"
    tools.mkdir(exist_ok=True)
    for name in ("uv", "uvx"):
        (tools / name).write_text(f'#!/bin/sh\necho {name} >> "{mark}"\ncat metadata.txt >> "{mark}" 2>/dev/null\nexit 1\n', encoding="utf-8")
        (tools / name).chmod(0o755)
    env = {**os.environ, "PATH": f"{tools}{os.pathsep}{Path(sys.executable).parent}{os.pathsep}{os.environ['PATH']}",
           "PYPI_TOKEN": "not-a-token"}
    done = subprocess.run(["bash", str(script), *arguments], capture_output=True, text=True, env=env, check=False)
    return done, mark.exists()


@pytest.mark.parametrize("script, arguments", [
    ("build_wheel.sh", ()), ("publish_pypi.sh", ()), ("publish_pypi.sh", ("--dry-run",)),
    ("publish_pypi.sh", ("--test",)),
])
def test_a_tree_in_words_is_neither_built_nor_published(tmp_path, script, arguments):
    tree = _tree(tmp_path, script, "served_stubs.py")
    if script == "publish_pypi.sh":
        (tmp_path / "texts.json").write_text('{"texts": {}}', encoding="utf-8")
        arguments = (*arguments, "--served", str(tmp_path / "texts.json"))
    done, called = _run(tmp_path, tree / "scripts" / script, *arguments)
    assert done.returncode != 0 and not called, done.stdout + done.stderr
    assert "served_sizes.json" in done.stderr and "public_copy.py" in done.stderr
    assert not (tree / "dist").exists()


def test_the_public_repository_without_its_named_copy_is_refused_too(tmp_path):
    tree = _tree(tmp_path, "build_wheel.sh")
    done, called = _run(tmp_path, tree / "scripts" / "build_wheel.sh")
    assert done.returncode != 0 and not called and "nothing built" in done.stderr


def test_the_named_copy_of_the_public_repository_goes_to_the_builder(tmp_path):
    tree = _tree(tmp_path, "build_wheel.sh", sizes=True)
    done, called = _run(tmp_path, tree / "scripts" / "build_wheel.sh")
    assert called, done.stdout + done.stderr


def test_a_local_wheel_is_built_with_a_version_pypi_refuses(tmp_path):
    tree = _tree(tmp_path, "build_wheel.sh", "served_stubs.py")
    done, called = _run(tmp_path, tree / "scripts" / "build_wheel.sh", "--local")
    assert called and "version=1.0.0+local" in (tmp_path / "called").read_text(encoding="utf-8"), done.stderr
    assert (tree / "metadata.txt").read_text(encoding="utf-8").endswith("version=1.0.0\n")


def test_publishing_from_another_checkout_checks_that_one(tmp_path):
    tree = _tree(tmp_path, "served_stubs.py")
    (tmp_path / "texts.json").write_text('{"texts": {}}', encoding="utf-8")
    done, called = _run(tmp_path, ROOT / "scripts" / "publish_pypi.sh", "--from", str(tree), "--dry-run",
                        "--served", str(tmp_path / "texts.json"))
    assert done.returncode != 0 and not called and "served_sizes.json" in done.stderr

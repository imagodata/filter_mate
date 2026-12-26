# -*- coding: utf-8 -*-
"""What the plugin of FilterMate Cloud leaves in the repository (scripts/served_stubs.py, ``OUT_OF_CLOUD``), and what no
copy has: a server other applications connect to. tests/qgis_headless/check_cloud_build.py checks such a copy in QGIS.
"""
import importlib.util
import pathlib
import re

import pytest

from core.agent import served
from core.agent.shown_text import one_line

pytestmark = pytest.mark.unit

_ROOT = pathlib.Path(__file__).resolve().parents[3]
# The folders of the repository that are not the plugin.
_NOT_THE_PLUGIN = {"tests", "scripts", "docs", "website", "standalone", "build", "dist", "tools"}
_SERVER = re.compile(r"\b(QTcpServer|QLocalServer|QWebSocketServer|QHttpServer|HTTPServer|socketserver|uvicorn|fastapi|"
                     r"starlette|FastMCP)\b")


def _served_stubs():
    spec = importlib.util.spec_from_file_location("served_stubs_cloud_only", _ROOT / "scripts" / "served_stubs.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_repository_itself_is_the_full_copy():
    assert served.CLOUD_ONLY is False


def test_the_plugin_opens_no_server_for_other_applications():
    """Decided on 2026-12-26: neither the MCP server nor the REST API of before. The one listener left waits for the
    browser to come back from the sign-in, on this machine and for that time alone."""
    listening = set()
    for path in _ROOT.rglob("*.py"):
        parts = path.relative_to(_ROOT).parts
        if parts[0] in _NOT_THE_PLUGIN or any(part.startswith(".") for part in parts):
            continue
        if _SERVER.search(path.read_text(encoding="utf-8")):
            listening.add("/".join(parts))
    assert listening == {"adapters/agent/cloud_account.py"}


def test_a_text_shown_on_one_line():
    assert one_line("a\tb\n\x00c  d", 5) == "a b c"


def test_the_zip_leaves_out_what_stays_in_the_repository(tmp_path):
    stubs = _served_stubs()
    build = tmp_path / "filter_mate"
    kept = ["metadata.txt", "core/agent/providers/anthropic_messages.py", "core/agent/providers/filtermate_cloud.py",
            "core/agent/mcp_client.py", "skills/cartography/SKILL.md", "filtermate_api/__init__.py"]
    left = ["filtermate_api/README.md", "skills/cartography/evals.json"]
    for relative in kept + left:
        (build / relative).parent.mkdir(parents=True, exist_ok=True)
        (build / relative).write_text("x", encoding="utf-8")
    assert sorted(str(path.relative_to(build)) for path in stubs.out_of_cloud(build)) == left
    assert sorted(stubs.leave_out(build)) == left
    assert not stubs.out_of_cloud(build)
    assert all((build / relative).exists() for relative in kept)
    assert not any((build / relative).exists() for relative in left)


def test_every_module_left_out_exists_in_the_repository():
    """A path of OUT_OF_CLOUD that no longer exists is a module moved, whose new place would be zipped."""
    stubs = _served_stubs()
    assert all(list(_ROOT.glob(pattern)) for pattern in stubs.OUT_OF_CLOUD), [
        pattern for pattern in stubs.OUT_OF_CLOUD if not list(_ROOT.glob(pattern))]

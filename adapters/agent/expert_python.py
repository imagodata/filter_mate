# -*- coding: utf-8 -*-
"""Python code written by the model and run in QGIS: the expert mode of the chat, off by default.

The user turned it on in the settings, read the code in full in a dialog and said yes, each time
(``ui/controllers/agent_chat_controller.py``): only then does this run. The code runs on the main thread with the
rights of the user, can read and change anything QGIS and the account can, and is not undone with the turn. It is
written to the log before it runs. Nothing else of the plugin runs code a model wrote, and a recipe never
plays this (``chat_only``). What it prints, returns or raises goes back to the model, the home folder masked.
"""
from __future__ import annotations

import io
import logging
import traceback
from contextlib import redirect_stderr, redirect_stdout
from typing import Any, Dict

logger = logging.getLogger("FilterMate.agent")

MAX_CODE_CHARS = 20_000
MAX_OUTPUT_CHARS = 6_000


def _for_model(text: str) -> str:
    """The end of ``text``, without secrets nor the home folder (it names the user of this computer). Masked first: cut
    in the middle of the folder, the end of the name would leave."""
    from ...infrastructure.logging.redaction import mask_for_model
    text = mask_for_model(text)
    return text if len(text) <= MAX_OUTPUT_CHARS else "…" + text[-MAX_OUTPUT_CHARS:]


class _Printed(io.StringIO):
    """What the code prints; ``sys.stdout.close()`` in it does not take it away."""

    def close(self) -> None:
        pass


def run_code(code: str, purpose: str = "") -> Dict[str, Any]:
    """Run ``code``; what it printed, the value it left in ``result``, or the error it raised.

    Raises:
        ValueError: No code, too long, or FilterMate busy with another operation.
    """
    from qgis.core import QgsProject
    from ..public_api.operations import busy_reason
    if not code or not code.strip():
        raise ValueError("no code to run")
    if len(code) > MAX_CODE_CHARS:
        raise ValueError(f"{MAX_CODE_CHARS} characters of code at most")
    reason = busy_reason()
    if reason:
        raise ValueError(reason)
    try:
        from qgis.utils import iface
    except ImportError:
        iface = None
    logger.warning("Agent expert mode, code confirmed by the user, run now (%s):\n%s", purpose[:200], code)
    namespace: Dict[str, Any] = {"__name__": "__filtermate_agent__", "iface": iface, "project": QgsProject.instance()}
    printed, errors = _Printed(), _Printed()
    error, note = None, "Not undone with the turn: what the code changed stays as it is."
    with redirect_stdout(printed), redirect_stderr(errors):
        try:
            compiled = compile(code, "<agent code>", "exec")
            # Expert mode: the user turned it on, read this code in full and confirmed this very run.
            exec(compiled, namespace)  # nosec B102
        except SystemExit as left:  # sys.exit() ends the code, not the step: it would leave the chat busy
            if left.code is None or type(left.code) in (int, bool) and not left.code:
                note = "The code called sys.exit(): what comes after that call did not run. " + note
            else:
                error = traceback.format_exc(limit=6)
        except BaseException:  # its own error, for the model to read and correct
            error = traceback.format_exc(limit=6)
    result = namespace.get("result")
    answer: Dict[str, Any] = {"ok": error is None, "printed": _for_model(printed.getvalue())}
    if errors.getvalue():
        answer["stderr"] = _for_model(errors.getvalue())
    if error is not None:
        answer["error"] = _for_model(error)
    if result is not None:
        try:
            shown = repr(result)
        except BaseException as exc:  # a layer deleted by the code: it ran all the same
            shown = "(result cannot be shown: " + traceback.format_exception_only(type(exc), exc)[-1].strip() + ")"
        answer["result"] = _for_model(shown)
    answer["note"] = note
    return answer

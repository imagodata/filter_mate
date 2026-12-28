# -*- coding: utf-8 -*-
"""A test module's own view of ``sys.modules``.

Some test files put their own stand-ins of ``qgis`` in ``sys.modules`` to load a module of the plugin. Left
there, they were what every file collected afterwards imported, and tests passed or failed with the order of
the files. Such a file now takes them back::

    _SANDBOX = ModuleSandbox()
    _SANDBOX.open()
    ...  # install the stand-ins, load the module under test
    _SANDBOX.close()
    _stand_ins_during_tests = _SANDBOX.fixture()

``close`` puts ``sys.modules`` back as ``open`` found it, the modules of the plugin loaded in between included
(they hold references to the stand-ins), and the attributes set on the shared ``qgis`` mocks. The fixture puts
the file's entries back while its own tests run, then takes them out again.
"""
import os
import sys
from unittest.mock import NonCallableMock

import pytest

_PLUGIN_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
_TESTS = os.path.join(_PLUGIN_ROOT, "tests") + os.sep
_GONE = object()


def _is_qgis(name):
    return name in ("qgis", "sip") or name.startswith("qgis.")


def _taken_back(name, module):
    """Whether a module added in the meantime goes: a qgis one, a stand-in, or a module of the plugin."""
    if _is_qgis(name):
        return True
    if isinstance(module, NonCallableMock) or getattr(module, "__spec__", None) is None:
        return True
    origin = getattr(module, "__file__", None)
    if isinstance(origin, str):
        origin = os.path.abspath(origin)
        return origin.startswith(_PLUGIN_ROOT + os.sep) and not origin.startswith(_TESTS)
    return False


def _attributes():
    """What is set on the ``qgis`` modules: ``{name: (module, attributes, children of a mock)}``."""
    found = {}
    for name, module in list(sys.modules.items()):
        if module is not None and _is_qgis(name):
            children = dict(module._mock_children) if isinstance(module, NonCallableMock) else None
            own = {key: value for key, value in vars(module).items() if not key.startswith("_")}
            found[name] = (module, own, children)
    return found


def _set_attributes(state):
    for module, own, children in state.values():
        for key in [key for key in vars(module) if not key.startswith("_") and key not in own]:
            del vars(module)[key]
        vars(module).update(own)
        if children is not None:
            module._mock_children.clear()
            module._mock_children.update(children)


class ModuleSandbox:
    """The ``sys.modules`` entries of one test file, in place only between ``open`` and ``close``."""

    def __init__(self):
        self._mine = {}  # name -> module, or _GONE for one the file removed
        self._my_attributes = {}
        self._before = None

    def open(self):
        self._before = (dict(sys.modules), _attributes())
        for name, module in self._mine.items():
            if module is _GONE:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = module
        _set_attributes(self._my_attributes)

    def close(self):
        modules, attributes = self._before
        self._my_attributes = _attributes()
        for name, module in list(sys.modules.items()):
            if name not in modules:
                if _taken_back(name, module):
                    self._mine[name] = module
                    del sys.modules[name]
                    _forget_on_parent(name, module)
            elif modules[name] is not module:
                self._mine[name] = module
                sys.modules[name] = modules[name]
        for name, module in modules.items():
            if name not in sys.modules:
                self._mine[name] = _GONE
                sys.modules[name] = module
        _set_attributes(attributes)

    def fixture(self):
        """The module-scoped fixture that keeps the file's entries in place while its tests run."""
        @pytest.fixture(scope="module", autouse=True)
        def _stand_ins():
            self.open()
            yield
            self.close()
        return _stand_ins


def _forget_on_parent(name, module):
    """``from package import child`` reads the attribute of a package that stays: remove it too."""
    parent_name, _, child = name.rpartition(".")
    parent = sys.modules.get(parent_name)
    if parent is not None and vars(parent).get(child) is module:
        delattr(parent, child)

"""The action bar serves the two panels of a duo as one (ModulesController).

They work on the same choice, one exploring above, one filtering below, and the bar is there once: Filter applies what
waits in either, Unfilter takes back what both applied, and Undo and Redo walk their steps as one history, the two
steps of one Filter together. The history of each panel stays its own (``adapters/modules/runner.py``): a duo can be
parted at any time, and the banner of the panels window acts on one panel at a time.
"""
from __future__ import annotations

from qgis.PyQt.QtCore import QObject, QTimer

from ...core.modules import duos, model
from ...core.modules.apply_plan import settings
from ...core.modules.spatial import chooses

MOST_GROUPS = 50  # the steps made together that are kept: as many as the history of a panel (CrossOperationHistory)


class DuoActions(QObject):
    def __init__(self, panels):
        super().__init__(panels)
        self._panels = panels
        self._groups = []  # the steps one click made in both panels: {panel id: operation id}
        self._series = None  # a Filter under way on both: the panels left to run, what is known of each
        self._acting = False  # an Unfilter, an Undo or a Redo under way on both
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(0)
        self._timer.timeout.connect(self._advance)

    # --- the panels that act together -----------------------------------------------------------------------------

    def of(self, module_id, modules=None):
        """``module_id`` and the panel it makes a duo with, the upper one first; ``module_id`` alone without one."""
        mate = model.mate(self._panels.modules() if modules is None else modules, module_id)
        if not mate or self._panels.tab(mate) is None:
            return [module_id]
        pair = [module_id, mate]
        places = {module["id"]: module["place"] for module in (modules or self._panels.modules())}
        return sorted(pair, key=lambda name: places.get(name) != "top")

    @property
    def running(self):
        return self._series is not None or self._acting

    def steps(self, names):
        """What Undo and Redo of the bar take in the panels ``names``: the panels, in the order they are taken."""
        from ...adapters.modules import runner
        undo, redo = {}, {}
        for name in names:
            last, following = runner.steps(name)
            if last is not None:
                undo[name] = last.op_id
            if following is not None:
                redo[name] = following.op_id
        return duos.undone(undo, self._groups), duos.redone(redo, undo, self._groups)

    def operations(self, module_id):
        """The operations Undo, and Redo, of the bar take for the panel ``module_id`` and its mate, in that order."""
        from ...adapters.modules import runner
        undo, redo = self.steps(self.of(module_id))
        return tuple(runner.steps(name)[0] for name in undo), tuple(runner.steps(name)[1] for name in redo)

    def clicks(self, module_id):
        """How many times Undo, and Redo, can be clicked from here."""
        from ...adapters.modules import runner
        names = self.of(module_id)
        stacks = {name: runner.stacks(name) for name in names}
        return (duos.clicks({name: [op.op_id for op in found[0]] for name, found in stacks.items()}, self._groups, False),
                duos.clicks({name: [op.op_id for op in found[1]] for name, found in stacks.items()}, self._groups, True,
                            max((op.op_id for found in stacks.values() for op in found[0]), default=0)))

    # --- a button of the bar --------------------------------------------------------------------------------------

    def act(self, module_id, command):
        """``command`` of the bar, for the panel it serves and the one it opens with."""
        panels = self._panels
        key = model.section_key
        names = [name for name in self.of(module_id) if name == module_id or not panels._panel_editing(key(name))]
        if len(names) < 2 or panels._panel_editing(key(module_id)):
            return panels.run(module_id, command)
        if self.running or panels._feedback is not None or panels._confirming is not None:
            return None
        for name in names:
            panels.tab(name).flush()
        if command == "filter":
            return self._filter(names, module_id)
        if command == "unfilter":
            held = {module["id"]: module for module in panels.modules()}
            names = self._latest_first([name for name in names if held[name].get("applied")])
        else:
            undo, redo = self.steps(names)
            names = redo if command == "redo" else undo
        made, self._acting = {}, True
        try:
            for name in names:
                before = self._last(name)
                result = panels.run(name, command)
                if command == "unfilter" and self._last(name) not in (None, before):
                    made[name] = self._last(name)
                if result is None or result.error:
                    break  # it says why: the other one stays as it is
        finally:
            self._acting = False
        self._together(made)
        panels.refresh_status()
        return None

    def _last(self, name):
        from ...adapters.modules import runner
        step = runner.steps(name)[0]
        return step.op_id if step is not None else None

    def _latest_first(self, names):
        """A spatial filter holds its layers alone: what the other panel added since goes first."""
        return sorted(names, key=lambda name: self._last(name) or 0, reverse=True)

    def _together(self, made):
        if len(made) > 1:
            self._groups = (self._groups + [dict(made)])[-MOST_GROUPS:]

    # --- Filter ---------------------------------------------------------------------------------------------------

    def _filter(self, names, module_id):
        """The passes of the panels whose choices wait, one after the other; with none waiting, of those whose layers
        no longer hold their filter, else of the panel the bar serves, as its Filter alone."""
        from ...adapters.modules import runner
        panels = self._panels
        held = {module["id"]: module for module in panels.modules()}
        states = {name: runner.state_of(held[name], panels._project) for name in names}
        wanted = [name for name in names if self._waits(held[name])]
        wanted = wanted or [name for name in names if states[name] == "changed"]
        wanted = wanted or [module_id if panels.can_filter(held[module_id])
                            else next(name for name in names if name != module_id)]
        # A spatial filter takes its targets over: first, the conditions of the other panel are added to it.
        wanted.sort(key=lambda name: not any(row.get("kind") == "spatial" and row.get("on", True) and chooses(row)
                                             for row in held[name]["rows"]))
        self._series = dict(left=wanted, ran=[], made={}, mark=None,
                            standing=[name for name in names if states[name] == "applied"])
        self._advance()

    def _waits(self, module):
        panels = self._panels
        done = module.get("applied_settings", settings(dict(module, rows=[])))
        return done != settings(panels._picked(module, panels.tab(module["id"])))

    def over(self, canceled=False):
        """The operation of a panel, or its question on large targets, is over: the next one of the series."""
        if self._series is None:
            return
        if canceled:
            self._note()
            self._end()
        else:
            self._timer.start()

    def forget(self):
        """The panels are those of another project, or go with the dock."""
        self._timer.stop()
        self._series, self._groups = None, []

    def _note(self):
        """What the last pass of the series made: its step, undone with the others."""
        series = self._series
        if series["ran"]:
            name = series["ran"][-1]
            if self._last(name) not in (None, series["mark"]):
                series["made"][name] = self._last(name)

    def _advance(self):
        panels, series = self._panels, self._series
        if series is None:
            return
        if panels._closed or panels._loading:
            self.forget()
            return
        while True:
            if panels._feedback is not None or panels._confirming is not None:
                return  # ``over`` comes back here
            self._note()
            if not series["left"]:
                series["left"] = self._dropped(series)
            if not series["left"]:
                break
            name = series["left"].pop(0)
            if panels.tab(name) is None or panels._panel_editing(model.section_key(name)):
                continue
            series["ran"].append(name)
            series["mark"] = self._last(name)
            panels.run(name, "filter")
            if self._series is not series:
                return  # canceled meanwhile
        self._end()

    def _dropped(self, series):
        """The panels that filtered before the series, and whose conditions a spatial filter of the other one took off
        their layers: they are applied again, once."""
        from ...adapters.modules import runner
        held = {module["id"]: module for module in self._panels.modules()}
        return [name for name in series["standing"] if name in held and name not in series["ran"]
                and runner.state_of(held[name], self._panels._project) == "changed"]

    def _end(self):
        made, self._series = self._series["made"], None
        self._timer.stop()
        self._together(made)
        self._panels.refresh_status()

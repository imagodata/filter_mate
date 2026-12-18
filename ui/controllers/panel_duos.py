"""The action bar serves the two panels of a duo as one (ModulesController), and the two that show when each half of
the dock is chosen separately.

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

WAIT_MS, MOST_WAITS = 100, 50  # for the task of the first pass to leave the list of QGIS, before the second one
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

    def mates(self, modules=None):
        """``{section: section}`` both ways: the panels that work together now. The duos of the project; with the two
        halves of the dock chosen separately, the two panels that show (``DuoView.working``)."""
        pairs = model.duos(self._panels.modules() if modules is None else modules)
        mates = duos.both_ways({model.section_key(upper): model.section_key(lower) for upper, lower in pairs.items()})
        view = getattr(self._panels, "_view", None)
        return mates if view is None else view.working(mates)

    def of(self, module_id, modules=None):
        """``module_id`` and the panel it works with, the upper one first; ``module_id`` alone without one."""
        modules = self._panels.modules() if modules is None else modules
        mate = self.mates(modules).get(model.section_key(module_id), "")[len("module_"):]
        if not mate or self._panels.tab(mate) is None:
            return [module_id]
        places = {module["id"]: module["place"] for module in modules}
        return sorted([module_id, mate], key=lambda name: places.get(name) != "top")

    def duo(self, module_id):
        """``module_id`` and its mate, while they work together: what the buttons of the margin act on. Two panels
        that only show at the same time keep to their own layers there."""
        modules = self._panels.modules()
        names = self.of(module_id, modules)
        return names if model.mate(modules, module_id) in names else [module_id]

    def acting(self, module_id, modules=None):
        """The panels a button of the bar acts on: the panel it serves and its mate, unless one of them is edited."""
        key, editing = model.section_key, self._panels._panel_editing
        if editing(key(module_id)):
            return [module_id]
        return [name for name in self.of(module_id, modules) if name == module_id or not editing(key(name))]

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
        undo, redo = self.steps(self.acting(module_id))
        return tuple(runner.steps(name)[0] for name in undo), tuple(runner.steps(name)[1] for name in redo)

    def clicks(self, module_id):
        """How many times Undo, and Redo, can be clicked from here."""
        from ...adapters.modules import runner
        stacks = {name: runner.stacks(name) for name in self.acting(module_id)}
        return (duos.clicks({name: [op.op_id for op in found[0]] for name, found in stacks.items()}, self._groups,
                            False),
                duos.clicks({name: [op.op_id for op in found[1]] for name, found in stacks.items()}, self._groups, True,
                            max((op.op_id for found in stacks.values() for op in found[0]), default=0)))

    # --- a button of the bar --------------------------------------------------------------------------------------

    def act(self, module_id, command):
        """``command`` of the bar, for the panel it serves and the one it opens with."""
        panels = self._panels
        names = self.acting(module_id)
        if len(names) < 2:
            return panels.run(module_id, command)
        if self.running or panels._feedback is not None or panels._confirming is not None:
            return None
        for name in names:
            panels.tab(name).flush()
        if command == "filter":
            return self._filter(names, module_id)
        if command in ("unfilter", "reset"):
            held = {module["id"]: module for module in panels.modules()}
            names = self._latest_first([name for name in names if held[name].get("applied") or command == "reset"])
        else:
            undo, redo = self.steps(names)
            names = redo if command == "redo" else undo
        made, self._acting = {}, True
        try:
            for name in names:
                before = self._last(name)
                result = panels.run(name, command)
                if command in ("unfilter", "reset") and self._last(name) not in (None, before):
                    made[name] = self._last(name)
                if result is None or result.error:
                    break  # it says why: the other one stays as it is
        finally:
            self._acting = False
        self._together(made)
        panels.show_waiting(names)
        panels.refresh_status()
        return None

    def release(self, layer_ids, whole=False, names=None):
        """Some layers unfiltered, and no other: each panel that filters them takes its conditions back there.

        Args:
            whole: Nothing is left on them, whoever wrote it; else the filter they had before the panels stays.
            names: The panels; None for those the bar acts on.

        Returns:
            The ids of the layers these panels held; all of them, left as they are, while an operation is under way.
        """
        panels, asked = self._panels, set(layer_ids)
        if names is None:
            module_id = panels.active_id()
            names = self.acting(module_id) if module_id is not None else []
        if self.running or panels._feedback is not None or panels._confirming is not None:
            return asked
        held = {module["id"]: asked & set(module.get("applied") or ()) for module in panels.modules()}
        names = self._latest_first([name for name in names if held.get(name)])
        last = {layer_id: name for name in names for layer_id in held[name]}  # it clears what the others leave
        made, done, self._acting = {}, set(), True
        try:
            for name in names:
                before = self._last(name)
                result = panels.run(name, "unfilter", only=held[name], whole=[
                    layer_id for layer_id in held[name] if whole and last[layer_id] == name])
                if self._last(name) not in (None, before):
                    made[name] = self._last(name)
                done |= held[name]
                if result is None or result.error:
                    break  # it says why
        finally:
            self._acting = False
        self._together(made)
        panels.show_waiting(names)
        panels.refresh_status()
        return done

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
        self._series = dict(left=wanted, ran=[], made={}, mark=None, noted=False, waits=0,
                            standing=[name for name in names if states[name] == "applied"])
        self._advance()

    def _waits(self, module):
        panels = self._panels
        done = module.get("applied_settings", settings(dict(module, rows=[])))
        return done != settings(panels._picked(module, panels.tab(module["id"])))

    def over(self, canceled=False):
        """The operation of a panel, or its question on large targets, is over: the next one of the series.

        Args:
            canceled: Canceled, refused or failed: the other panel does not filter alone, the panel says why.
        """
        if self._series is None:
            return
        self._note()
        if canceled:
            self._end()
        else:
            self._timer.start(0)

    def forget(self):
        """The panels are those of another project, or go with the dock."""
        self._timer.stop()
        self._series, self._groups = None, []

    def _note(self):
        """What the last pass of the series made: its step, undone with the others. Once for each pass: when it is
        over, since a pass the panel asks by itself may follow before the next one of the series."""
        series = self._series
        if series["ran"] and not series["noted"]:
            series["noted"] = True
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
            if series["ran"] and panels._filtering_busy() and series["waits"] < MOST_WAITS:
                series["waits"] += 1
                self._timer.start(WAIT_MS)  # refused now, the pass would leave the duo half filtered
                return
            name = series["left"].pop(0)
            if panels.tab(name) is None or panels._panel_editing(model.section_key(name)):
                continue
            series["ran"].append(name)
            series["mark"], series["noted"] = self._last(name), False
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
        self._panels.show_waiting(list(made))
        self._panels.refresh_status()

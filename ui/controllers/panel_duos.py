"""The action bar serves the two panels of a duo as one (ModulesController), and the two that show when each half of
the dock is chosen separately.

They work on the same choice, one exploring above, one filtering below, and the bar is there once: Filter applies what
waits in either, Unfilter takes back what both applied. Undo and Redo walk the steps of every panel as one history,
whichever is open, the two steps of one Filter together: the panels of a project filter the same layers, and the last
filter could not be taken back from the panel gone to (2026-12-17). The history of each panel stays its own
(``adapters/modules/runner.py``): a duo can be parted at any time, and the banner of the panels window acts on one
panel at a time.
"""
from __future__ import annotations

from qgis.PyQt.QtCore import QCoreApplication, QObject, QTimer

from ...core.domain.history_timeline import UNFILTER_KEY
from ...core.modules import duos, model
from ...core.modules.apply_plan import follows, pass_order, settings

WAIT_MS, MOST_WAITS = 100, 50  # for the task of the first pass to leave the list of QGIS, before the second one
MOST_GROUPS = 50  # the steps made together that are kept: as many as the history of a panel (CrossOperationHistory)


def _tr(text):
    return QCoreApplication.translate("Modules", text)


class DuoActions(QObject):
    def __init__(self, panels):
        super().__init__(panels)
        self._panels = panels
        # The steps one click made: {panel id: operation id}, with what the Unfilter button did for the layers no panel
        # held ({UNFILTER_KEY: operation id})
        self._groups = []
        self._lot = None  # the pass a panel asked by itself: (panel, its last step before, the steps of the gesture)
        self._newest = (0.0, 0)  # the newest operation of a panel seen so far (``history_timeline.made_at``)
        self._marks = {}  # for each operation undone, the newest one known when it was (``redo_marks``)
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

    def of(self, module_id, modules=None, mates=None):
        """``module_id`` and the panel it works with, the upper one first; ``module_id`` alone without one.
        ``mates``: what ``mates(modules)`` said, for a caller that asks for every panel."""
        modules = self._panels.modules() if modules is None else modules
        mate = (self.mates(modules) if mates is None else mates).get(model.section_key(module_id), "")[len("module_"):]
        if not mate or self._panels.tab(mate) is None:
            return [module_id]
        places = {module["id"]: module["place"] for module in modules}
        return sorted([module_id, mate], key=lambda name: places.get(name) != "top")

    def duo(self, module_id, modules=None, mates=None):
        """``module_id`` and its mate, while they work together: what the buttons of the margin act on. Two panels
        that only show at the same time keep to their own layers there."""
        modules = self._panels.modules() if modules is None else modules
        names = self.of(module_id, modules, mates)
        return names if model.mate(modules, module_id) in names else [module_id]

    def acting(self, module_id, modules=None):
        """The panels a button of the bar acts on: the panel it serves and its mate, unless one of them is edited."""
        key, editing = model.section_key, self._panels._panel_editing
        if editing(key(module_id)):
            return [module_id]
        return [name for name in self.of(module_id, modules) if name == module_id or not editing(key(name))]

    def walked(self, module_id=None, modules=None):
        """The panels whose steps Undo and Redo walk: all of them, but those being edited; ``module_id`` alone when it
        is the one edited."""
        key, editing = model.section_key, self._panels._panel_editing
        if module_id is not None and editing(key(module_id)):
            return [module_id]
        modules = self._panels.modules() if modules is None else modules
        return [module["id"] for module in modules
                if self._panels.tab(module["id"]) is not None and not editing(key(module["id"]))]

    @property
    def running(self):
        return self._series is not None or self._acting

    def _stacks(self, names):
        """``({panel: operations applied}, {panel: operations to redo})``, the one to take first last. An operation
        undone before another step was made, in a panel, in the dock or by Unfilter, is not to redo, as in a single
        history, even once that step is undone too (``history_timeline.lost_for_redo``): its panel keeps it, for the
        banner of the panels window. Every panel is read, those being edited too: one of their operations undone stays
        lost while they are."""
        from ...adapters.modules import runner
        from ...core.domain.history_timeline import lost_for_redo, redo_marks, step_key
        stacks = {name: runner.stacks(name) for name in {*names, *(module["id"] for module in self._panels.modules())}}
        done = [op for applied, _following in stacks.values() for op in applied]
        undone = [op for _applied, following in stacks.values() for op in following]
        self._newest, self._marks = redo_marks(done, undone, self._newest, self._marks)
        lost = lost_for_redo(done, undone, self._marks) | self._lost_elsewhere()
        return ({name: [op.op_id for op in stacks[name][0]] for name in names},
                {name: [op.op_id for op in stacks[name][1] if step_key(op) not in lost] for name in names})

    def _lost_elsewhere(self):
        """What Redo lost in the one history of the panels, the dock and Unfilter (``HistoryController.redo_lost``):
        an operation of a panel undone before a filter of the dock or a click on Unfilter."""
        lost = getattr(self._history(), "redo_lost", None)
        try:
            return lost() if callable(lost) else frozenset()
        except Exception:  # whatever a history raises: the panels keep to their own steps, as before
            return frozenset()

    def steps(self, names):
        """What Undo and Redo of the bar take in the panels ``names``: the panels, in the order they are taken."""
        done, undone = ({name: stack[-1] for name, stack in stacks.items() if stack} for stacks in self._stacks(names))
        return duos.undone(done, self._groups), duos.redone(undone, done, self._groups)

    def operations(self, module_id=None):
        """The operations Undo, and Redo, of the bar take from the panel ``module_id``, in that order."""
        from ...adapters.modules import runner
        undo, redo = self.steps(self.walked(module_id))
        return tuple(runner.steps(name)[0] for name in undo), tuple(runner.steps(name)[1] for name in redo)

    def clicks(self, module_id=None):
        """How many times Undo, and Redo, can be clicked from here."""
        done, undone = self._stacks(self.walked(module_id))
        return (duos.clicks(done, self._groups, False),
                duos.clicks(undone, self._groups, True, max((op for stack in done.values() for op in stack), default=0)))

    # --- the steps of one click, in the panels and by the Unfilter button -----------------------------------------

    def marks(self):
        """The last step of each panel, now: what ``together_since`` reads the steps made since from."""
        return {module["id"]: self._last(module["id"]) for module in self._panels.modules()}

    def together_since(self, marks, also=None):
        """The steps the panels made since ``marks``, one for each, are those of one click: Undo and Redo take them
        together, whatever made them (« Clear » of the band: one « Reset all » for each duo).

        Args:
            also: What the same click did out of the panels: ``{UNFILTER_KEY: operation id}``.
        """
        made = {name: last for name, last in self.marks().items() if last not in (None, marks.get(name))}
        self._together({**made, **(also or {})})

    def made_with(self, key, op_id):
        """``{panel: operation id}``: the steps the click that made the operation ``op_id`` of the history ``key``
        (``UNFILTER_KEY``) made in the panels."""
        group = next((group for group in self._groups if op_id is not None and group.get(key) == op_id), {})
        return {name: step for name, step in group.items() if name != key}

    def ready_with(self, key, op_id):
        """Whether Undo or Redo of the operation ``op_id`` of the history ``key`` can go on to the steps of the panels
        made with it (``take_with``): none, or no panel at work. Said when not: half a click would be taken."""
        if not self.made_with(key, op_id) or not self._panels.working():
            return True
        from ...infrastructure.feedback import show_warning
        show_warning(_tr("Wait for filtering to finish."))
        return False

    def take_with(self, key, op_id, undo):
        """Undo (``undo``) or Redo of the steps of the panels made by the same click as the operation ``op_id`` of the
        history ``key``, just undone (redone) by its own history (``HistoryController._take_unfilter``): those that are
        the next one of their panel, and that Redo did not lose.

        Returns:
            ``[(operation id, its words)]`` of the steps taken.
        """
        group = self.made_with(key, op_id)
        if not group or self.running or self._panels.working():
            return []
        walked = [name for name in self.walked() if name in group]
        done, undone = self._stacks(walked)
        tops = {name: stack[-1] for name, stack in (done if undo else undone).items() if stack}
        names = sorted((name for name in walked if tops.get(name) == group[name]), key=group.__getitem__, reverse=undo)
        for name in names:
            self._panels.tab(name).flush()
        said, _whole, left = self._walk(names, "undo" if undo else "redo")
        self._panels.show_waiting(names)
        self._panels.refresh_status()
        self.say_steps(names, "undo" if undo else "redo", [], left)  # what it took, the caller says with the click
        return said

    def joined(self, key, module_id=None):
        """The operations of the history ``key`` that Undo, and Redo, of a step of the panels takes with it: counted
        once, with that step (``HistoryController._unfilter_focus``). ``module_id``: the panel the bar serves, whose
        steps alone are walked while it is edited (``walked``, as ``clicks`` counts them)."""
        if not any(key in group for group in self._groups):
            return set(), set()
        found = []
        for stacks in self._stacks(self.walked(module_id)):
            held = {(name, step) for name, stack in stacks.items() for step in stack}
            found.append({group[key] for group in self._groups
                          if key in group and any(pair in held for pair in group.items())})
        return tuple(found)

    def said_with(self, key, op_id, undo):
        """The words of the steps of the panels that Undo (``undo``) or Redo of the operation ``op_id`` of the history
        ``key`` takes with it (``take_with``), as they were made: the tooltip of the button says the whole click."""
        from ...adapters.modules import runner
        group = self.made_with(key, op_id)
        walked = [name for name in self.walked() if name in group]
        tops = {name: stack[-1] for name, stack in self._stacks(walked)[not undo].items() if stack}
        steps = [step for name in walked if tops.get(name) == group[name]
                 for step in (runner.steps(name)[not undo],) if step is not None and step.op_id == group[name]]
        return [step.description for step in sorted(steps, key=lambda step: step.op_id)]

    def click_of(self, key, op_ids):
        """The operation of the history ``key`` (its id) made by the click that made one of the steps ``op_ids`` of
        the panels; None when no click made both."""
        ids = set(op_ids)
        return next((group[key] for group in self._groups
                     if key in group and ids & {step for name, step in group.items() if name != key}), None)

    def _walk(self, names, command):
        """Undo or Redo (``command``) of one step in each of the panels ``names``, in that order.

        Returns:
            ``[(operation id, its words)]`` of the steps that changed a layer, whether every panel took its own: it
            stops at the first one that refuses, which says why, and the others stay as they are; and what those out of
            view say of the layers left as they are or of that refusal (``_left``).
        """
        from ...adapters.modules import runner
        said, whole, left, self._acting = [], True, [], True
        try:
            for name in names:
                step = runner.steps(name)[command == "redo"]
                result = self._panels.run(name, command)
                if result is not None and getattr(result, "done", None) and step is not None:
                    said.append((step.op_id, step.description))
                left += self._left(name, result)
                if result is None or result.error:
                    whole = False
                    break
        finally:
            self._acting = False
        return said, whole, left

    def _left(self, name, result):
        """What the panel ``name`` says under its rows of a step it refused, or took without some of its layers, after
        its title; nothing for a panel in view."""
        if result is None or not (result.error or getattr(result, "skipped", None)) or self._seen(name):
            return []
        from ...infrastructure.wording import labelled
        tab = self._panels.tab(name)
        text, error = tab.status() if tab is not None else ("", False)
        title = next((module["title"] for module in self._panels.modules() if module["id"] == name), "")
        return [labelled(title, text)] if text and error else []

    def say_steps(self, names, command, said, left):
        """The message bar says what Undo or Redo of the panels ``names`` took (``said``), when the user sees none of
        them, and what those out of view left or refused (``left``): a panel in view says it under its rows."""
        if any(self._seen(name) for name in names):
            said = []
        if not (said or left):
            return
        from ...infrastructure.feedback import show_success, show_warning
        from ...core.domain.compare_states import together
        from ...infrastructure.wording import labelled
        text = (_tr("Undone: {}") if command == "undo" else _tr("Done again: {}")).format(
            together((words for _id, words in sorted(said)), labelled)) if said else ""
        (show_warning if left else show_success)(" · ".join([*([text] if text else []), *left]))

    def undo_alone(self, name):
        """Undo of the last step of one panel, from the history panel: what ``run`` gives, said as by the bar."""
        from ...adapters.modules import runner
        if self._panels.working():
            from ...infrastructure.feedback import show_warning
            show_warning(_tr("Wait for filtering to finish."))
            return None
        step, result = runner.steps(name)[0], self._panels.run(name, "undo")
        done = result is not None and getattr(result, "done", None) and step is not None
        self.say_steps([name], "undo", [(step.op_id, step.description)] if done else [], self._left(name, result))
        return result

    def _history(self):
        """The one history of the dock (``HistoryController``), None without it."""
        history = getattr(getattr(self._panels, "_dock", None), "_history_controller", None)
        return history() if callable(history) else None

    def _unfilter_follows(self, steps, undo, said):
        """The click on Unfilter that made ``steps`` (``{panel: operation id}``, just undone or redone) with an
        operation of its own follows them (``HistoryController.take_unfilter_of``), and says them all. True when it
        did."""
        click = self.click_of(UNFILTER_KEY, steps.values())
        take = getattr(self._history(), "take_unfilter_of", None)
        if click is None or not callable(take):
            return False
        try:
            return take(click, undo, tuple(text for _id, text in sorted(said))) is True
        except Exception:  # whatever a history raises: the steps of the panels are taken, the click goes on next
            return False

    # --- a button of the bar --------------------------------------------------------------------------------------

    def act(self, module_id, command):
        """``command`` of the bar, for the panel it serves and the one it opens with; Undo and Redo, for them all
        (``walked``), with EXPLORING and FILTERING open too (``module_id`` None)."""
        from ...adapters.modules import runner
        panels, steps = self._panels, command in ("undo", "redo")
        names = self.walked(module_id) if steps else self.acting(module_id)
        if not names:
            return None
        if len(names) < 2 and not steps:
            return panels.run(names[0], command)
        if self.running or panels._feedback is not None or panels._confirming is not None:
            from ...infrastructure.feedback import show_warning
            show_warning(_tr("Wait for filtering to finish."))  # the bar is off then: Ctrl+Z, Ctrl+Y
            return None
        if steps:
            # One panel alone too: what it would redo may be lost (``_stacks``). Only the panels taken flush what their
            # controls still hold: the others are left as they are.
            undo, redo = self.steps(names)
            names = redo if command == "redo" else undo
        for name in names:
            panels.tab(name).flush()
        if command == "filter":
            return self._filter(names, module_id)
        made, said, told, left = {}, [], False, []
        if steps:
            taken = {name: step.op_id for name in names
                     for step in (runner.steps(name)[command == "redo"],) if step is not None}
            said, whole, left = self._walk(names, command)
            if whole:  # a panel that refused says why: the rest of the click stays for the next one
                told = self._unfilter_follows(taken, command == "undo", said)
        else:
            held = {module["id"]: module for module in panels.modules()}
            names = self._latest_first([name for name in names if held[name].get("applied") or command == "reset"])
            self._acting = True
            try:
                for name in names:
                    before = self._last(name)
                    result = panels.run(name, command, released=self._released(held, names, name))
                    if self._last(name) not in (None, before):
                        made[name] = self._last(name)
                    if result is None or result.error:
                        break  # it says why: the other one stays as it is
            finally:
                self._acting = False
        self._together(made)
        panels.show_waiting(names)
        panels.refresh_status()
        self._ask_bar()
        self.say_steps(names, command, [] if told else said, left)
        return None

    def _seen(self, name):
        """Whether the user sees the panel ``name``, in the dock or in a zone of the panels window."""
        tab = self._panels.tab(name)
        return tab is not None and (tab.isVisible() or any(view[1].isVisible() for view in tab._views.values()))

    def release(self, layer_ids, whole=False, names=None):
        """Some layers unfiltered, and no other: each panel that filters them takes its conditions back there.

        Args:
            whole: Nothing is left on them, whoever wrote it; else the filter they had before the panels stays. Some
                of them alone: their ids (UnfilterMenuController._release, a block of the panels window that keeps
                the filter of another one on the others).
            names: The panels; None for those the bar acts on.

        Returns:
            The ids of the layers these panels held; all of them, left as they are, while an operation is under way.
        """
        panels, asked = self._panels, set(layer_ids)
        if names is None:
            module_id = panels.active_id()
            names = self.acting(module_id) if module_id is not None else []
        if self.running or panels._feedback is not None or panels._confirming is not None:
            from ...infrastructure.feedback import show_warning
            show_warning(_tr("Wait for filtering to finish."))  # nothing unfiltered: said, not silent
            return asked
        modules = {module["id"]: module for module in panels.modules()}
        held = {name: asked & set(module.get("applied") or ()) for name, module in modules.items()}
        # A panel without its page takes nothing back: its layers are left to the button
        names = self._latest_first([name for name in names if held.get(name) and panels.tab(name) is not None])
        last = {layer_id: name for name in names for layer_id in held[name]}  # it clears what the others leave
        wholes = asked if whole is True else set(whole or ()) & asked
        made, done, self._acting = {}, set(), True
        try:
            for index, name in enumerate(names):
                before = self._last(name)
                result = panels.run(name, "unfilter", only=held[name], whole=[
                    layer_id for layer_id in held[name] if layer_id in wholes and last[layer_id] == name],
                    released=self._released(modules, names, name))
                if self._last(name) not in (None, before):
                    made[name] = self._last(name)
                entire = held[name] <= wholes
                if result is None or result.error and not entire:
                    # Being edited, or it failed where its own conditions were asked for: it said why, and its layers
                    # stay as they are. So do those of the panels left when the filter that was there before them was
                    # to stay: the button would clear it too; not those to be left with no filter, it clears them
                    stay = set().union(*(held[other] for other in ([name] if entire else names[index:])))
                    done |= stay if result is None else stay - wholes
                    break
                if result.error:
                    break  # nothing was to be left on them: the button takes its layers, and says how that went
                done |= held[name]
        finally:
            self._acting = False
        self._together(made)
        panels.show_waiting(names)
        panels.refresh_status()
        self._ask_bar()
        return done

    def _ask_bar(self):
        """Undo and Redo of the bar are read again, now that nothing is under way here: with EXPLORING and FILTERING
        open they are the app's to set, which read them while the panel worked (``ModulesController._release``) and
        left them off (``FilterMateDockWidget.show_panel_steps_state``)."""
        request = getattr(getattr(self._panels, "_dock", None), "undoRedoStateRequested", None)
        if request is not None:
            request.emit()

    def _last(self, name):
        from ...adapters.modules import runner
        step = runner.steps(name)[0]
        return step.op_id if step is not None else None

    @staticmethod
    def _released(modules, names, name):
        """What the other panels of one click (``names``) held before it, read before the first of them: Unfilter of
        ``name`` never puts back what they take back with it, whichever goes first (``runner.unfilter``)."""
        return {other: model._copy(modules[other].get("applied") or {}) for other in names if other != name}

    def _latest_first(self, names):
        """A spatial filter holds its layers alone: what the other panel added since goes first."""
        return sorted(names, key=lambda name: self._last(name) or 0, reverse=True)

    def _together(self, made):
        """``made`` (``{panel: operation id}``) are the steps of one click. What it holds of a smaller group is in it
        now: « Clear » resets several duos, each of which grouped its own two steps."""
        if len(made) > 1:
            pairs = set(made.items())
            kept = [group for group in self._groups if not pairs & set(group.items())]
            self._groups = (kept + [dict(made)])[-MOST_GROUPS:]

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
        # A spatial filter that reads what the other panel keeps goes after its pass, even with nothing new of its own
        wanted += [name for name in names if name not in wanted and panels.can_filter(held[name])
                   and any(follows(held[name]["rows"], held[other]["rows"]) for other in wanted)]
        # A spatial filter takes its targets over: first, the conditions of the other panel are added to it.
        wanted = pass_order(wanted, {name: held[name]["rows"] for name in wanted})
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
        lot, self._lot = self._lot, None
        if lot is not None:
            name, mark, made = lot
            if self._last(name) not in (None, mark):
                made[name] = self._last(name)
                self._together(made)
        if self._series is None:
            return
        self._note()
        if canceled:
            self._end()
        else:
            self._timer.start(0)

    def asked(self, name, made):
        """The panel ``name`` starts a pass it asked by itself. ``made``: the steps of the passes of the same gesture
        (``{panel: operation id}``; a choice the card of the other panel follows asks for the pass of both), that
        Undo takes back together; None for a pass alone, and when no pass started after all."""
        self._lot = None if made is None else (name, self._last(name), made)

    def lot(self, name):
        """The steps of the gesture the pass of ``name`` under way belongs to (``asked``), None without one."""
        return self._lot[2] if self._lot is not None and self._lot[0] == name else None

    def forget(self):
        """The panels are those of another project, or go with the dock."""
        self._timer.stop()
        self._series, self._groups, self._lot = None, [], None
        self._newest, self._marks = (0.0, 0), {}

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
        self._ask_bar()

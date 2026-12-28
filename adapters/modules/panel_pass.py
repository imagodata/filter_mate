"""Filtrer: the widgets of a panel in their order, as one undoable pass.

A field widget writes its condition into the filter of its layer; a spatial filter runs on FILTERING's native engine
(one task at a time, the next step starts when it is over). The pass starts from the state each layer had before the
panel, and puts every layer back when a step fails.
"""
import logging
from types import MappingProxyType
from typing import Callable, Collection, Mapping, Optional, Sequence

from ...core.agent.widgets import conjuncts, recomposed
from ...core.modules import choosers, kinds, model
from ...core.modules.apply_plan import FieldStep, SpatialStep, settings, steps
from ...core.modules.cross import fingerprint
from ...core.modules.pass_state import pass_base, starting_point
from ...core.modules.spatial import filtering_settings, replacing
try:
    from ...filtermate_core.domain.source_capability import classify_layer
except ImportError:  # loaded outside the plugin package (unit tests)
    from filtermate_core.domain.source_capability import classify_layer
from ..agent import agent_widgets
from ..native_filter.choice import REFUSED_KEEPS_NOTHING, REFUSED_WEB_SERVICE, read_choice
from ..native_filter.parameters import (
    NOT_LAUNCHED_CLOSING, NOT_LAUNCHED_EDITS, NOT_LAUNCHED_GONE, native_filter_parameters,
)
from ..public_api import operations
from ..qgis.coverage_layers.snapshots import restore_snapshot
from . import layer_filter, pick_expression, runner
from .rows import WEB_SERVICE_SOURCE
from .store import layer_of, read_modules

logger = logging.getLogger("FilterMate.Modules")

GONE = "Its layer is no longer in the project."
CHANGED = "Changed since, left as is."
# Why a layer linked to those of the choices does not follow them
TOO_MANY_KEYS = "Too many linked features to write in its filter."
LINKED_EDITED = "It is being edited."
LINKED_PROTECTED = "It is protected from the agent."
# The errors of a pass, translated where they are shown (ModulesController._words).
CANCELED = "Canceled."
LAYERS_CHANGED = "The project layers changed during filtering."
EDITING = "Save or discard the edits of these layers before filtering: {}"
NOT_READY = "FilterMate has not read the layer {} yet: filter again in a moment."
PROTECTED = "The agent cannot filter the layers you protected from it: {}. Click Filter to do it yourself."
# A provider kept the filter a layer had: the reasons follow, translated where they are shown (ModulesController).
REFUSED = "The filter was refused: "
# Why a choice cannot filter, in the words the panel and FILTERING already say it with.
KEEPS_NOTHING = "The selection of '{0}' keeps no feature: nothing was filtered."
REFUSALS = {REFUSED_WEB_SERVICE: WEB_SERVICE_SOURCE, REFUSED_KEEPS_NOTHING: KEEPS_NOTHING}
# Why the expression of a list is not written in the filter of its layer (pick_expression), in the words the filter
# of the targets and the lists already say it with
NO_KEY = ("{0}: no unique key field, its features cannot be listed in its filter (a web service, or a virtual layer "
          "without a unique id column).")
TOO_MANY_LISTED = "This layer has too many features to list them."
UNWRITTEN = {pick_expression.KEEPS_NOTHING: KEEPS_NOTHING, pick_expression.NO_KEY: NO_KEY,
             pick_expression.TOO_MANY: TOO_MANY_LISTED}
# Why FilterMateApp.run_native_filter launched no step (its ``native_filter_refusal``); FilterMate is busy otherwise.
# The dialog of the layers in edit mode canceled is the user's own choice: said as a cancel, not an error.
NOT_LAUNCHED = {NOT_LAUNCHED_CLOSING: CANCELED, NOT_LAUNCHED_EDITS: CANCELED, NOT_LAUNCHED_GONE: LAYERS_CHANGED,
                REFUSED_KEEPS_NOTHING: KEEPS_NOTHING}


def _held(parts, text):
    """The conditions of ``parts`` that the filter ``text`` still holds, each as many times as it holds it."""
    left, kept = conjuncts(text), []
    for part in parts:
        if part in left:
            left.remove(part)
            kept.append(part)
    return kept


def _prepared(module, project, report):
    """The panel with the layers of its active widgets found in the project; those gone are named in ``report``.

    A spatial filter keeps the targets still there, and is left out with none. A chart is found only with the choice
    it applies: without one it filters nothing. A chart whose layer is gone is left out without a word, as a row off
    (the choice it applied stays its own, ``widget_types.picked_rows``). A zone drawn on the map (``wkt``) filters its
    raster as a range does: gone, it is named too.
    """
    rows = []
    for row in module["rows"]:
        kind = kinds.get(row.get("kind"))
        filters = kind is not None and (kind.role in (kinds.FIELD, kinds.SPATIAL)
                                        or kind.role == kinds.SHOWS_PICKS
                                        and bool(row.get("applied_pick") or row.get("chosen") or row.get("wkt")))
        if not filters or not row.get("on", True):
            rows.append(row)
            continue
        layer = layer_of(row, project)
        if layer is None:
            if row["kind"] != "chart":
                report.skipped[row.get("layer_name") or row.get("layer_id", "")] = GONE
            continue
        row = dict(row, layer_id=layer.id())
        if kind.role == kinds.SPATIAL:
            targets = []
            for target in row["targets"]:
                found = layer_of(target, project)
                if found is None:
                    report.skipped[target.get("layer_name") or target["layer_id"]] = GONE
                else:
                    targets.append(dict(target, layer_id=found.id()))
            if not targets:
                continue
            row["targets"] = targets
        rows.append(row)
    return dict(module, rows=rows)


class PanelPass:
    """One Filtrer of a panel.

    Args:
        module: The panel (never written: the result is in the report).
        project: The QgsProject of its layers.
        launch: ``launch(task_parameters, on_finished)`` starts a native filter task and calls
            ``on_finished({"status": ...})`` once it is over (FilterMateApp.run_native_filter). It returns True,
            else why it did not (a key of ``NOT_LAUNCHED``), or False.
        environment: The keyword arguments of native_filter_parameters but source, choice, settings and project
            (``project_layers``, ``config_data``, ``options``, ``session_id``, ``db_file_path``, ``project_uuid``,
            ``forced_backends``), read when each spatial step starts.
        on_done: Called once with the RunReport when the pass is over; its ``charts`` are those of ``module``, with
            the choice each applies by this pass, for the panel to save with the result.
        order: The ids of the rows in the order the panel shows them (apply_plan.steps).
        rows_before: The rows as the panel holds them before the pass (the choices its charts applied so far, which
            Undo hands back); ``module["rows"]`` when not given.
        links: What its choices ask of the layers linked to theirs (``ui/controllers/panel_facets.py``), as the
            conditions of its widgets: applied after them, and taken back with them.
        unlinked: ``{name: TOO_MANY_KEYS or LINKED_EDITED}`` of the linked layers left as they are.
        said: What it filters by, for the history (``runner.record_pass``).
        protected: The ids of the layers protected from the agent, for a pass one of its calls asked; none for the
            user's own. One the panel filters refuses the whole pass before anything is written; one that would only
            follow the choices of another layer (``links``) is left as it is, the others are filtered.
    """

    def __init__(self, module: dict, *, project, launch: Callable, environment: Callable[[], Mapping],
                 on_done: Callable, order: Optional[Sequence[str]] = None, rows_before: Optional[Sequence] = None,
                 links: Sequence[FieldStep] = (), unlinked: Mapping[str, str] = MappingProxyType({}),
                 said: str = "", protected: Collection[str] = frozenset()):
        self._module, self._project, self._launch = module, project, launch
        self._environment, self._on_done, self._order = environment, on_done, order
        self._rows_before = rows_before
        self._links, self._unlinked, self._told = tuple(links), dict(unlinked), said
        self._protected = protected
        self.stages = {}  # row id -> the subset its source had just before its step
        self.replaced = {}  # row id -> the names of the layers where a later spatial filter replaced its filter
        self._holders = {}  # layer id -> the rows whose filter the layer holds from this pass so far, in order
        self.running = False
        self._report = None
        self._steps, self._index = (), 0
        self._layers, self._before, self._bases = {}, {}, {}
        # layer id -> (text, own, placed, written): while the layer holds ``written``, its field conditions so far
        # (``placed``) take the place of ``own`` in ``text`` (pass_state.starting_point)
        self._slots = {}
        self._conditions, self._spatial = {}, set()
        self._expressions = {}  # row id -> a list on « Expression »: its QGIS expression is written in SQL
        self._asked = {}  # row id -> the row, to ask its condition again in the words of QGIS
        self._waiting = None  # the token of the native task under way
        self._looping = self._canceled = self._closed = False
        self._reset = lambda *_args: self.close()

    def start(self) -> bool:
        """Start the pass (once: a pass is not started again).

        Returns:
            False when FilterMate is busy (or the pass was started already): nothing was done and ``on_done`` is not
            called. True otherwise, the pass refused (``on_done`` already called with its error), over or under way.
        """
        if self._report is not None or runner._ACTIVE or operations.busy_reason():
            return False
        module, project = self._module, self._project
        report = self._report = runner.RunReport(applied=model._copy(module.get("applied", {})),
                                                 settings=settings(module), charts=runner.charts_of(module["rows"]))
        prepared = _prepared(module, project, report)
        self._asked = {row.get("id"): row for row in prepared["rows"]}
        self._expressions = {row["id"]: row for row in prepared["rows"] if row.get("kind") == choosers.PICK
                             and row.get("on", True) and choosers.filters_by_expression(row)}
        self._steps = steps(prepared, agent_widgets.quote_field, agent_widgets.quote_value, order=self._order,
                            quote_value_for_layer=lambda key: agent_widgets.value_quoter(project.mapLayer(key)))
        for step in self._links:
            layer = project.mapLayer(step.layer_id)
            if layer is None:
                continue
            if step.layer_id in self._protected and step.layer_id not in module.get("applied", {}):
                self._unlinked[layer.name()] = LINKED_PROTECTED
            else:
                self._steps += (step,)
        report.skipped.update(self._unlinked)
        touched = []
        for step in self._steps:
            if isinstance(step, FieldStep):
                touched.append(step.layer_id)
            else:
                touched += [step.row["layer_id"]] + [target["layer_id"] for target in step.row["targets"]]
        touched += list(module.get("applied", {}))
        self._layers = {key: project.mapLayer(key) for key in dict.fromkeys(touched)
                        if project.mapLayer(key) is not None}
        editing = [layer.name() for layer in self._layers.values() if layer.isEditable()]
        protected = [layer.name() for key, layer in self._layers.items()
                     if key in self._protected and self._filters(key)]
        if protected:
            report.reason = (PROTECTED, ", ".join(protected))
            report.error = PROTECTED.format(report.reason[1])
        elif editing:
            report.reason = (EDITING, ", ".join(editing))
            report.error = EDITING.format(report.reason[1])
        elif any(isinstance(step, SpatialStep) and classify_layer(self._layers[step.row["layer_id"]]).is_remote_service
                 for step in self._steps):
            report.error = WEB_SERVICE_SOURCE
        if report.error:
            self._on_done(report)
            return True
        self._before = {key: runner.snapshot(layer) for key, layer in self._layers.items()}
        self.running = runner._ACTIVE = True
        project.cleared.connect(self._reset)
        project.readProject.connect(self._reset)
        try:
            self._start_layers()
        except Exception as exc:
            self._fail(exc)
            return True
        self._next()
        return True

    def _filters(self, key):
        """Whether the pass writes the filter of the layer ``key``: a source its spatial filter leaves as it is
        (``filter_source`` off) is only read."""
        return key in self._module.get("applied", {}) or any(
            key == step.layer_id if isinstance(step, FieldStep)
            else key in [target["layer_id"] for target in step.row["targets"]]
            or key == step.row["layer_id"] and step.row.get("filter_source", True) for step in self._steps)

    def cancel(self) -> None:
        """Stop the pass and put every layer back: at once between steps, once its native task is over during one."""
        if not self.running:
            return
        self._canceled = True
        if self._waiting is None and not self._looping:
            self._fail(CANCELED)

    def abort(self) -> None:
        """End the pass at once, even with a native task under way, and put every layer back.

        For a pass whose task may never report (the plugin unloads): its late outcome, if any, is ignored.
        """
        if self.running:
            self._canceled = True
            self._fail(CANCELED)

    def close(self) -> None:
        """The project is cleared or another is read: the pass ends at once, its layers are not put back into the
        next project."""
        if self.running:
            self._closed = True
            self._fail(CANCELED)

    def _start_layers(self):
        """Write into each layer the filter the pass starts from: the state before the panel."""
        applied = self._module.get("applied", {})
        # What the other panels hold on a layer a spatial « — » of this one replaced: it goes back where it is still
        # theirs, else the pass builds on the layer as it is (pass_state.without_spatial)
        others = ([other for other in read_modules(self._project) if other["id"] != self._module["id"]]
                  if any((entry or {}).get("spatial") for entry in applied.values()) else [])
        for key, layer in self._layers.items():
            text, own, left = starting_point(layer_filter.read(layer), applied.get(key),
                                             agent_widgets.filter_of(layer),
                                             runner.claims(others, key) if others else None)
            if left:
                self._report.skipped[layer.name()] = CHANGED
            start = recomposed(text, own, ())
            # Left as it is, a layer may hold the zone of a spatial « — » of the panel: its own, not its base
            self._bases[key] = pass_base(text, own, applied.get(key), left)
            self._slots[key] = (text, own, (), start)
            runner.write(layer, start)

    def _layer(self, key):
        layer = self._layers[key]
        if self._project.mapLayer(key) is not layer:
            raise ValueError(LAYERS_CHANGED)
        return layer

    def _next(self):
        """Run the steps from the current one until a native task is under way, or the pass is over."""
        if self._looping:
            return  # a task reported at once, inside launch: the loop under way goes on
        self._looping = True
        try:
            while self.running and self._waiting is None and self._index < len(self._steps):
                if self._canceled:
                    raise ValueError(CANCELED)
                step = self._steps[self._index]
                self._index += 1
                if isinstance(step, FieldStep):
                    self._condition(step)
                else:
                    self._filter(step.row)
            if self.running and self._waiting is None:
                if self._canceled:
                    raise ValueError(CANCELED)
                self._succeed()
        except Exception as exc:
            if not self.running:
                raise  # from on_done
            self._fail(exc)
        finally:
            self._looping = False

    def _condition(self, step):
        key = step.layer_id
        layer, row = self._layer(key), self._expressions.get(step.row_id)
        if row is not None and row.get("layer_id") != key:
            row = None  # a condition it asks of a linked layer (``links``)
        parts = tuple(conjuncts(self._written(layer, step, row)))
        self._conditions.setdefault(key, []).extend(parts)
        self._holders.setdefault(key, []).append(step.row_id)
        text, own, placed, written = self._slots[key]
        current = agent_widgets.filter_of(layer)
        if current == written:
            placed += parts
            expression = recomposed(text, own, placed)
            self._slots[key] = (text, own, placed, expression)
        else:  # a spatial step filtered the layer meanwhile
            expression = recomposed(current, (), parts)
        runner.write(layer, expression)

    def _written(self, layer, step, expression_row):
        """The condition of ``step`` as the filter of its layer can hold it (``pick_expression``): in the language of
        its source for the expression of a list (``expression_row``), by the list of its features for a joined or a
        virtual field, else as it is."""
        asked = self._asked.get(step.row_id)
        if asked is not None and asked.get("layer_id") != layer.id():
            asked = None  # a condition it asks of a linked layer (``links``)
        condition = str(expression_row.get("expression") or "").strip() if expression_row else step.condition
        beyond = pick_expression.beyond_source(layer, condition)
        if not beyond and not expression_row:
            return condition
        infos = ((self._environment().get("project_layers") or {}).get(layer.id()) or {}).get("infos") or {}
        try:
            if not beyond:
                return pick_expression.native_condition(layer, expression_row, infos)
            if not infos:  # its key is not known yet: right after a project opens
                raise runner.Said(NOT_READY, layer.name())
            if asked is not None and not expression_row:
                # QGIS reads this one, not the source: a backslash is an escape there
                condition = kinds.get(asked["kind"]).condition(asked, agent_widgets.quote_field,
                                                               agent_widgets.quote_value)
            return pick_expression.listed_condition(layer, condition, asked or {}, infos)
        except pick_expression.Unwritten as exc:
            if exc.args[0] == pick_expression.REFUSED:
                raise runner.Said(exc.args[1] or runner.REFUSED_BY, *(() if exc.args[1] else (layer.name(),))) from exc
            raise runner.Said(UNWRITTEN[exc.args[0]], layer.name()) from exc

    def _filter(self, row):
        """Launch the native task of a spatial filter; nothing when its choice is empty."""
        source = self._layer(row["layer_id"])
        self.stages[row["id"]] = source.subsetString() or ""
        environment = dict(self._environment(), project=self._project)
        infos = ((environment.get("project_layers") or {}).get(source.id()) or {}).get("infos") or {}
        # The chosen values are those of the row's key, which need not be the primary key of the layer.
        infos = dict(infos, primary_key_name=row["key"], primary_key_is_numeric=row["key_numeric"])
        choice = read_choice(source, infos, row["mode"], row["expression"], row["chosen"])
        if choice.empty:
            return
        if choice.refusal:
            raise runner.Said(REFUSALS.get(choice.refusal, choice.refusal), source.name())
        if source.id() not in (environment.get("project_layers") or {}):
            raise runner.Said(NOT_READY, source.name())  # right after a project opens, before FilterMate read it
        targets = [target["layer_id"] for target in row["targets"]]
        source_replaced, targets_replaced = replacing(row)
        if source_replaced != targets_replaced:
            # « — » on one side, an operator on the other: the engine combines both sides (filtering_settings
            # gives the « — » side AND). The layers of that side start the step with no filter: AND with nothing
            # is the new filter alone, what « — » means. The choice was read before; the source only widens. A
            # source kept (filter_source off) is not filtered by the step: the engine reads the choice through the
            # filter it has, which stays.
            kept = not row.get("filter_source", True)
            for key in ([] if kept else [source.id()]) if source_replaced else targets:
                runner.write(self._layer(key), "")
        parameters = native_filter_parameters(source, choice, filtering_settings(row, targets), **environment)
        token = self._waiting = object()
        launched = self._launch(parameters, lambda outcome: self._finished(token, row, outcome))
        if launched is not True and self._waiting is token:
            self._waiting = None
            raise runner.Said(NOT_LAUNCHED.get(launched, runner.BUSY), source.name())

    def _finished(self, token, row, outcome):
        """The native task of ``row`` is over: the next step, or the layers put back."""
        if token is not self._waiting or not self.running:
            return  # a pass over (canceled, the project changed) or a task replaced
        self._waiting = None
        try:
            status = (outcome or {}).get("status")
            if self._canceled or status == "canceled":
                raise ValueError(CANCELED)
            if status == "ignored":
                raise ValueError(LAYERS_CHANGED)
            source = self._layer(row["layer_id"])
            if status != "completed":
                raise runner.Said(runner.REFUSED_BY, source.name())
            refused = (outcome or {}).get("refused") or []
            if refused:  # a provider kept the filter a layer had (a target made editable meanwhile): not by halves
                raise ValueError(REFUSED + "; ".join(str(item) for item in refused[:3]))
            targets = [target["layer_id"] for target in row["targets"]]
            for key in targets:
                self._layer(key)
            self._spatial.update(targets)
            for key in targets + ([source.id()] if row.get("filter_source", True) else []):
                # The combination « — » replaces the filter of a layer, the conditions the pass wrote there before
                # with it: the panel records only those the layer still holds.
                if key in self._conditions:
                    self._conditions[key] = _held(self._conditions[key], agent_widgets.filter_of(self._layers[key]))
            source_replaced, targets_replaced = replacing(row)
            for key, replaced in [(key, targets_replaced) for key in targets] + (
                    [(source.id(), source_replaced)] if row.get("filter_source", True) else []):
                self._held_by(key, row["id"], replaced)
            if row.get("filter_source", True):
                self._spatial.add(source.id())
            else:  # the source keeps the subset it had before the step
                stage = self.stages[row["id"]]
                if (source.subsetString() or "") != stage and not source.setSubsetString(stage):
                    raise runner.Said(runner.REFUSED_BY, source.name())
        except Exception as exc:
            self._fail(exc)
            return
        self._next()

    def _held_by(self, key, row_id, replaced):
        """The spatial filter ``row_id`` filtered the layer ``key``: with « — » it replaced what the rows before it
        wrote there (said on those rows, the spec's « — » replaces the filter before), else it adds to it."""
        if replaced:
            name = self._layers[key].name()
            for earlier in dict.fromkeys(self._holders.get(key, ())):
                if earlier and earlier != row_id and name not in self.replaced.setdefault(earlier, []):
                    self.replaced[earlier].append(name)
            self._holders[key] = []
        self._holders.setdefault(key, []).append(row_id)

    def _succeed(self):
        applied = {}
        for key in self._layers:
            layer = self._layer(key)
            if agent_widgets.filter_of(layer) == self._bases[key]:
                continue  # the pass left the layer as it was before the panel: the panel holds nothing there
            held = layer_filter.read(layer)
            applied[key] = dict(print=fingerprint(held), conditions=list(self._conditions.get(key, ())),
                                base=self._bases[key])
            if key in self._spatial:
                # What the native engine left, taken out if the layer changed since: its conditions by their
                # fingerprints, not the text (a list of thousands of ids, rewritten at every save of the project).
                applied[key].update(spatial=True, left=[fingerprint(part) for part in conjuncts(held)])
        self._report.stages, self._report.replaced = self._said()  # kept with the step of Undo (Redo hands them)
        runner.record_pass(self._module, self._before, self._layers, applied, self._report,
                           rows_before=self._rows_before, said=self._told)
        self._end()

    def _fail(self, error):
        """The pass failed with ``error`` (a text, or the exception: a ``runner.Said`` is said in the panel's words)."""
        if not self.running:
            return
        self._report.error, self._report.reason = str(error), getattr(error, "reason", ())
        if not self._closed:
            for key, taken in self._before.items():
                layer = self._layers[key]
                if self._project.mapLayer(key) is layer:
                    try:
                        restore_snapshot(layer, taken)
                    except Exception as exc:  # the others are put back all the same
                        logger.warning(f"Panel pass: '{layer.name()}' not put back: {exc}", exc_info=True)
        self._end()

    def _end(self):
        self.running = runner._ACTIVE = False
        self._waiting = None
        self._project.cleared.disconnect(self._reset)
        self._project.readProject.disconnect(self._reset)
        self._report.stages, self._report.replaced = self._said()
        self._on_done(self._report)

    def _said(self):
        """What the pass says of its rows: the stages of their sources, and where a later filter replaced them."""
        return dict(self.stages), {row_id: list(names) for row_id, names in self.replaced.items() if names}

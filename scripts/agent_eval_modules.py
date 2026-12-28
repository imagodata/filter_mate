"""Panel tools on the bench's dictionaries, using the real panel and widget models.

This checks descriptions, destinations and order. It does not simulate Qt, project-file persistence,
spatial filtering or Undo; those belong to the QGIS benches. A spatial fixture names its stable ``key``
explicitly: sample values alone cannot prove that a field uniquely identifies every feature.
"""

from agent.tool_executor import ToolFailure
from modules import (duos, kinds, margin_tools, model, page_state, panel_review, profile, roles, row_look, row_shape,
                     split, widget_fit)
from modules.apply_plan import settings
from modules.errors import WidgetError
from modules.widget_types import CLOUD_KINDS, NO_FEATURES, RASTER_KINDS


class SimulatedPanels:
    def __init__(self, project, setup):
        self.project = project
        self.modules, self.retired = [], set()
        # The dashboard page as asked (no tile is laid out here), and those the project keeps under a name
        self.page, self.pages = {"page": [], "map": False, "grid": {}}, {}
        for panel in setup.get("modules", []):
            self.modules = model.with_module(self.modules, panel)

    def _panel(self, reference):
        for panel in self.modules:
            if panel["id"] == reference:
                return panel
        named = [panel for panel in self.modules if panel["title"].casefold() == str(reference).strip().casefold()]
        if len(named) == 1:
            return named[0]
        choices = ", ".join(f"{panel['id']} ({panel['title']})" for panel in named or self.modules)
        raise ToolFailure(f"No unambiguous custom panel {reference!r}. Available panels: {choices or 'none'}.")

    def _row(self, args, panel):
        name, layer = self.project._layer(args["layer"])
        kind = args["kind"]
        descriptor = kinds.get(kind)
        if descriptor is None:
            raise ToolFailure("Unknown row kind.")
        taken = {"raster": RASTER_KINDS, "point_cloud": CLOUD_KINDS}.get(layer["kind"])
        if kind not in taken if taken is not None else kind in NO_FEATURES:
            raise ToolFailure(f"The layer {name!r} takes no widget of kind {kind}.")
        if taken is not None:
            return self._coverage_row(args, panel, name, layer, descriptor)
        requested = args.get("field") or ""
        fields = layer.get("fields", {})
        field = next((field for field in fields if field.casefold() == requested.casefold()), "")
        if requested and not field:
            raise ToolFailure(f"No field {requested!r} in {name!r}: see describe_layer.")
        values = fields.get(field, [])
        numbers = [value for value in values if isinstance(value, (int, float)) and not isinstance(value, bool)]
        numeric = bool(numbers) and len(numbers) == len([value for value in values if value is not None])
        if kind == "range" or (kind == "stat" and args.get("aggregate", "count") != "count"):
            if not field or not numeric:
                raise ToolFailure("This row needs a numeric field.")
        if kind in ("values", "chart") and not field:
            raise ToolFailure("This row needs a field.")
        options = dict(aggregate=args.get("aggregate", ""), values=values, numeric=numeric,
                       minimum=min(numbers) if numbers else None, maximum=max(numbers) if numbers else None,
                       integer=bool(numbers) and all(isinstance(value, int) for value in numbers),
                       **{key: args[key] for key in ("shape", "statistics") if args.get(key)})
        if descriptor.role == kinds.FIELD and any(row["layer_id"] == layer["id"] and row["field"] == field
                                                  and kinds.get(row["kind"]) is not None
                                                  and kinds.get(row["kind"]).role == kinds.FIELD
                                                  for row in panel["rows"]):
            raise ToolFailure(f"A row of this panel already filters {field!r} of this layer.")
        if kind in ("cross", "spatial"):  # "cross": the name the agent had for a spatial filter until 21/12/2026
            key = layer.get("key")
            if not key or key not in fields:
                raise ToolFailure(f"The simulated layer {name!r} must declare a stable key field.")
            targets = []
            for reference in args.get("targets", []):
                target_name, target = self.project._layer(reference)
                if target["kind"] != "vector":
                    raise ToolFailure("A spatial list needs vector targets.")
                targets.append(dict(layer_id=target["id"], layer_name=target_name, centroid=False))
            for reference in args.get("centroid_targets", []):
                _, target = self.project._layer(reference)
                found = next((item for item in targets if item["layer_id"] == target["id"]), None)
                if found is None:
                    raise ToolFailure("A centroid target must belong to this row's targets.")
                found["centroid"] = True
            display = args.get("display") or next((field for field, values in fields.items()
                                                    if values and isinstance(values[0], str)), key)
            if display in fields:
                display = '"' + display.replace('"', '""') + '"'
            options.update(key=key, display=display, targets=targets,
                           predicates=args.get("predicates", ["Intersect"]), buffer=args.get("buffer", 0))
            # Made as the list it was, read as a spatial filter. A simulation, not the tool: it reads no option
            # (mode, expression, settings, filter_source) and wants a target, which adapters/modules/rows.py does not
            descriptor = kinds.get("cross")
        base = dict(id=model.new_row_id(panel), kind=kind, layer_id=layer["id"], layer_name=name,
                    field=field, title=args.get("title", ""),
                    show_title=bool(args.get("show_title", kinds.named_when_new(kind))))  # as rows.create_row
        return descriptor.make(base, **options)

    @staticmethod
    def _coverage_row(args, panel, name, layer, descriptor):
        """A widget of a raster or of a point cloud, as rows.create_row makes one: its band (the first by default) or its
        attribute, and what its options say. The bounds are made up: the simulated layers hold no pixel."""
        kind, options = args["kind"], dict(args.get("options") or {})
        field = args.get("field") or ("@1" if layer["kind"] == "raster" else "")  # core/modules/raster_filter.band_field
        if layer["kind"] == "point_cloud" and kind in ("range", "values") and field not in layer.get("attributes", ()):
            raise ToolFailure(f"No attribute {field!r} in {name!r}: see describe_layer.")
        classes = next((band["classes"] for band in layer.get("bands", ()) if band.get("classes")), ())
        options.update(minimum=0.0, maximum=100.0, integer=False, values=[item["value"] for item in classes] or [2, 5, 6])
        base = dict(id=model.new_row_id(panel), kind=kind, layer_id=layer["id"], layer_name=name, field=field,
                    title=args.get("title", ""), show_title=bool(args.get("show_title", kinds.named_when_new(kind))))
        return descriptor.make(base, **options)

    def summary(self):
        # As adapters/agent/modules_tools.py: a panel that filters by itself opens alone (core/modules/roles.py)
        mates = {**duos.both_ways(model.duos(self.modules)), **dict.fromkeys(roles.explorers(self.modules), duos.FILTERING)}
        follow = {panel["id"] for panel in self.modules if panel.get("zoom") is True}  # a duo: either of its panels
        return [dict(id=panel["id"], title=panel["title"], place=panel["place"], layout=panel.get("layout", "rows"),
                     auto=panel.get("auto") is True,
                     **({"zoom": True} if {panel["id"], mates.get(panel["id"])} & follow else {}),
                     **({"duo": mates[panel["id"]]} if panel["id"] in mates else {}),
                     rows=[dict({key: row.get(key, True if key == "on" else "")
                                 for key in ("id", "kind", "title", "layer_name", "on")},
                                **(kinds.get(row["kind"]).summary(row, True) if kinds.get(row["kind"]) else {}),
                                **row_look.told(row, panel))
                           for row in panel["rows"]]) for panel in self.modules]

    def describe(self, args):
        """describe_module, as adapters/agent/modules_tools.py reads a panel. The simulated project loses no layer."""
        panel = self._panel(args["module_id"])
        told = {tab["id"]: tab for tab in self.summary()}
        mate = next((other for other in self.modules if other["id"] == told[panel["id"]].get("duo")), None)
        answer = {"module": panel_review.with_fields(told[panel["id"]], panel)}
        if mate is not None:
            answer["mate"] = panel_review.with_fields(told[mate["id"]], mate)
        misfits = {row["id"]: self._misfit(row, panel["rows"], made=False) for row in model.widget_rows(panel["rows"])}
        answer["remarks"] = panel_review.remarks(panel, self.modules,
                                                 misfits={key: words for key, words in misfits.items() if words})
        if self.pages:
            answer["dashboard"] = {"saved": list(self.pages)}
        return answer

    def _suits(self, module_id, row_id, added):
        """What ModuleTools says in ``fit`` of a widget made or remade: the field read as the values of the case tell it,
        nothing of one whose values are fewer than the features of the layer (a sample proves no count of values)."""
        panel, row = model.find_row(self.modules, row_id)
        return self._misfit(row, panel["rows"]) or (widget_fit.piled(panel["rows"], row) if added else "")

    def _misfit(self, row, beside, made=True):
        layer = next((layer for layer in self.project.layers.values() if layer.get("id") == row.get("layer_id")), {})
        fields = []
        for name, values in (layer.get("fields") or {}).items():
            known = [value for value in values if value is not None and value != ""]
            number = bool(known) and all(isinstance(value, (int, float)) and not isinstance(value, bool) for value in known)
            kind = (profile.TEXT if not number else profile.INTEGER if all(isinstance(value, int) for value in known)
                    else profile.REAL)
            whole = len(values) >= (layer.get("count") or 0)
            fields.append(profile.FieldProfile(name, kind, distinct=len(set(known)) if whole else None))
        return widget_fit.misfit(row, profile.LayerProfile(str(layer.get("id")), "", feature_count=layer.get("count"),
                                                           fields=tuple(fields)), beside, made)

    def _unseen(self, module_id, row_id, look):
        """What ModuleTools says in its note of a look kept that shows nothing where the widget stands."""
        panel, row = model.find_row(self.modules, row_id)
        return row_look.unseen(panel, row, look)

    def _applies_otherwise(self, was, module_id):
        """Whether the panel applies something else than in ``was`` (``apply_plan.settings``), as ModuleTools."""
        try:
            before, now = (next(tab for tab in panels if tab["id"] == module_id) for panels in (was, self.modules))
            return settings(before) != settings(now)
        except Exception:  # noqa: BLE001 - a word for the model
            return False

    @staticmethod
    def _card_said(options):
        if "card" in options and not isinstance(options["card"], str):
            raise ToolFailure("card is a text.")  # as modules_tools.widget_options

    def run(self, name, args):
        try:
            return self._run(name, args)
        except (WidgetError, model.ModuleError, ValueError) as exc:
            raise ToolFailure(str(exc)) from None

    def _run(self, name, args):
        made, created, note, fit = None, None, "", ""
        if name == "create_module":
            # As ModuleTools: above FILTERING without a place nor a duo, an empty one being none; else with the panel
            # it opens with, in the other stack unless a place is given
            given = {key: value for key, value in args.items() if key not in ("place", "duo")}
            beside = str(args.get("duo") or "").strip()
            if beside:
                beside = duos.FILTERING if beside.casefold() == duos.FILTERING else self._panel(beside)["id"]
            above = not beside and not args.get("place")
            below = {duos.FILTERING: "bottom", **{panel["id"]: panel["place"] for panel in self.modules}}.get(beside)
            place = "top" if above else args.get("place") or ("top" if below == "bottom" else "bottom")
            panel = model.make_module(self.modules, **dict({"auto": True}, **given, place=place), retired=self.retired)
            self.modules = model.with_module(self.modules, panel)
            if above or beside:
                self.modules = model.with_duo(self.modules, panel["id"], beside or duos.FILTERING)
            module_id = panel["id"]
        elif name == "set_module":
            module_id = self._panel(args["module_id"])["id"]
            page = page_state.asked(args["dashboard"], self.modules) if args.get("dashboard") is not None else {}
            if "use" in page:
                page_state.kept_name(self.pages, page["use"])  # refused before anything changes, as the names below
            page_state.kept_as_asked(self.pages, page, {})
            buttons = margin_tools.asked(args["margin"]) if args.get("margin") is not None else None
            self.modules = model.changed_module(self.modules, module_id, **{
                key: value for key, value in args.items() if key not in ("module_id", "duo", "dashboard", "margin")})
            if "duo" in args:  # as ModuleTools: the panel it opens with, FILTERING, or "" for none
                beside = str(args["duo"] or "").strip()
                if beside:
                    beside = duos.FILTERING if beside.casefold() == duos.FILTERING else self._panel(beside)["id"]
                self.modules = model.with_duo(self.modules, module_id, beside)
            mate = duos.both_ways(model.duos(self.modules)).get(module_id)  # the one it stands with now
            if args.get("zoom") is False and any(panel["id"] == mate for panel in self.modules):
                self.modules = model.changed_module(self.modules, mate, zoom=False)  # neither panel of the duo
            if buttons is not None:  # one choice for the duo, kept with both (``PanelActions.with_buttons``)
                choice = {**self._panel(module_id).get("margin", {}), **buttons} if buttons else {}
                for name in {module_id, mate} & {panel["id"] for panel in self.modules}:
                    self.modules = model.changed_module(self.modules, name, margin=choice)
            if "use" in page:
                self.page = self.pages[page_state.kept_name(self.pages, page["use"])]
            others = [name for name in self.page["page"] if name != module_id or "on" not in page]
            self.page = {"page": [*others, module_id] if page.get("on") else others,
                         "map": page.get("map", self.page["map"]), "grid": {**self.page["grid"], **{
                             page_state.told_tile(name): cell for name, cell in page.get("tiles", {}).items()}}}
            self.pages, _replaced = page_state.kept_as_asked(self.pages, page, self.page)
        elif name == "remove_module":
            panel = self._panel(args["module_id"])
            if panel.get("applied"):
                raise ToolFailure("Removing an applied panel needs the QGIS bench; no filter was changed.")
            self.modules = model.without_module(self.modules, panel["id"])
            self.retired.add(panel["id"])  # taken by no new panel, as adapters/modules/store.py
            return {"modules": self.summary()}
        elif name == "create_widget":
            reference = args.get("module", args.get("module_id", ""))
            # Without a panel: the one open (none on the bench), else a new one named after the layer that applies
            # by itself, as adapters/agent/modules_tools.py makes it.
            modules = self.modules
            panel = self._panel(reference) if reference else model.make_module(
                modules, self.project._layer(args["layer"])[0], "top", auto=True, retired=self.retired)
            if not reference:
                modules = model.with_duo(model.with_module(modules, panel), panel["id"], duos.FILTERING)
            # How and where it shows (core/modules/row_look.py), as ModuleTools: its place in its options too
            options, place = row_look.place_of(args.get("options") or {})
            _kept, look = row_look.apart(options)
            row_look.checked(look)
            self._card_said(options)
            row_look.refused_before(args.get("kind"), look)
            # Its card, of any kind (rows.create_row); a kind that reads options.card by itself has it already
            row = row_look.shown(self._row(dict(args, options=options), panel),
                                 {**look, **({"card": options["card"]} if options.get("card") else {})})
            module_id, made = panel["id"], row["id"]
            # A widget that filters other layers by itself: its panel stays where it stands and opens on its own
            # (``summary``); it was moved to the bottom until 21/12/2026
            self.modules = model.with_row(modules, module_id, row, args.get("position", place))
            note = self._unseen(module_id, made, look)
            fit = self._suits(module_id, made, True)
        elif name == "remove_widget":
            row_id = args["widget_id"]
            if "." not in row_id:
                raise ToolFailure("A widget id names its custom panel (m1.w1): see the custom tabs of the project.")
            module_id = row_id.split(".")[0]
            self.modules = model.without_row(self.modules, row_id)
        elif name == "set_widget":
            # As adapters/agent/modules_tools.py changes a widget in its place: a title alone renames it; the options
            # of its look alone and its place change how and where it shows (core/modules/row_look.py); else it is
            # remade from all create_widget takes, its id, its card (unless options.card) and its title shown kept,
            # its title too while it shows the same field of the same layer the same way. "" is not given.
            row_id = args["widget_id"]
            if "." not in row_id:
                raise ToolFailure("A widget id names its custom panel (m1.w1): see the custom tabs of the project.")
            panel, old = model.find_row(self.modules, row_id)
            module_id, made = panel["id"], row_id
            if kinds.hidden(old.get("kind")):
                raise ToolFailure(f"{row_id} is the choice drawn on the map of its panel, not a widget: set_widget "
                                  f"does not change it.")
            options, place = row_look.place_of(args.get("options"))
            args = dict(args, options=options) if "options" in args else args  # as said: no null
            given = {key: value for key, value in args.items()
                     if key != "widget_id" and value is not None and value != "" and value != [] and value != {}}
            if isinstance(given.get("title"), str) and not given["title"].strip():
                del given["title"]
            if not given and place is None:
                raise ToolFailure("Give what changes: title alone renames the widget; options of its look alone "
                                  "(show_title, folded, height, icon, card, position) change how and where it shows; "
                                  "kind and layer with the settings remake it.")
            look, left, was = {}, "", self.modules
            named = {"title": given["title"].strip()} if "title" in given else {}  # a row without one keeps none
            if set(given) <= {"title"}:
                row = dict(old, **named)
            elif row_look.alone(given):
                if kinds.get(old.get("kind")) is None:
                    raise ToolFailure(row_look.UNKNOWN_KIND)
                look = given["options"]
                row_look.checked(look)
                self._card_said(look)
                row = row_look.shown(dict(old, **named), look)
            else:
                missing = [key for key in ("kind", "layer") if key not in given]
                if missing:
                    raise ToolFailure(f"set_widget renames with title alone, and changes how and where the widget "
                                      f"shows with the options of its look alone (show_title, folded, height, icon, "
                                      f"card, position). To change anything else, give the widget whole as create_widget "
                                      f"takes it, kind and layer included (missing: {', '.join(missing)}); its "
                                      f"place, size and, on the same field, what is chosen stay.")
                others = dict(panel, rows=[row for row in panel["rows"] if row["id"] != row_id])
                row = dict(self._row(given, others), id=row_id)
                card = (given.get("options") or {}).get("card", old.get("card"))
                _kept, look = row_look.apart(given.get("options") or {})
                row_look.checked(look)
                self._card_said(given.get("options") or {})
                row_look.refused_before(given["kind"], look)
                row.update(card=card or "", show_title=look.pop("show_title", bool(old.get("show_title", True))))
                # Its fold stays, and its size while it draws larger with it, as the form's own saving keeps them
                # (ModulesController.save_widget)
                row.update({key: old[key] for key in ("collapsed", "height")
                            if old.get(key) and (key == "collapsed" or row_shape.grows(row))})
                same = (row.get("layer_id"), row.get("field"), row.get("kind"), row.get("aggregate") or "count") == (
                    old.get("layer_id"), old.get("field"), old.get("kind"), old.get("aggregate") or "count")
                if "title" in given:
                    row["title"] = given["title"].strip()
                elif same:
                    row["title"] = old.get("title", "")
                row, left = row_look.remade(row, look)
            self.modules = model.with_row(self.modules, module_id, row, place)
            if not (set(given) <= {"title"} or row_look.alone(given)):
                fit = self._suits(module_id, row_id, False)
            moved = ""
            if place is not None and (set(given) <= {"title"} or row_look.alone(given)) and self._applies_otherwise(
                    was, module_id):
                moved = row_look.STEPS_MOVED  # as ModuleTools: spatial filters apply in the order shown
            note = " ".join(word for word in (left, moved, self._unseen(module_id, row_id, look)) if word)
        elif name == "split_module":
            # As adapters/agent/modules_tools.py splits a panel, in English (the dock translates the titles).
            panel = self._panel(args["module_id"])
            module_id = panel["id"]
            if args.get("parts") is not None:
                found = split.chosen(panel, args["parts"])
            else:
                found = split.proposal(panel, room=model.MAX_MODULES - len(self.modules))
                if found is None:
                    raise ToolFailure(f"The custom panel {panel['title']} ({module_id}) holds {len(panel['rows'])} "
                                      f"widgets: FilterMate proposes no split. Nothing was changed.")
            self.modules, created = split.made(self.modules, module_id, found, retired=self.retired)
        else:
            raise ToolFailure("Unknown custom panel tool.")
        summaries = self.summary()
        answer = {"modules": summaries, "module": next(panel for panel in summaries if panel["id"] == module_id)}
        if made:
            answer["widget"] = next(row for row in answer["module"]["rows"] if row["id"] == made)
        if created is not None:
            answer.update(created=list(created), how=found.how)
        if args.get("dashboard") is not None:
            answer["dashboard"] = {"panels": self.page["page"], "map": self.page["map"], "tiles": self.page["grid"],
                                   **({"saved": list(self.pages)} if self.pages else {}),
                                   **({"show": "relations", "relations": {"links": []}}
                                      if args["dashboard"].get("show") == page_state.RELATIONS else {})}
        if fit:
            answer["fit"] = fit
        if note:
            answer["note"] = note
        return answer


def ordered_fields_match(expected, actual):
    """Assert selected dict fields, but every list item in its exact position (panel and widget order matters)."""
    if isinstance(expected, dict):
        return isinstance(actual, dict) and all(key in actual and ordered_fields_match(value, actual[key])
                                                for key, value in expected.items())
    if isinstance(expected, list):
        return (isinstance(actual, list) and len(expected) == len(actual)
                and all(ordered_fields_match(left, right) for left, right in zip(expected, actual)))
    return expected == actual

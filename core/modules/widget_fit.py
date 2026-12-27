# -*- coding: utf-8 -*-
"""Whether a widget the agent made suits the field it reads (27/12/2026, « choix du bon widget »). No QGIS, no Qt.

In the discussions of a real profile, 81 widgets were made by the agent: 33 were figures (32 counts, up to one for each
layer of the project), eight were pies, and the values of their field had been read first in one of the five discussions
that made them. describe_layer tells the fields worth a widget and how many values each category has
(``ready_duos.fits``), and the skill of the panels says which widget each one calls for; this says it once more where
it is needed: in the answer of the widget just made, when what the field holds is not what that widget shows.

A fact, then the widget that reads better; the widget is made as asked, for a user may have named it (« un camembert
des usages »): the words say so, and nothing is refused here (``adapters/modules/project_profile.field_refusal``
refuses what is worth no widget at all). Nothing is said of a field that was not read, nor what only a filter would
make true (``profile._measured``). The thresholds are those of ``profile`` and of the skill.

The bench of the agent says the same with the same function (``scripts/agent_eval_modules.py``).
"""
from __future__ import annotations

from typing import Any, Iterable, Mapping, Optional

from . import profile
from .ready_duos import is_code
from .widget_types import CHART, COMPARE, HISTOGRAM, MAX_BARS, MAX_VALUES, PIE, RANGE, STAT, VALUES, chart_format

PIE_VALUES = 6  # the parts of a whole an eye compares; beyond, bars
BOXES = 12  # the boxes to tick read without looking for one; beyond, a list with a search
MANY_COUNTS = 3  # the ready-made dashboards count a layer and one linked to it: a third count is one for each layer

AS_ASKED = " Made as asked: keep it if the user named this widget, else change it in its place with set_widget."
PIE_LONG = ("{field!r} has {values} values: a pie reads up to {most}. Bars read better (shape bars: the {bars} most "
            "frequent, the others in one bar).")
CHART_LONG = ("{field!r} has {values} values: a chart shows the {bars} most frequent and puts all the others together. "
              "To find one of them, a list to choose from (pick); to compare, a field of fewer values.")
CHART_NAMES = ("{field!r} has {values} values for {features} features: it names them, and a chart of names counts "
               "ones. A list to choose from (pick) or the results show them.")
CHART_NUMBER = ("{field!r} is a number of {values} values: bars show its {bars} most frequent ones only. A histogram "
                "(shape histogram) shows how it spreads.")
HISTOGRAM_FEW = "{field!r} has {values} whole values only: bars, one for each, read better than classes (shape bars)."
BOXES_LONG = ("{field!r} has {values} values: that many boxes to tick are longer than a dock shows at once. Past "
              "{most}, a pick that opens on Several (options.mode multiple_selection) searches them.")
CODE = "{field!r} reads as a code, not a measure: its {what} says nothing. Count the features, or take a measure."
WHAT = {"sum": "sum", "mean": "mean", RANGE: "range", HISTOGRAM: "spread"}
COUNTS = ("The panel holds {count} counts now, and a count for each layer answers no question. Keep the count of the "
          "layer the panel is about, and of one linked to it; remove_widget takes the others out unless the user asked "
          "for them.")


def reads_field(row: Mapping[str, Any]) -> bool:
    """Whether what ``row`` shows depends on what its field holds: a chart, a list of values, a range, a sum or a mean
    of a field (a data expression is a value of its own, nothing is known of it)."""
    return bool(row.get("field")) and not row.get("data_expression") and (
        row.get("kind") in (CHART, VALUES, RANGE) or row.get("kind") == STAT and row.get("aggregate") in ("sum", "mean"))


def misfit(row: Mapping[str, Any], layer: Optional[profile.LayerProfile], made: bool = True) -> str:
    """Why the widget ``row`` does not suit its field, as ``layer`` was read, and which one does; "" when it suits it
    or when nothing can be told. ``made``: just made by the agent; else it is there already, read by describe_module."""
    if layer is None or not reads_field(row):
        return ""
    field = next((item for item in layer.fields if item.name == row["field"]), None)
    said = "" if field is None else _said(row, field, layer)
    return said + AS_ASKED if said and made else said


def _said(row: Mapping[str, Any], field: profile.FieldProfile, layer: profile.LayerProfile) -> str:
    kind, shape = row["kind"], chart_format(row) if row["kind"] == CHART else ""
    number = field.kind in (profile.INTEGER, profile.REAL)
    measure = row.get("aggregate") if kind == STAT else HISTOGRAM if shape == HISTOGRAM else kind
    if field.kind == profile.INTEGER and measure in WHAT and is_code(field.name):
        return CODE.format(field=field.name, what=WHAT[measure])
    if field.distinct is None or kind in (STAT, RANGE):
        return ""
    whole = profile._measured(layer)  # a filter that leaves two features makes names of any field
    words = dict(field=field.name, values=f"more than {field.distinct}" if field.capped else field.distinct,
                 bars=MAX_BARS, features=layer.feature_count)
    if kind == VALUES:
        return BOXES_LONG.format(most=BOXES, **words) if field.distinct > BOXES else ""
    if shape == HISTOGRAM:
        return HISTOGRAM_FEW.format(**words) if (whole and field.kind == profile.INTEGER and not field.capped
                                                 and field.distinct <= MAX_BARS) else ""
    if number and field.distinct > MAX_BARS and not is_code(field.name):
        return CHART_NUMBER.format(**words)
    if whole and field.distinct > MAX_BARS and not field.capped and (
            field.distinct >= profile.LABEL_UNIQUE * (layer.feature_count or 0)):
        return CHART_NAMES.format(**words)
    if field.distinct > MAX_VALUES:
        return CHART_LONG.format(**words)
    return PIE_LONG.format(most=PIE_VALUES, **words) if shape == PIE and field.distinct > PIE_VALUES else ""


def piled(rows: Iterable[Mapping[str, Any]], made: Mapping[str, Any]) -> str:
    """What is said when ``made``, a count just added to the panel of ``rows`` (itself among them), is one count too
    many: said at the third one, once; "" otherwise. A share, a count for each feature of another layer and a figure
    set against the whole layer each say more than how many there are."""
    if not _counts(made):
        return ""
    count = sum(1 for row in rows if _counts(row))
    return COUNTS.format(count=count) if count == MANY_COUNTS else ""


def _counts(row: Mapping[str, Any]) -> bool:
    return row.get("kind") == STAT and (row.get("aggregate") or "count") == "count" and row.get("look") != COMPARE

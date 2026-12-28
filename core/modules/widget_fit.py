# -*- coding: utf-8 -*-
"""Whether a widget the agent made suits the field it reads (27/12/2026, « choix du bon widget »). No QGIS, no Qt.

In the discussions of a real profile, 81 widgets were made by the agent: 33 were figures (32 counts, up to one for each
layer of the project), eight were pies, and the values of their field had been read first in one of the five discussions
that made them. describe_layer tells the fields worth a widget and how many values each category has
(``ready_duos.fits``), and the skill of the panels says which widget each one calls for; this says it once more where
it is needed: in the answer of the widget just made, when what the field holds is not what that widget shows.

A fact, then the widget that reads better; the widget is made as asked, for a user may have named it (« un camembert
des usages »): the words say so, and nothing is refused here (``adapters/modules/project_profile.field_refusal``
refuses what is worth no widget at all). What the values say is said of a field whose values were all read, and
nothing a filter alone would make true (``profile._measured``); that a number is a code is read in its name. The
thresholds are those of ``profile`` and of the skill.

Review of 27/12/2026: three words were false or led nowhere. « pop_insee » was a code (a measure comes first in the
name); six communes of six populations were « six whole values, bars read better » (six bars of one); a date was sent to
a list of names, never to a period. The number of a district or a year is a category, whatever its count. Its second
review: a measure of a district (« pop_region », « water_level ») is none, and what the panel refuses is not advised.

The bench of the agent says the same with the same function (``scripts/agent_eval_modules.py``).
"""
from __future__ import annotations

import re
import unicodedata
from typing import Any, Iterable, Mapping, Optional

from . import kinds, profile
from .ready_duos import is_code, says_how_much
from .widget_types import CHART, COMPARE, HISTOGRAM, MAX_BARS, MAX_VALUES, PIE, RANGE, STAT, VALUES, chart_format

PIE_VALUES = 6  # the parts of a whole an eye compares; beyond, bars
BOXES = 12  # the boxes to tick read without looking for one; beyond, a list with a search
MANY_COUNTS = 3  # the ready-made dashboards count a layer and one linked to it: a third layer counted is one for each
FEW_EACH = 3  # features for each value at least, for bars of whole numbers to say more than one of each

AS_ASKED = " Made as asked: keep it if the user named this widget or accepted it in a plan"
CHANGE, REMOVE = ", else change it in its place with set_widget.", ", else take it out."
PIE_LONG = ("{field!r} has {values} values: a pie reads up to {most}. Bars read better (shape bars: the {bars} most "
            "frequent, the others in one bar).")
CHART_LONG = ("{field!r} has {values} values: a chart shows the {bars} most frequent and puts all the others together. "
              "To compare, a field of fewer values. {find}")
CHART_NAMES = ("{field!r} has {values} values for {features} features: it names them, and a chart of names counts "
               "ones. {find}")
FIND = "To find one, a list to choose from (pick)."
FOUND = "The panel has a widget that chooses by it already: this one can go (remove_widget)."
CHART_DATES = ("{field!r} is a date of {values} values: a chart shows its {bars} most frequent days only. {narrow}To see it "
               "in time, a histogram of its year (shape histogram, data_expression).")
NARROW = "To narrow it, a period (kind period). "
CHART_NUMBER = ("{field!r} is a number of {values} values: bars show its {bars} most frequent ones only. A histogram "
                "(shape histogram) shows how it spreads.")
HISTOGRAM_FEW = "{field!r} has {values} whole values only: bars, one for each, read better than classes (shape bars)."
BOXES_LONG = ("{field!r} has {values} values: that many boxes to tick are longer than a dock shows at once. Past "
              "{most}, a pick that opens on Several (options.mode multiple_selection) searches them.")
BOXES_NUMBER = ("{field!r} is a number of {values} values: a box for each reads as nothing. A range (two bounds over its "
                "histogram) narrows it.")
BOXES_DATES = "{field!r} is a date of {values} values: a period (kind period: two dates, with shortcuts) narrows it."
CODE = "{field!r} reads as a code, not a measure: {what}"
WHAT = {"sum": "its sum says nothing. Count the features, or take a measure.",
        "mean": "its mean says nothing. Count the features, or take a measure.",
        RANGE: "two bounds keep codes that only look close. To keep some, a pick that opens on Several (options.mode "
               "multiple_selection).",
        HISTOGRAM: "how it spreads says nothing. To compare, a category. {find}"}
COUNTS = ("The panel counts {count} layers now, and a count for each layer answers no question. Keep the count of what "
          "the panel is about, and of one layer linked to it; remove_widget takes the others out unless the user asked "
          "for them.")
# Whole numbers that say which one, not how much: their place in a chart is a bar, whatever how many there are
_WHICH_ONE = frozenset((
    "annee", "year", "an", "mois", "month", "arrondissement", "arr", "dept", "departement", "department", "dep", "region",
    "reg", "canton", "district", "quartier", "zone", "secteur", "sector", "section", "classe", "class", "categorie",
    "category", "type", "groupe", "group", "num", "numero", "no", "lot", "phase", "rang", "rank", "etage", "floor",
    "heure", "hour", "jour", "day", "semaine", "week", "trimestre", "quarter", "millesime", "iris"))
_LEVELS = ("niveau", "level")  # « niveau » says which one, « niveau_eau » how much


def reads_field(row: Mapping[str, Any]) -> bool:
    """Whether what ``row`` shows depends on what its field holds: a chart, a list of values, a range, a sum or a mean
    of a field (a data expression is a value of its own, nothing is known of it)."""
    return bool(row.get("field")) and not row.get("data_expression") and (
        row.get("kind") in (CHART, VALUES, RANGE) or row.get("kind") == STAT and row.get("aggregate") in ("sum", "mean"))


def reads_values(row: Mapping[str, Any]) -> bool:
    """Whether the values of its field say it too: of a figure, its name and its kind alone do."""
    return reads_field(row) and row.get("kind") != STAT


def misfit(row: Mapping[str, Any], layer: Optional[profile.LayerProfile], beside: Iterable[Mapping[str, Any]] = (),
           made: bool = True) -> str:
    """Why the widget ``row`` does not suit its field, as ``layer`` was read, and which one does; "" when it suits it
    or when nothing can be told. ``beside``: the widgets of its panel, which takes one widget that filters a field.
    ``made``: just made by the agent; else it is there already, read by describe_module."""
    if layer is None or not reads_field(row):
        return ""
    field = next((item for item in layer.fields if item.name == row["field"]), None)
    chosen = _chosen_by(row, beside)
    said = "" if field is None else _said(row, field, layer, chosen)
    return said + AS_ASKED + (REMOVE if FOUND in said else CHANGE) if said and made else said


def _chosen_by(row: Mapping[str, Any], beside: Iterable[Mapping[str, Any]]) -> bool:
    """Whether another widget of the panel filters by the field of ``row`` (``model``: a second one is refused)."""
    return any(other.get("id") != row.get("id") and other.get("layer_id") == row.get("layer_id")
               and other.get("field") == row.get("field") and getattr(kinds.get(other.get("kind")), "role", "") == kinds.FIELD
               for other in beside)


def _says_which(field: profile.FieldProfile) -> bool:
    """Whether a number says which one, by its name: a whole one, that no word says to be a measure (« pop_region »)."""
    plain = "".join(char for char in unicodedata.normalize("NFKD", field.name.casefold()) if not unicodedata.combining(char))
    return field.kind == profile.INTEGER and not says_how_much(plain) and (
        plain in _LEVELS or any(word in _WHICH_ONE for word in re.split(r"[\W_]+|\d+$", plain)))


def _said(row: Mapping[str, Any], field: profile.FieldProfile, layer: profile.LayerProfile, chosen: bool) -> str:
    find = FOUND if chosen else FIND
    kind, shape = row["kind"], chart_format(row) if row["kind"] == CHART else ""
    number = field.kind in (profile.INTEGER, profile.REAL)
    measure = row.get("aggregate") if kind == STAT else HISTOGRAM if shape == HISTOGRAM else kind
    code = number and is_code(field.name)
    if measure in WHAT and (code or measure == "sum" and _says_which(field)):  # a sum of years, of districts
        return CODE.format(field=field.name, what=WHAT[measure].format(find=find))
    if field.distinct is None or kind in (STAT, RANGE):
        return ""
    whole = profile._measured(layer)  # a filter that leaves two features makes names of any field
    words = dict(field=field.name, values=f"more than {field.distinct}" if field.capped else field.distinct,
                 bars=MAX_BARS, features=layer.feature_count, find=find, narrow="" if chosen else NARROW)
    how_much = number and not code and not _says_which(field)
    if kind == VALUES:
        if field.distinct <= BOXES:
            return ""
        return (BOXES_DATES if field.kind == profile.DATE else BOXES_NUMBER if how_much else BOXES_LONG).format(
            most=BOXES, **words)
    if shape == HISTOGRAM:
        return HISTOGRAM_FEW.format(**words) if (
            whole and field.kind == profile.INTEGER and not field.capped and field.distinct <= MAX_BARS
            and (layer.feature_count or 0) >= FEW_EACH * field.distinct) else ""
    if field.kind == profile.DATE:
        return CHART_DATES.format(**words) if field.distinct > MAX_BARS else ""
    if how_much and field.distinct > MAX_BARS:
        return CHART_NUMBER.format(**words)
    if whole and field.kind == profile.TEXT and not field.capped and field.distinct > PIE_VALUES and (
            field.distinct >= profile.LABEL_UNIQUE * (layer.feature_count or 0)):
        return CHART_NAMES.format(**words)
    if field.distinct > MAX_VALUES:  # beside the widget that chooses the field, it may stay: no removal advised
        return CHART_LONG.format(**dict(words, find="" if chosen else find)).rstrip()
    return PIE_LONG.format(most=PIE_VALUES, **words) if shape == PIE and field.distinct > PIE_VALUES else ""


def piled(rows: Iterable[Mapping[str, Any]], made: Mapping[str, Any]) -> str:
    """What is said when ``made``, a count just added to the panel of ``rows`` (itself among them), counts one layer
    too many: said at the third one, once; "" otherwise. A share, a count for each feature of another layer and a figure
    set against the whole layer each say more than how many there are, and so do two counts of one layer (what is
    selected, what the map shows)."""
    if not _counts(made):
        return ""
    others = {row.get("layer_id") for row in rows if _counts(row) and row.get("id") != made.get("id")}
    return COUNTS.format(count=len(others) + 1) if (
        made.get("layer_id") not in others and len(others) + 1 == MANY_COUNTS) else ""


def _counts(row: Mapping[str, Any]) -> bool:
    return row.get("kind") == STAT and (row.get("aggregate") or "count") == "count" and row.get("look") != COMPARE

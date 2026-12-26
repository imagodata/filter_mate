# -*- coding: utf-8 -*-
"""How and where a widget shows, as the agent says it (26/12/2026, « plus de personnalisation »). Independent of QGIS
and Qt.

What the menu of a widget and a layout session set by hand, the agent could not: the name of a widget shown or not,
the widget folded or open, the pixels given to one that draws larger with them (``row_shape``), its place among the
widgets of its panel. They go in the ``options`` of create_widget and set_widget, beside what each kind takes
(``adapters/agent/modules_tools.WIDGET_OPTIONS``). None of them changes what a widget reads nor what it chose
(``model._SHOWN_KEYS``): set_widget takes them alone, and the widget is changed in its place, not remade.

The bench of the agent plays them on its dictionaries with the same functions (``scripts/agent_eval_modules.py``).
"""
from __future__ import annotations

from typing import Any, Dict, Mapping, Optional, Tuple

from . import model, row_shape
from .errors import WidgetError

LOOK = ("show_title", "folded", "height")
CARD = "card"  # of every kind already: "" takes the widget out of its card
PLACE = "position"
ALONE = (*LOOK, CARD)  # what set_widget takes without the whole of the widget, with its place

HEIGHT_NOT_TAKEN = ("height is for a widget that draws larger with it: a histogram, columns, a pie, a range with its "
                    "histogram. The results take options.lines; the others keep the height of what they show.")
# Said with a widget remade that no longer draws larger (bars now): it is remade, without the height
HEIGHT_LEFT = "The height was left out: as it is made now, this widget keeps the height of what it shows."
PLACE_REFUSED = ("options.position is the place of the widget among those of its panel: a whole number, 0 for the "
                 "top, {most} at most.")
GROWING = ("chart", row_shape.RANGE)  # the kinds one of which may draw larger: the others are refused before they are made


def checked(options: Mapping[str, Any]) -> None:
    """The options of ``LOOK`` among ``options`` are what they must be.

    Raises:
        WidgetError: One that is not, named.
    """
    for name in ("show_title", "folded"):
        if name in options and not isinstance(options[name], bool):
            raise WidgetError(f"{name} is true or false.")
    if "height" in options:
        height = options["height"]
        if isinstance(height, bool) or not isinstance(height, int) or not 0 <= height <= row_shape.MOST_HEIGHT:
            raise WidgetError(f"height is a whole number of pixels given beyond its own, 0 to {row_shape.MOST_HEIGHT} "
                              "(0 takes them back).")


def apart(options: Mapping[str, Any]) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """``(the options of the kind, those of the look)``: ``LOOK`` is set on the row once it is made (``shown``)."""
    return ({key: value for key, value in options.items() if key not in LOOK},
            {key: value for key, value in options.items() if key in LOOK})


def place_of(options: Any) -> Tuple[Any, Optional[int]]:
    """``(the options without their place, the place asked or None)``.

    Raises:
        WidgetError: A place that is not one of a panel.
    """
    if not isinstance(options, dict) or PLACE not in options:
        return options, None
    place = options[PLACE]
    if isinstance(place, bool) or not isinstance(place, int) or not 0 <= place < model.MAX_ROWS:
        raise WidgetError(PLACE_REFUSED.format(most=model.MAX_ROWS - 1))
    return {key: value for key, value in options.items() if key != PLACE}, place


def alone(given: Mapping[str, Any]) -> bool:
    """Whether what set_widget was given (its place aside) only changes how the widget shows: its options of
    ``ALONE``, with a title or not. Such a widget is changed in its place; any other is remade."""
    options = given.get("options")
    return set(given) <= {"title", "options"} and isinstance(options, dict) and bool(options) and set(options) <= set(
        ALONE)


def refused_before(kind: Any, look: Mapping[str, Any]) -> None:
    """A height asked for a kind that never draws larger is refused before the widget is made or remade.

    Raises:
        WidgetError: ``HEIGHT_NOT_TAKEN``.
    """
    if look.get("height") and kind not in GROWING:
        raise WidgetError(HEIGHT_NOT_TAKEN)


def shown(row: Mapping[str, Any], look: Mapping[str, Any]) -> Dict[str, Any]:
    """``row`` as ``look`` shows it (``LOOK``, and ``CARD``: "" takes the widget out of its card).

    Raises:
        WidgetError: A height given to a widget that keeps the height of what it shows.
    """
    out = dict(row)
    if "show_title" in look:
        out["show_title"] = look["show_title"]
    if "folded" in look:
        out.pop("collapsed", None)
        if look["folded"]:
            out["collapsed"] = True
    if CARD in look:
        out.pop(CARD, None)
        if str(look[CARD]).strip():
            out[CARD] = look[CARD]
    if "height" in look:
        if look["height"] and not row_shape.grows(out):
            raise WidgetError(HEIGHT_NOT_TAKEN)
        out = row_shape.with_height(out, look["height"])  # 0 takes back what was given
    return out


def remade(row: Mapping[str, Any], look: Mapping[str, Any]) -> Tuple[Dict[str, Any], str]:
    """``(row as look shows it, a word for the model)`` for a widget just remade: one that no longer draws larger is
    left without the height asked, and the word says so (``HEIGHT_LEFT``). A refusal then would say that nothing was
    done, of a widget that is remade and saved."""
    if look.get("height") and not row_shape.grows(row):
        return shown(row, {key: value for key, value in look.items() if key != "height"}), HEIGHT_LEFT
    return shown(row, look), ""


def told(row: Mapping[str, Any]) -> Dict[str, Any]:
    """How a widget shows when it is not the usual way, as the agent reads it: its name hidden, folded, taller, in
    a card. Nothing for a widget shown as any other."""
    return {**({"show_title": False} if row.get("show_title") is False else {}),
            **({"folded": True} if row.get("collapsed") is True else {}),
            **({"height": row["height"]} if row.get("height") else {}),
            **({CARD: row[CARD]} if row.get(CARD) else {})}

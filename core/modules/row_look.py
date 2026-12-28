# -*- coding: utf-8 -*-
"""How and where a widget shows, as the agent says it (26/12/2026, « plus de personnalisation »). Independent of QGIS
and Qt.

What the menu of a widget and a layout session set by hand, the agent could not: the name of a widget shown or not,
the widget folded or open, the pixels given to one that draws larger with them (``row_shape``), the icon of its button,
its place among the widgets of its panel. They go in the ``options`` of create_widget and set_widget, beside what each kind takes
(``adapters/agent/modules_tools.WIDGET_OPTIONS``). None of them changes what a widget reads nor what its panel
applied (``model._SHOWN_KEYS``): set_widget takes them alone, and the widget keeps its settings, it is not remade.

Not all of them show everywhere (review of 26/12/2026): laid out in groups, each widget is a card under its name,
and only a card folds; a card of several widgets folds with its first one. What is asked is kept all the same, for
the day the panel is laid out otherwise, and the model is told what shows nothing where the widget stands
(``unseen``); it reads back only what shows (``told``). The place of a widget is given where the dock shows it
(``LayoutEditor.place_row``, as the one a session gives) and in the panel, whose pass runs in the order shown:
spatial filters moved apply otherwise, and the model is told (``STEPS_MOVED``).

The bench of the agent plays them on its dictionaries with the same functions (``scripts/agent_eval_modules.py``).
"""
from __future__ import annotations

from typing import Any, Dict, Mapping, Optional, Sequence, Tuple

from . import icon_choice, icons, kinds, model, row_shape
from .errors import WidgetError

ICON = "icon"
LOOK = ("show_title", "folded", "height", ICON)
CARD = "card"  # of every kind already: "" takes the widget out of its card
PLACE = "position"
ALONE = (*LOOK, CARD)  # what set_widget takes without the whole of the widget, with its place

HEIGHT_NOT_TAKEN = ("height is for a widget that draws larger with it: a histogram, columns, a pie, a range with its "
                    "histogram. The results take options.lines; the others keep the height of what they show.")
# Said with a widget remade that no longer draws larger (bars now): it is remade, without the height
HEIGHT_LEFT = "The height was left out: as it is made now, this widget keeps the height of what it shows."
ICON_REFUSED = "icon is one of these words, or \"\" for the one of its kind: {words}."
ICON_NOT_TAKEN = "A count and statistics have no button, so no icon."
PLACE_REFUSED = ("options.position is the place of the widget among those of its panel: a whole number, 0 for the "
                 "top, {most} at most.")
GROWING = ("chart", row_shape.RANGE)  # the kinds one of which may draw larger: the others are refused before they are made
# What is said of an option kept that shows nothing where the widget stands. No brace: the tool formats its notes
NAME_ALWAYS = "A count and statistics always show their name: show_title changes nothing of this widget."
NAME_KEPT = ("show_title is kept and shows nothing yet: laid out in groups, each widget of this panel is a card under "
             "its name. It shows once the panel is laid out in rows (set_module, layout rows) or the widget stands in "
             "a card that is named (options.card).")
FOLD_KEPT = ("folded is kept and shows nothing yet: laid out in rows, only a count or statistics fold. It shows once "
             "the panel is laid out in groups (set_module, layout groups).")
ICON_KEPT = ("icon is kept and shows nothing yet: only the spatial filters of a panel that holds nothing else, and one "
             "turned off, have a button, which bears it.")
FOLD_CARD = "folded is kept and shows nothing: a card of several widgets folds with its first one, "
NOT_MOVED = ("The widget is not moved: it is shown in another panel or section than its own, where a layout session "
             "placed it, or the dock is busy.")
NOT_KEPT = ("It shows so now, but the project refused to keep the layout of its panels: closed and opened again, it shows "
            "them as before.")
STEPS_MOVED = ("The spatial filters of this panel apply in the order shown, each from what the one above left: this "
               "move changes what the panel filters at its next Filter (by itself, at the end of this turn, when it "
               "filters directly).")
ON_PAGE = ("On the page of the panels window, which arranges its tiles itself, it stands at rank {rank} of its panel, not "
           "{place}: dashboard.tiles of set_module gives a tile its place there.")
UNKNOWN_KIND = ("This widget is of a kind this version of FilterMate does not know: it is kept as it is, and only "
                "its place can be changed.")


def said(options: Any) -> Any:
    """``options`` as the model meant them: an option of the look or a place given null is not given, and a whole
    number written 80.0 is 80."""
    if not isinstance(options, dict):
        return options
    out = {key: value for key, value in options.items() if value is not None or key not in (*LOOK, PLACE)}
    for name in ("height", PLACE):
        if isinstance(out.get(name), float) and out[name].is_integer():
            out[name] = int(out[name])
    return out


def checked(options: Mapping[str, Any]) -> None:
    """The options of ``LOOK`` among ``options`` are what they must be.

    Raises:
        WidgetError: One that is not, named.
    """
    for name in ("show_title", "folded"):
        if name in options and not isinstance(options[name], bool):
            raise WidgetError(f"{name} is true or false.")
    if options.get(ICON) and not (isinstance(options[ICON], str) and icons.file_name(options[ICON]) in icons.OFFERED):
        raise WidgetError(ICON_REFUSED.format(words=", ".join(icons.WORDS)))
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
    options = said(options)
    if not isinstance(options, dict) or PLACE not in options:
        return options, None
    place = options[PLACE]
    if isinstance(place, bool) or not isinstance(place, int) or not 0 <= place < model.MAX_ROWS:
        raise WidgetError(PLACE_REFUSED.format(most=model.MAX_ROWS - 1))
    return {key: value for key, value in options.items() if key != PLACE}, place


def on_page(rank: Any, place: int, count: int) -> str:
    """What the model is told of a widget asked at ``place`` among the ``count`` of its panel, that stands at ``rank`` on
    the page of the panels window (None: not on it); "" when it is where it was asked."""
    if not isinstance(rank, int) or rank == min(place, count - 1):
        return ""
    return ON_PAGE.format(rank=rank, place=place)


def alone(given: Mapping[str, Any]) -> bool:
    """Whether what set_widget was given (its place aside) only changes how the widget shows: its options of
    ``ALONE``, with a title or not. Such a widget is changed in its place; any other is remade."""
    options = given.get("options")
    return set(given) <= {"title", "options"} and isinstance(options, dict) and bool(options) and set(options) <= set(
        ALONE)


def refused_before(kind: Any, look: Mapping[str, Any]) -> None:
    """A height asked for a kind that never draws larger, an icon for one without a button, is refused before the
    widget is made or remade.

    Raises:
        WidgetError: ``HEIGHT_NOT_TAKEN``, ``ICON_NOT_TAKEN``.
    """
    if look.get("height") and kind not in GROWING:
        raise WidgetError(HEIGHT_NOT_TAKEN)
    if look.get(ICON) and kinds.shows_only(kind):
        raise WidgetError(ICON_NOT_TAKEN)


def shown(row: Mapping[str, Any], look: Mapping[str, Any]) -> Dict[str, Any]:
    """``row`` as ``look`` shows it (``LOOK``, and ``CARD``: "" takes the widget out of its card).

    Raises:
        WidgetError: A height given to a widget that keeps the height of what it shows, an icon to one without a
            button.
    """
    out = dict(row)
    if look.get(ICON) and kinds.shows_only(row.get("kind")):
        raise WidgetError(ICON_NOT_TAKEN)
    if ICON in look:  # as picked in the grid of its menu; "": the one of its kind, which follows what it shows
        out[ICON] = model.icon_to_store(out, icons.file_name(look[ICON])) if look[ICON] else kinds.get(row["kind"]).icon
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
        if not look["height"]:
            out.pop("height", None)  # 0 takes back the pixels given; never the lines of the results (with_height)
        elif not row_shape.grows(out):
            raise WidgetError(HEIGHT_NOT_TAKEN)
        else:
            out = row_shape.with_height(out, look["height"])
    return out


def remade(row: Mapping[str, Any], look: Mapping[str, Any]) -> Tuple[Dict[str, Any], str]:
    """``(row as look shows it, a word for the model)`` for a widget just remade: one that no longer draws larger is
    left without the height asked, and the word says so (``HEIGHT_LEFT``). A refusal then would say that nothing was
    done, of a widget that is remade and saved."""
    if look.get("height") and not row_shape.grows(row):
        return shown(row, {key: value for key, value in look.items() if key != "height"}), HEIGHT_LEFT
    return shown(row, look), ""


def _card(tab: Mapping[str, Any], row_id: Any) -> Sequence[str]:
    """The widgets of the card ``row_id`` stands in, in ``tab`` as it is shown, in their order; () for a widget in no
    card. The rows of ``tab`` in the order they are shown: a card joins neighbours. Only a panel laid out in groups
    joins them (in rows each widget stands apart, ``ModuleTab._show_as_is``), and only the widgets without a button
    in its margin (``SharedCards._may_join``); a widget alone in a card it names stands in it too."""
    if model.layout_of(tab) != model.DEFAULT_LAYOUT:
        return ()
    rows = model.widget_rows(tab.get("rows", ()))
    keyed = model.keyed(rows)
    for _name, ids in model.shared_cards([dict(row, card="") if row["id"] in keyed else row for row in rows]):
        if row_id in ids:
            return ids
    return ()


def card_of(tab: Mapping[str, Any], row_id: Any) -> Sequence[str]:
    """The widgets that share the card of ``row_id`` in ``tab``, in their order; () for a widget in none (``_card``)."""
    return _card(tab, row_id)


def names(tab: Mapping[str, Any], row: Mapping[str, Any]) -> bool:
    """Whether ``row`` shows its name or not as its ``show_title`` says, where it stands in ``tab``: in a card it
    names, alone or with others, or in a panel laid out in rows. A count and statistics always show it, and so does
    any other widget of a panel laid out in groups, a card under its name (``ui/widgets/module_tab._style_rows``,
    ``shared_card``)."""
    if kinds.shows_only(row.get("kind")):
        return False
    return bool(_card(tab, row.get("id"))) or model.layout_of(tab) != model.DEFAULT_LAYOUT


def folds(tab: Mapping[str, Any], row: Mapping[str, Any]) -> bool:
    """Whether ``row`` folds as its ``collapsed`` says: a card does, each widget of a panel laid out in groups, a
    count and statistics anywhere; a card of several widgets folds with its first one."""
    card = _card(tab, row.get("id"))
    if card:
        return card[0] == row.get("id")
    return model.layout_of(tab) == model.DEFAULT_LAYOUT or kinds.shows_only(row.get("kind"))


def _has_button(tab: Mapping[str, Any], row: Mapping[str, Any]) -> bool:
    """Whether ``row`` has a button in ``tab``, which bears its icon (``model.keyed``)."""
    return row.get("id") in model.keyed(model.widget_rows(tab.get("rows", ())))


def _chosen_icon(row: Mapping[str, Any]) -> str:
    """The word of the icon chosen for ``row``; "" while it has the one of its kind."""
    kind = kinds.get(row.get("kind"))
    return "" if kind is None or row.get(ICON) in (None, "", kind.icon) else icon_choice.word_of(row[ICON])


def unseen(tab: Mapping[str, Any], row: Mapping[str, Any], look: Mapping[str, Any]) -> str:
    """What the model is told of the options of ``look`` that are kept and show nothing where ``row`` stands in
    ``tab``; "" when all of them show."""
    words = []
    if "show_title" in look and not names(tab, row):
        words.append(NAME_ALWAYS if kinds.shows_only(row.get("kind")) else NAME_KEPT)
    if look.get("folded") and not folds(tab, row):
        card = _card(tab, row.get("id"))
        words.append(FOLD_CARD + f"{card[0]}: fold that one to fold the card." if card else FOLD_KEPT)
    if look.get(ICON) and not _has_button(tab, row):
        words.append(ICON_KEPT)
    return " ".join(words)


def told(row: Mapping[str, Any], tab: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    """How a widget shows when it is not the usual way, as the agent reads it: its name hidden where its kind shows
    one (shown where it hides it), folded, taller, in a card, an icon chosen for its button. Only what shows where it stands in ``tab``: a name
    hidden says nothing of a card, that is always under its name. Nothing for a widget shown as any other."""
    name = row.get("show_title", True) is not False
    return {**({"show_title": name} if tab is not None and names(tab, row)
               and name != kinds.named_when_new(row.get("kind")) else {}),
            **({"folded": True} if row.get("collapsed") is True and (tab is None or folds(tab, row)) else {}),
            **({"height": row["height"]} if row.get("height") else {}),
            **({CARD: row[CARD]} if row.get(CARD) else {}),
            **({ICON: word} if (word := _chosen_icon(row)) and tab is not None and _has_button(tab, row) else {})}

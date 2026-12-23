"""Extend a field widget's known domain after rereading the same source, while retaining its criterion."""
from .widget_types import make_values


def refreshed_domain(previous, row):
    """Merge two validated range/value rows for the same layer and field, without changing either input.

    The source may already be filtered by this widget: a smaller reading must not remove its known choices or
    turn a selected bound into a free end. New extrema extend the domain; only a previously free end follows
    them. New categories are selected only when all categories were selected before. The values constructor
    enforces the category limit before the caller writes anything.
    """
    row = dict(row)
    if row["kind"] == "range":
        row.update(minimum=min(previous["minimum"], row["minimum"]),
                   maximum=max(previous["maximum"], row["maximum"]),
                   integer=previous["integer"] and row["integer"])
        row["low"] = row["minimum"] if previous["low"] == previous["minimum"] else previous["low"]
        row["high"] = row["maximum"] if previous["high"] == previous["maximum"] else previous["high"]
    elif row["kind"] == "values":
        values = list(previous["values"])
        for value in row["values"]:
            if value not in values:
                values.append(value)
        # Its ``coding`` stays: make_values adds it, never takes it; its look is the one of the row read again (the
        # form's, or « segments » for a few short values), not reset to none (review of set_widget, 23/12/2026)
        row = make_values(row, values=values, look=row.get("look") or "")
        if not all(value in previous["chosen"] for value in previous["values"]):
            row["chosen"] = list(previous["chosen"])
    return row

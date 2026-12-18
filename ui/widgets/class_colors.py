# -*- coding: utf-8 -*-
"""The colours of the classes of LiDAR points and how their points are written: without Qt, for the panels that are
read without it (the tests of their logic)."""
from typing import Dict, Optional

# Fixed swatch per class: ground brown, vegetation greens, building red,
# water blue, noise magenta, wires and towers yellow / orange.
CLASS_COLORS: Dict[int, str] = {
    0: "#9e9e9e", 1: "#bdbdbd", 2: "#a0703c", 3: "#b5d96b", 4: "#6cbf3f", 5: "#2e7d32",
    6: "#d9443a", 7: "#c050c0", 8: "#757575", 9: "#2f7fd8", 10: "#5d4037", 11: "#616161",
    12: "#757575", 13: "#f2c200", 14: "#f2a900", 15: "#e88a1a", 16: "#f2c200", 17: "#8d6e63",
    18: "#c050c0", 64: "#b04040", 65: "#c050c0", 66: "#cfd8dc", 67: "#e07a5f",
}
DEFAULT_CLASS_COLOR = "#9e9e9e"


def class_color(code: int) -> str:
    """Swatch colour (hex) of an ASPRS / LiDAR HD class."""
    return CLASS_COLORS.get(int(code), DEFAULT_CLASS_COLOR)


def format_count(count: Optional[int]) -> str:
    """Point count with a k / M / G suffix (``14_100_000`` -> ``"14.1 M"``); ``""`` when unknown."""
    if count is None or count < 0:
        return ""
    count = int(count)
    if count < 1000:
        return str(count)
    for scale, suffix in ((1e3, "k"), (1e6, "M"), (1e9, "G")):
        value = round(count / scale, 1)
        if value < 1000 or suffix == "G":
            return f"{value:.1f} {suffix}"
    return str(count)

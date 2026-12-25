# -*- coding: utf-8 -*-
"""The AGENT section of the accordion: a welcome, the conversation, and one line to ask.

The conversation is a plain text document styled by character formats, on purpose: what a
model writes can repeat what it read in a layer, and rich text would load the images and
follow the links it holds. Nothing here ever parses HTML.
"""
from __future__ import annotations

import html
import re
import time
import unicodedata
from contextlib import contextmanager
from typing import Any, Callable, List, Optional, Sequence, Tuple

from qgis.PyQt.QtCore import (
    QByteArray, QCoreApplication, QEvent, QLocale, QModelIndex, QRectF, QSettings, QSize, Qt, QTimer,
    QUrl, pyqtSignal,
)
from qgis.PyQt.QtGui import (
    QColor, QDesktopServices, QFont, QPainter, QPalette, QStandardItem, QStandardItemModel, QTextCursor, QTextLayout,
    QTextOption,
)
try:
    from qgis.PyQt.QtGui import QActionGroup
except ImportError:  # Qt5 keeps actions in QtWidgets
    from qgis.PyQt.QtWidgets import QActionGroup
from qgis.PyQt.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QCompleter, QDialog, QDialogButtonBox, QFormLayout, QFrame, QGridLayout, QHBoxLayout, QHeaderView, QLabel,
    QLineEdit, QMenu,
    QListWidget, QListWidgetItem, QMessageBox, QPlainTextEdit, QProgressBar, QPushButton,
    QScrollArea, QSizePolicy, QSpinBox, QStackedWidget, QStyle,
    QTabBar, QTabWidget, QToolButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget,
)

from .agent_thread import DONE_COLOR, AgentThread, ElidedButton, ElidedLabel, plain_tooltip
from .agent_units_gauge import UnitsGauge, cost_words
from .agent_activity import AgentActivityIcon, phase_label
from .agent_area_menu import AreaMenu
from .bubble_menu import CURSOR, BubbleMenu, bubble
from ...core.agent.example_prompts import (
    CATALOG as EXAMPLE_CATALOG, DATA, Facts, SHOWN as EXAMPLES_SHOWN, adjust as adjust_examples, pick as pick_examples,
)
from ...core.agent.example_places import Place, draw_places
from ...infrastructure.wording import labelled
from ...core.agent.mentions import mention_rows
from ...core.agent.skill_commands import completion_prefix, matching
from ...core.agent.tool_catalog import SETTINGS_TAB_ALIASES
from ...core.agent.modes import ACT, ASK, PLAN  # noqa: F401 - ASK and PLAN: a legacy mode set_mode takes
from ...core.agent.postures import ACT as POSTURE_ACT
from ...core.agent.postures import AUTO, PROPOSE, RESPOND, as_posture, posture_from_mode, posture_or_default, \
    posture_to_mode
from ...core.agent.request_log import short as short_request
from ...core.agent.memory import (
    ADD, EDIT, MAX_NOTES, MAX_SOURCE_NOTES, MAX_USER_NOTES, REMOVE, SCOPE_SOURCE, SCOPE_USER, Memory, Note,
    chosen as memory_chosen,
)
from ...core.agent.mcp_shared import EXTERNAL_MARK
from ...core.agent.open_data import (
    KIND_CKAN, KIND_GEOCODER, KIND_OPENDATASOFT, KIND_OVERPASS, KIND_WFS, KIND_WMS,
    KIND_WMTS, KIND_XYZ,
)
from ...core.agent.project_notes import MAX_NOTE_CHARS
from ...core.agent.providers import ALL_PRESETS, PRESETS
from ...core.agent.providers.base import check_base_url, without_credentials, without_key
from ...core.agent.served import CLOUD_ONLY
from ...core.agent.sources import (
    KIND_MCP, KIND_STAC, MAX_CUSTOM, ORIGIN_COMMUNITY, ORIGIN_LOCAL, ORIGIN_OFFICIAL, ORIGIN_USER, SOURCE_GROUPS, all_sources,
    custom_from_json, source_group,
    custom_to_json, guess_source_kind, make_source, source_draft,
)
from ..styles.mockup_design import FONT_FAMILY, effort_icon_key, effort_speed, plugin_is_dark, render_icon, tokens
from ..styles import accent_color
from ..styles.theme_manager import OWN_STYLE_PROPERTY

PANEL_NAME = "AGENT"
INPUT_HEIGHT = 32
_MENTION = re.compile(r"(?:^|(?<=\s))@([^\s@]*)$")  # "@" at the start of a word, and what follows it
THREAD_MIN_HEIGHT = 60  # the dock has to stay usable on small screens
BUTTON_SIZE = 26
ICON_SIZE = 16
ACTION_BUTTON_SIZE = 30
MORE_ICON_SIZE = 20  # px: the dots of the menu button
ACTION_ICON_SIZE = 18
PROGRESS_HEIGHT = 3
STATUS_MAX_HEIGHT = 48
GAUGE_WORDS_WIDTH = 480  # narrower, the words of the units left would cut the line beside them in two: the bar alone
WELCOME_ICON_SIZE = 36
_WELCOME_PAGE, _THREAD_PAGE, _HISTORY_PAGE, _READER_PAGE = 0, 1, 2, 3
_TURN_ROLE = Qt.ItemDataRole.UserRole
_STEP_ROLE = Qt.ItemDataRole.UserRole + 1
_RANK_ROLE = Qt.ItemDataRole.UserRole + 2  # the rank of the turn applied in the history of the agent (a step: its turn)
# The tabs of the history (2026-11-24): the turns of the open project, the requests of every project.
HISTORY_PROJECT, HISTORY_ALL, HISTORY_CONVERSATIONS, HISTORY_RECIPES = 0, 1, 2, 3
_CONVERSATION_ROLE = int(Qt.ItemDataRole.UserRole) + 20
_RECIPE_ROLE = int(Qt.ItemDataRole.UserRole) + 30

PRESET_LABELS = {"filtermate_cloud": "FilterMate Cloud", "anthropic": "Claude (Anthropic)", "mistral": "Mistral", "openai": "OpenAI", "ollama": "Ollama (local)"}
# Only what can be named without going stale: the user can type any model.
MODEL_SUGGESTIONS = {"anthropic": ("claude-haiku-5-5", "claude-sonnet-5-5", "claude-opus-5-5"),
                     "filtermate_cloud": ("claude-haiku-5-5", "claude-sonnet-5-5"),
                     "mistral": ("mistral-small-latest", "mistral-medium-latest", "mistral-large-latest")}
OLLAMA_TAGS_TIMEOUT_MS = 2000  # a local server answers at once; a missing one must not hold the dialog
OLLAMA_TAGS_MAX_BYTES = 1_000_000  # the list of the installed models: a few KB
OLLAMA_PULL_IDLE_MS = 60_000  # a download has no total timeout (several GB): only a silence of this long ends it
OLLAMA_PULL_MAX_LINE = 1_000_000  # a line of progress is a few hundred bytes: more is not Ollama
PULL_PERMILLE = 1000  # the progress bar of a download counts in thousandths: a size in bytes overflows its int


MAX_REQUEST_CHARS = 4000  # what the history keeps of a request (adapters/agent/turn_checkpoint.MAX_LABEL)
MAX_ACTIVITY_ENTRIES = 4  # what a click on the activity mark proposes, at most
MAX_ACTIVITY_PROPOSALS = 2  # of them, the improvements of the map the controller offers
ACTIVITY_MENU_TEXT_WIDTH = 340  # px: a longer request is cut with an ellipsis, whole in its tooltip
MAX_RECIPE_STEPS_SHOWN = 12  # steps listed in the menu of a recipe
# The entries of the feedback menu: the form, and its words in Vector > FilterMate (context FilterMate, translated).
FEEDBACK_ENTRIES = (("usage", "Give your opinion"), ("feature", "Suggest a feature"),
                    ("testers", "Test the experimental features"), ("services", "Training and services"))
_LAST_EXAMPLES = "filter_mate/agent/last_examples"  # the keys of the requests seen last on the welcome
_RECENT_PLACES = "filter_mate/agent/recent_example_places"
_FOLLOWUP_MODE = "filter_mate/agent/followup_mode"
_SUGGESTION_GUIDANCE = "filter_mate/agent/suggestion_guidance"
_AUTO_CONFIRMED = "filter_mate/agent/auto_confirmed"  # Auto was chosen once, after the question
EXAMPLES_SEEN_MS = 1500  # on screen this long, a set of requests counts as seen
FACTS_SETTLE_MS = 300  # a burst of changes of the project (layers loading) is read once, after it


def _tr(text: str) -> str:
    return QCoreApplication.translate("AgentPanel", text)


def breakable(text: str, longest: int = 24) -> str:
    """``text`` with places to wrap in each word longer than ``longest`` characters, as zero-width spaces: after its
    « @ . - _ / » (an e-mail address, a path), else every ``longest`` characters (a long word of a translation, a Thai
    sentence written without spaces). A label wraps between words only, and one long word made the welcome wider than
    a dock of 300 px. Never before a combining mark (Thai, Hindi: a mark cut from its letter is read apart by a screen
    reader): the place moves on to the end of the marks."""
    def cut(word: str) -> str:
        if len(word) <= longest:
            return word
        out, run = [], 0
        for index, char in enumerate(word):
            out.append(char)
            run += 1
            following = word[index + 1:index + 2]
            if (following and (char in "@./-_" or run >= longest)
                    and not unicodedata.category(following).startswith("M")):
                out.append("\u200b")
                run = 0
        return "".join(out)
    return re.sub(r"\S+", lambda match: cut(match.group(0)), text)


class _MultiSelectMenu(QMenu):
    """Keep independent checkboxes open; commands and exclusive choices follow normal menu behavior."""

    @staticmethod
    def _can_toggle(action) -> bool:
        if action is None or not action.isEnabled() or not action.isCheckable() or action.menu() is not None:
            return False
        group = action.actionGroup()
        return group is None or not group.isExclusive()

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802 - Qt name
        action = self.actionAt(event.pos())
        if event.button() == Qt.MouseButton.LeftButton and self._can_toggle(action):
            action.trigger()
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def keyPressEvent(self, event) -> None:  # noqa: N802 - Qt name
        action = self.activeAction()
        if event.key() in (Qt.Key.Key_Space, Qt.Key.Key_Return, Qt.Key.Key_Enter) and self._can_toggle(action):
            if not event.isAutoRepeat():
                action.trigger()
            event.accept()
            return
        super().keyPressEvent(event)


def _belongs_to_another(model: str, preset: str) -> bool:
    """Is ``model`` a model of a provider other than ``preset``, one the dialog knows (suggested, or a Claude name)?"""
    if not model:
        return False
    if any(model in names for name, names in MODEL_SUGGESTIONS.items() if name != preset):
        return True
    return model.startswith("claude-") and preset != "anthropic"


def _size_text(size: int) -> str:
    """A size in bytes as a person reads it: 3.4 GB, 820 MB."""
    return f"{size / 1e9:.1f} GB" if size >= 1e9 else f"{size / 1e6:.0f} MB"


def preset_label(name: str) -> str:
    """The name of a provider preset as the settings show it, in the language of QGIS."""
    translated = {"ollama": _tr("Ollama (local)")}
    return translated.get(name) or PRESET_LABELS.get(name, name)


def _example_context(key: str, facts: Facts) -> Tuple[Tuple[str, ...], str]:
    """The real layers and schema field used both by a request and its compact card."""
    if key in ('layers', 'filter_state', 'clear_all', 'export_gpkg', 'export_remote', 'layout', 'zoom_filtered'):
        return (), ''
    if key in ('sel_other_layers', 'sel_radius', 'zoom_selection', 'sel_attributes', 'sel_stats', 'people_selected', 'lidar_inside'):
        names = facts.selected_names
    elif key == 'cross_near':
        names = facts.vector_names[:2]
    elif key.startswith('lidar_'):
        names = (facts.active_name if facts.active == 'point_cloud' else facts.cloud_name,)
    elif key == 'slope_filter':
        names = (facts.elevation_name,) + facts.vector_names[:1]
    elif key == 'zonal':
        names = (facts.raster_name,) + facts.vector_names
    else:
        names = (facts.active_name,)
    field = ''
    if key in ('numeric_summary', 'slider_histogram'):
        field = facts.field('numeric')
    elif key in ('stats_active', 'labels'):
        field = facts.field('text')
    elif key == 'color_by':
        field = facts.field('text') or facts.field('numeric')
    return tuple(name for name in names if name), field


def example_text(key: str, facts: Optional[Facts] = None, place: Optional[Place] = None) -> str:
    """A request of the welcome (core/agent/example_prompts.py), in the language of QGIS; "" for an unknown key."""
    texts = {
        "layers": _tr("Which layers are in this project?"),
        "fields": _tr("Describe the fields of the active layer"),
        "lidar_describe": _tr("What does the point cloud contain?"),
        "numeric_summary": _tr("Give the minimum, maximum and mean of this field"),
        "sel_other_layers": _tr("Filter the other layers by the selection"),
        "sel_radius": _tr("Keep what lies within 500 m of the selection"),
        "cross_near": _tr("Keep what lies within 100 m of another layer"),
        "zoom_selection": _tr("Zoom to the selected features"),
        "zoom_filtered": _tr("Zoom to the features the filter keeps"),
        "sel_attributes": _tr("Show the attributes of the selected features"),
        "sel_stats": _tr("Count the selected features by category"),
        "stats_active": _tr("Count the active layer's features by type"),
        "filter_state": _tr("Which layers are filtered, and what is kept?"),
        "clear_all": _tr("Clear all the filters"),
        "visible": _tr("Keep only the features visible on the map"),
        "color_by": _tr("Color the active layer by its main field"),
        "raster_ramp": _tr("Color the active raster with a ramp"),
        "labels": _tr("Label the active layer with its names"),
        "export_gpkg": _tr("Export the filtered layers to a GeoPackage"),
        "export_active": _tr("Export the active layer to GeoJSON"),
        "export_remote": _tr("Save the remote layers to a GeoPackage"),
        "lidar_export": _tr("Export the LiDAR points to LAZ"),
        "slope": _tr("Map the slope of the active raster"),
        "hillshade": _tr("Add a shaded relief from the active raster"),
        "contours": _tr("Draw contour lines from the active raster"),
        "raster_stats": _tr("Give the min, max and mean of the raster"),
        "slope_filter": _tr("Keep the features on slopes over 15 %"),
        "zonal": _tr("Add the mean of the raster to each polygon"),
        "lidar_ground": _tr("Keep only the ground points of the cloud"),
        "lidar_inside": _tr("Keep the LiDAR points inside the selection"),
        "join": _tr("Join two layers by a common field"),
        "buffer_zone": _tr("Draw a 100 m zone around the active layer"),
        "pick_on_map": _tr("Let me pick features on the map"),
        "slider_histogram": _tr("A slider over a number field's histogram"),
        "raster_pipette": _tr("Arm the pipette on this raster"),
        "layout": _tr("Make a print layout of this map"),
        "relief": _tr("Make a relief map of this area with contours"),
        "elevation_view": _tr("Add the elevation of the map view"),
        "people_selected": _tr("How many people live in the selected area?"),
        "population_grid": _tr("Add a population grid of the map view"),
        "osm_cafes": _tr("Add the cafés here from OpenStreetMap"),
        "osm_cycle": _tr("Add the cycle paths of the map view"),
        "osm_trees": _tr("Add the trees and hedges of this area"),
        "dark_basemap": _tr("Put a dark basemap under my layers"),
        "add_basemap": _tr("Add a basemap to start the map"),
        "sentinel": _tr("Find a cloud-free Sentinel-2 image here"),
        "zoom_place": _tr("Zoom to this place"),
        "ods_toilets": _tr("Search Opendatasoft for public toilets"),
        "eurostat": _tr("Find unemployment by region on Eurostat"),
        "fr_communes": _tr("Add the municipalities from data.gouv.fr"),
        "fr_bikes": _tr("Find bike-share stations on data.gouv.fr"),
        "fr_buildings": _tr("Add the IGN buildings of the map view"),
        "fr_photos_1950": _tr("Add the 1950s aerial photos of this area"),
        "fr_flood": _tr("Add the flood zones of this area"),
        "fr_clay": _tr("Add the clay shrink-swell hazard map"),
        "gb_flood": _tr("Find flood risk data on data.gov.uk"),
        "ca_parks": _tr("Find park data on open.canada.ca"),
        "au_bushfire": _tr("Find bushfire data on data.gov.au"),
        "de_charging": _tr("Search GovData for charging stations"),
        "it_schools": _tr("Search dati.gov.it for school buildings"),
        "nl_bike_parking": _tr("Search data.overheid.nl for bike parking"),
        "jp_shelters": _tr("Search G-Spatial for evacuation shelters"),
        "br_municipalities": _tr("Add the municipalities of Brazil from IBGE"),
        "pl_municipalities": _tr("Add the municipalities of Poland from PRG"),
    }
    text = texts.get(key, "")
    if not text:
        return ""
    if place is not None:
        # The exact bounded destination is part of the editable request, not just a label on its button.
        return _tr("Around {place}, within {radius} km: {request}").format(
            place=place.label,
            radius=place.radius, request=text)
    if facts is None or not facts.known:
        return text
    example = next((item for item in EXAMPLE_CATALOG if item.key == key), None)
    if example is not None and example.group == DATA and key != 'people_selected':
        layer = facts.active_name or next(iter(facts.vector_names), '') or facts.raster_name or facts.cloud_name
        return _tr("In the area of {layer}: {request}").format(layer=f'“{layer}”', request=text) if layer else text
    names, field = _example_context(key, facts)
    layer = ', '.join(f'“{name}”' for name in names if name)
    if layer:
        text = _tr("For {layer}: {request}").format(layer=layer, request=text)
    if field:
        text += ' ' + _tr("Use the field {field}.").format(field=f'“{field}”')
    return text


def qgis_locale() -> str:
    """The language of QGIS, else of the system; the geography comes from the project or the gazetteer."""
    return str(QSettings().value("locale/userLocale", "") or "") or QLocale().name()


def example_needs(key: str) -> Tuple[str, ...]:
    """What a request of the welcome supposes of the project (core/agent/example_prompts.py)."""
    return next((example.needs for example in EXAMPLE_CATALOG if example.key == key), ())


def examples(previous: Sequence[str] = (), facts: Optional[Facts] = None) -> Tuple[Tuple[str, str], ...]:
    """``(key, text)`` of the requests offered on an empty conversation (mockup: Ready board), drawn again each time,
    all true of ``facts`` (the project now; unknown: only those that suppose nothing), none of ``previous`` when the
    catalog allows it."""
    return tuple((key, example_text(key)) for key in pick_examples(qgis_locale(), previous, facts=facts))


class _WelcomePage(QWidget):
    """The welcome of AGENT, which says when it comes on screen: its requests then count as seen."""

    shown = pyqtSignal()

    def showEvent(self, event) -> None:  # noqa: N802 - Qt name
        super().showEvent(event)
        self.shown.emit()


class ExampleButton(QPushButton):
    """A request of the welcome on one line, cut with … to the width of the dock (a translation can be longer than
    the panel is wide, and a button wide as its text would widen the dock); the whole request in its tooltip, and
    in the input line when clicked."""

    _PADDING = 24  # the 10 px of the style sheet on each side, its border, and a margin

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._request = ""
        self._summary = ""
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)

    def request(self) -> str:
        return self._request

    def set_request(self, text: str, summary: str = "") -> None:
        self._request = text
        self._summary = summary or text
        self.setToolTip(plain_tooltip(text))
        self.setAccessibleName(text)  # the whole request, not the cut one
        self._elide()

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt name
        super().resizeEvent(event)
        self._elide()

    def changeEvent(self, event) -> None:  # noqa: N802 - Qt name
        super().changeEvent(event)
        if event.type() == QEvent.Type.FontChange:  # the style sheet of the theme sets the font after the text
            self._elide()

    def _elide(self) -> None:
        room = max(self.width() - self._PADDING, 10)
        # "&" doubled: a button reads it as the mark of a shortcut and hides it.
        self.setText('\n'.join(self.fontMetrics().elidedText(line, Qt.TextElideMode.ElideRight, room)
                               for line in self._summary.splitlines()).replace("&", "&&"))


class AgentInput(QPlainTextEdit):
    """The line to ask (2026-11-24: several lines). It grows with what is typed, up to MAX_LINES; Enter sends,
    Ctrl+Enter pushes into a running request, Shift+Enter goes to the line; the arrows give the previous requests
    from its first and last line; Escape stops;
    "@" offers project layers; "/" at the start offers skills and inserts an editable command.

    The API of the QLineEdit it replaced is kept (``text``, ``setText``, ``insert``, ``returnPressed``): the panel,
    the benches and the takes of the site use it.
    """

    escape_pressed = pyqtSignal()
    returnPressed = pyqtSignal()  # noqa: N815 - the name of the QLineEdit signal it replaces
    push_pressed = pyqtSignal()
    draft_left = pyqtSignal()  # an earlier request takes the place of the draft
    alternate_send_pressed = pyqtSignal()
    MAX_LINES = 5
    HINT_LINES = 2  # of what a line that takes nothing yet says
    _hint = ""  # what the empty line says (placeholderText): drawn by paintEvent, not by Qt
    WIDEST_SKILLS = 480  # the list of the skills, in pixels, in a panel narrower than that
    MOST_LAYERS, MOST_SKILLS = 7, 12  # rows shown at once: 7 is the default of Qt; the skills come with their headings

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.last_key_time = 0.0  # time.monotonic() of the last key typed in the line
        self._history = []
        self._position = 0
        self._draft = ""
        # (id, name, qualifier) of the layers, for "@" rows that tell homonyms apart; the panel sets it.
        self.layer_rows: Callable[[], Sequence[tuple]] = lambda: ()
        self.skill_rows: Callable[[], Sequence[tuple]] = lambda: ()
        self.skill_family: Callable[[str], str] = lambda name: ""  # the heading a skill is listed under after a lone "/"
        self.skill_titled: Callable[[Any], bool] = lambda chosen: True  # whether its line says what it is (``matching``)
        # (name, what it does, the editable request it writes): the commands of the panel, offered with the skills. The
        # Designer workspace had four buttons for them (5.1.4).
        self.commands: Sequence[tuple] = ()
        self._completion_kind = ''
        self.hint_color: Optional[QColor] = None  # the muted text of the theme, set by the panel; else the palette's
        self.setTabChangesFocus(True)
        self.setLineWrapMode(QPlainTextEdit.LineWrapMode.WidgetWidth)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.document().setDocumentMargin(2)
        self._names_model = QStandardItemModel(self)
        self.completer = QCompleter(self._names_model, self)
        self.completer.setWidget(self)
        self.completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self.completer.setFilterMode(Qt.MatchFlag.MatchContains)
        self.completer.setCompletionMode(QCompleter.CompletionMode.PopupCompletion)
        self.completer.popup().installEventFilter(self)  # after that of the completer: this one is asked first
        self._mention_rows: list = []  # (label shown, text written) of the "@" popup, in its order
        self.completer.activated[QModelIndex].connect(self._insert_row)
        self.textChanged.connect(self._fit)
        self._fit()

    # --- the API of the QLineEdit ------------------------------------------------

    def text(self) -> str:
        return self.toPlainText()

    def setText(self, text: str) -> None:  # noqa: N802 - Qt name
        self.setPlainText(text)
        self.moveCursor(QTextCursor.MoveOperation.End)

    def insert(self, text: str) -> None:
        self.insertPlainText(text)

    def forget(self) -> None:
        self._history, self._position, self._draft = [], 0, ""

    def remember(self, text: str) -> None:
        if not self._history or self._history[-1] != text:
            self._history.append(text)
        self._position = len(self._history)

    # --- the hint of the empty line ----------------------------------------------
    # Drawn here, not by Qt. Qt 5.15 (QGIS 3) decides whether the placeholder of a QPlainTextEdit shows only when its
    # text changes: a hint set on a line that had already "changed" while it had none was never drawn, and the line
    # of the agent stayed blank and mute under QGIS 3.44 (2026-12-23; Qt 6 draws it). Qt is left without a
    # placeholder, so it is never drawn twice.

    def placeholderText(self) -> str:  # noqa: N802 - Qt name
        return self._hint

    def setPlaceholderText(self, text: str) -> None:  # noqa: N802 - Qt name
        text = text or ""
        if text != self._hint:
            self._hint = text
            self._fit()
            self.viewport().update()

    def changeEvent(self, event) -> None:  # noqa: N802 - Qt name
        super().changeEvent(event)
        if event.type() in (QEvent.Type.EnabledChange, QEvent.Type.FontChange) and self._hint:
            self._fit()

    def _hint_shown(self) -> list:
        """The lines the hint is drawn on. One, cut with "…", while the line takes a request: it is as tall as its
        text, and would lose a line at the first letter typed. HINT_LINES while it takes none, before the account is
        connected: nothing is typed over it, and « Connectez-vous à FilterMate C… » did not say what to do
        (25/12/2026, a dock of 327 px)."""
        room = self.viewport().width() - 2 * int(self.document().documentMargin())
        metrics = self.fontMetrics()
        if self.isEnabled() or room <= 0 or metrics.horizontalAdvance(self._hint) <= room:
            return [metrics.elidedText(self._hint, Qt.TextElideMode.ElideRight, room)]
        words = QTextLayout(self._hint, self.font())
        lines, start = [], 0
        words.beginLayout()
        while len(lines) < self.HINT_LINES:
            line = words.createLine()
            if not line.isValid():
                break
            line.setLineWidth(room)
            start = line.textStart()
            lines.append(self._hint[start:start + line.textLength()].strip())
        words.endLayout()
        # What is left after the last line is cut there
        return lines[:-1] + [metrics.elidedText(self._hint[start:].strip(), Qt.TextElideMode.ElideRight, room)]

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt name
        super().paintEvent(event)
        if not self._hint or not self.document().isEmpty():
            return
        block = self.firstVisibleBlock()
        if block.isValid() and block.layout() is not None and block.layout().preeditAreaText():
            return  # an input method is composing: its text is in the line, not yet in the document
        viewport = self.viewport()
        margin = int(self.document().documentMargin())
        room = viewport.rect().adjusted(margin, margin, -margin, 0)
        painter = QPainter(viewport)
        try:
            painter.setPen(self.hint_color if self.hint_color is not None
                           else self.palette().color(QPalette.ColorRole.PlaceholderText))
            where = QTextOption(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
            where.setWrapMode(QTextOption.WrapMode.NoWrap)
            where.setTextDirection(self.layoutDirection())  # at the right in Arabic, where the text is typed
            painter.drawText(QRectF(room), "\n".join(self._hint_shown()), where)
        finally:
            painter.end()

    # --- height ------------------------------------------------------------------

    def _fit(self) -> None:
        """As tall as its lines, MAX_LINES at most (then it scrolls), never less than one line of the panel."""
        lines = max(1, int(self.document().size().height()))
        if self._hint and not self.isEnabled() and self.document().isEmpty():
            lines = max(lines, len(self._hint_shown()))
        shown = min(lines, self.MAX_LINES)
        # What the frame, its padding and the margins of the document take, read rather than guessed: the sheet
        # and the style of each platform differ. Not from the viewport: Qt lays it out after the height set here, and a
        # line made lower and measured again at once kept the pixels it had just given back (25/12/2026).
        chrome = max(0, self.height() - self.contentsRect().height())
        needed = shown * self.fontMetrics().lineSpacing() + int(2 * self.document().documentMargin()) + chrome + 2
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded if lines > self.MAX_LINES
                                        else Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        height = max(INPUT_HEIGHT, needed)
        if height != self.height():
            self.setFixedHeight(height)

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt name
        super().resizeEvent(event)
        self._fit()  # a narrower line wraps into more lines

    # --- keys --------------------------------------------------------------------

    def event(self, event):
        # QWidget handles Tab as focus traversal before keyPressEvent. Complete a skill instead while its menu
        # is open; outside that menu the normal accessibility/focus traversal remains in place.
        if (event.type() == QEvent.Type.KeyPress and event.key() == Qt.Key.Key_Tab
                and getattr(self, '_completion_kind', '') == 'skill' and self.completer.popup().isVisible()):
            self.keyPressEvent(event)
            return True
        return super().event(event)

    def keyPressEvent(self, event) -> None:  # noqa: N802 - Qt name
        self.last_key_time = time.monotonic()  # a card arriving now does not take the focus (ConfirmCard.take_focus)
        key = event.key()
        popup = self.completer.popup()
        if popup.isVisible() and self._completion_kind == 'skill':
            if key in (Qt.Key.Key_Enter, Qt.Key.Key_Return, Qt.Key.Key_Tab):
                index = popup.currentIndex()
                if not index.isValid() or not index.flags() & Qt.ItemFlag.ItemIsEnabled:
                    index = self._first_choice()
                self._insert_row(index)
                popup.hide()
                event.accept()
                return
            if key == Qt.Key.Key_Escape:
                popup.hide()
                event.accept()
                return
        if popup.isVisible() and key in (Qt.Key.Key_Enter, Qt.Key.Key_Return, Qt.Key.Key_Escape, Qt.Key.Key_Tab,
                                         Qt.Key.Key_Backtab):
            event.ignore()  # the completer takes them: the name chosen, or the list closed
            return
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            if (event.modifiers() & Qt.KeyboardModifier.ControlModifier
                    and event.modifiers() & Qt.KeyboardModifier.ShiftModifier):
                self.alternate_send_pressed.emit()
            elif event.modifiers() & Qt.KeyboardModifier.ShiftModifier:
                self.insertPlainText("\n")
            elif event.modifiers() & Qt.KeyboardModifier.ControlModifier:
                self.push_pressed.emit()
            else:
                self.returnPressed.emit()
            return
        cursor = self.textCursor()
        if key == Qt.Key.Key_Escape:
            self.escape_pressed.emit()
        elif key == Qt.Key.Key_Up and self._position > 0 and self._on_first_line(cursor):
            if self._position == len(self._history):
                self._draft = self.text()
                self.draft_left.emit()
            self._position -= 1
            self.setText(self._history[self._position])
        elif key == Qt.Key.Key_Down and self._position < len(self._history) and self._on_last_line(cursor):
            self._position += 1
            self.setText(self._history[self._position] if self._position < len(self._history) else self._draft)
        else:
            super().keyPressEvent(event)
            self._offer_names()

    @staticmethod
    def _on_first_line(cursor: QTextCursor) -> bool:
        probe = QTextCursor(cursor)
        return not probe.movePosition(QTextCursor.MoveOperation.Up)

    @staticmethod
    def _on_last_line(cursor: QTextCursor) -> bool:
        probe = QTextCursor(cursor)
        return not probe.movePosition(QTextCursor.MoveOperation.Down)

    # --- "@" and the layers ----------------------------------------------------------

    def _typed_mention(self) -> Optional[str]:
        """What follows the "@" being typed at the cursor, None when the cursor is not in such a word."""
        cursor = self.textCursor()
        before = cursor.block().text()[:cursor.positionInBlock()]
        match = _MENTION.search(before)
        return match.group(1) if match else None

    def _offer_names(self) -> None:
        skill = completion_prefix(self.text()[:self.textCursor().position()])
        typed = skill if skill is not None else self._typed_mention()
        if typed is None:
            self.completer.popup().hide()
            return
        try:
            rows = (self._command_rows() + list(self.skill_rows())) if skill is not None \
                else mention_rows(self.layer_rows())
        except Exception:  # a project closing
            rows = []
        if not rows:
            self.completer.popup().hide()
            return
        if skill is not None and typed:
            rows = matching(typed, rows, self.skill_titled)  # by the names, then by the words of the titles: the completer filters nothing
        self._mention_rows = rows
        self._completion_kind = 'skill' if skill is not None else 'layer'
        self._fill_names(rows, self.skill_family if skill is not None and not typed else None)
        self.completer.setMaxVisibleItems(self.MOST_SKILLS if skill is not None else self.MOST_LAYERS)
        self.completer.setCompletionPrefix(typed if skill is None else "")
        if self.completer.completionCount() == 0:
            self.completer.popup().hide()
            return
        rect = self.cursorRect()
        rect.setWidth(max(160, self.completer.popup().sizeHintForColumn(0)
                          + self.completer.popup().verticalScrollBar().sizeHint().width()))
        if skill is not None:
            # Wider than a narrow panel, over the map: its titles were cut after two words
            rect.setWidth(min(rect.width(), max(self.WIDEST_SKILLS, self.viewport().width())))
        self.completer.complete(rect)
        if skill is not None:
            self.completer.popup().setCurrentIndex(self._first_choice())

    def _fill_names(self, rows: Sequence[tuple], heading: Optional[Callable[[str], str]] = None) -> None:
        """The labels of ``rows``, under the headings ``heading`` gives the skills (a row no one can choose)."""
        self._names_model.clear()
        last = ""
        for label, chosen in rows:
            family = heading(chosen) if heading is not None and isinstance(chosen, str) else ""
            if family and family != last:
                title = QStandardItem(family)
                font = QFont(self.completer.popup().font())
                font.setBold(True)
                title.setFont(font)
                title.setFlags(Qt.ItemFlag.NoItemFlags)
                self._names_model.appendRow(title)
                last = family
            item = QStandardItem(label)
            item.setEditable(False)
            item.setToolTip(plain_tooltip(label))
            self._names_model.appendRow(item)

    def _first_choice(self) -> QModelIndex:
        """The first row of the list that can be chosen, a heading being none."""
        model = self.completer.completionModel()
        found = (model.index(row, 0) for row in range(model.rowCount()))
        return next((index for index in found if index.flags() & Qt.ItemFlag.ItemIsEnabled), QModelIndex())

    def eventFilter(self, watched, event) -> bool:  # noqa: N802 - Qt name
        """The keys that move in the list of the skills go from one that can be chosen to another: the completer
        stops on nothing past the last one, then on the heading at the top, and Qt 6 turns no page past a heading."""
        if (event.type() == QEvent.Type.KeyPress and self._completion_kind == 'skill'
                and watched is self.completer.popup() and self._move_choice(event.key())):
            return True
        return super().eventFilter(watched, event)

    def _move_choice(self, key: int) -> bool:
        """The list moved by ``key``: round from one end to the other by a row, up to the ends by a page. False: a key
        that moves nothing here."""
        steps = {Qt.Key.Key_Up: -1, Qt.Key.Key_Down: 1, Qt.Key.Key_PageUp: 1 - self.MOST_SKILLS,
                 Qt.Key.Key_PageDown: self.MOST_SKILLS - 1}
        if key not in steps:
            return False
        popup, model, step = self.completer.popup(), self.completer.completionModel(), steps[key]
        rows = [row for row in range(model.rowCount()) if model.index(row, 0).flags() & Qt.ItemFlag.ItemIsEnabled]
        if not rows:
            return False
        current = popup.currentIndex().row() if popup.currentIndex().isValid() else -1
        at = rows.index(current) if current in rows else (-1 if step > 0 else len(rows))
        at = (at + step) % len(rows) if abs(step) == 1 else max(0, min(len(rows) - 1, at + step))
        popup.setCurrentIndex(model.index(rows[at], 0))
        if rows[at] and rows[at] - 1 not in rows:
            popup.scrollTo(model.index(rows[at] - 1, 0))  # its heading with it
            popup.scrollTo(model.index(rows[at], 0))
        return True

    def _insert_row(self, index: QModelIndex) -> None:
        """The "@..." typed becomes the row chosen: a name, or the id of one layer among homonyms."""
        if not index.isValid():
            return
        # QCompleter emits an index of its filtered completion model, whose row is not the row of
        # _mention_rows: choosing the first "tron..." completion inserted the first layer, "batiment".
        selected = index.data(Qt.ItemDataRole.DisplayRole)
        for label, inserted in self._mention_rows:
            if label == selected:
                if self._completion_kind == 'skill':
                    self._insert_skill(inserted)
                else:
                    self._insert_name(inserted)
                return

    def _command_rows(self) -> list:
        return [(f"/{name} \u2014 {detail}", ("command", name)) for name, detail, _text in self.commands]

    def _insert_skill(self, chosen) -> None:
        """``chosen``: the name of a skill, or ``("command", name)`` for a command of the panel (a skill of the same
        name, /styles, stays a skill)."""
        is_command = isinstance(chosen, tuple)
        name = chosen[1] if is_command else chosen
        cursor = self.textCursor()
        typed = completion_prefix(self.text()[:cursor.position()])
        if typed is None:
            return
        after = self.text()[cursor.position():]
        cursor.movePosition(QTextCursor.MoveOperation.Left, QTextCursor.MoveMode.KeepAnchor, len(typed) + 1)
        command = next((text for each, _detail, text in self.commands if each == name), None) if is_command else None
        if command is not None:  # a command of the panel: its editable request replaces what was typed
            cursor.insertText(command)
            self.setTextCursor(cursor)
            return
        cursor.insertText('/' + name + ('' if after and after[0].isspace() else ' '))
        self.setTextCursor(cursor)

    def _insert_name(self, name: str) -> None:
        """The "@..." typed becomes the name chosen, as the model reads it."""
        typed = self._typed_mention()
        cursor = self.textCursor()
        if typed is not None:
            cursor.movePosition(QTextCursor.MoveOperation.Left, QTextCursor.MoveMode.KeepAnchor, len(typed) + 1)
        cursor.insertText(name)
        self.setTextCursor(cursor)


def ask_plain(parent, title: str, text: str) -> bool:
    """A yes / no question whose text is never read as rich text: it quotes what a model wrote."""
    box = QMessageBox(parent)
    box.setWindowTitle(title)
    box.setTextFormat(Qt.TextFormat.PlainText)
    box.setText(text)
    box.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
    box.setDefaultButton(QMessageBox.StandardButton.No)
    box.show()
    box.raise_()  # the question can come from another application, the one in front
    box.activateWindow()
    answer = box.exec()
    box.deleteLater()
    return answer == QMessageBox.StandardButton.Yes


def ask_code(parent, title: str, text: str, code: str) -> bool:
    """Yes or no on code written by a model, or on a skill from elsewhere: the whole text is shown, as plain text,
    and No is the default.

    Every line is wrapped, a word too long too: what comes after thousands of spaces, or a line of 300 characters,
    was off to the right of the view, read by the model and not by the user (2026-11-13)."""
    dialog = QDialog(parent)
    dialog.setWindowTitle(title)
    dialog.resize(720, 520)
    layout = QVBoxLayout(dialog)
    label = QLabel(dialog)
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setWordWrap(True)
    label.setText(text)
    view = QPlainTextEdit(dialog)
    view.setReadOnly(True)
    view.setPlainText(code)
    mono = QFont("monospace")
    mono.setStyleHint(QFont.StyleHint.Monospace)
    view.setFont(mono)
    view.setLineWrapMode(QPlainTextEdit.LineWrapMode.WidgetWidth)
    view.setWordWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
    buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Yes | QDialogButtonBox.StandardButton.No, dialog)
    buttons.button(QDialogButtonBox.StandardButton.No).setDefault(True)
    buttons.button(QDialogButtonBox.StandardButton.No).setFocus()
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    layout.addWidget(label)
    layout.addWidget(view, 1)
    layout.addWidget(buttons)
    dialog.show()
    dialog.raise_()
    dialog.activateWindow()
    answer = dialog.exec()
    dialog.deleteLater()
    return answer == QDialog.DialogCode.Accepted


ANSWER_NO, ANSWER_ONCE, ANSWER_CONVERSATION = "no", "once", "conversation"


def ask_with_conversation(parent, title: str, text: str, scope: str = "") -> str:
    """Like ``ask_plain``, with a third answer: yes, and do not ask again in this conversation. ``scope``: what that
    answer covers, in a sentence (the card of the thread writes it under its buttons too)."""
    box = QMessageBox(parent)
    box.setWindowTitle(title)
    box.setTextFormat(Qt.TextFormat.PlainText)
    box.setText(text)
    if scope:
        box.setInformativeText(scope)
    always = box.addButton(_tr("Yes for this conversation"), QMessageBox.ButtonRole.AcceptRole)
    always.setToolTip(scope or _tr("This action runs without asking again until you start a new conversation, open "
                                   "another project or change the mode."))
    box.addButton(QMessageBox.StandardButton.Yes)
    no = box.addButton(QMessageBox.StandardButton.No)
    box.setDefaultButton(no)
    box.show()
    box.raise_()
    box.activateWindow()
    box.exec()
    clicked = box.clickedButton()
    answer = ANSWER_NO
    if clicked is always:
        answer = ANSWER_CONVERSATION
    elif clicked is not None and box.standardButton(clicked) == QMessageBox.StandardButton.Yes:
        answer = ANSWER_ONCE
    box.deleteLater()
    return answer


def source_group_titles() -> List[Tuple[str, str]]:
    """The groups of the sources (core/agent/sources.py, source_group) with their titles, in their order: the Sources
    tab of the settings and the menu of the panel."""
    titles = {"open_data": _tr("Open data platforms"), "imagery": _tr("Satellite imagery"),
              "basemaps": _tr("Basemaps"), "places": _tr("Place search"), "databases": _tr("Databases of QGIS"),
              "connectors": _tr("MCP connectors")}
    return [(key, titles[key]) for key in SOURCE_GROUPS]


class AgentPanel(QFrame):
    """Widgets only: the controller decides what happens."""

    send_requested = pyqtSignal(str)
    push_requested = pyqtSignal(str)
    queued_send_requested = pyqtSignal(str, str)
    queued_push_requested = pyqtSignal(str, str)
    mode_changed = pyqtSignal(str)  # the legacy mode of the one picked: Ask, Plan or Act (core/agent/modes.py)
    posture_changed = pyqtSignal(str)  # respond, propose, act or auto, picked under the line (core/agent/postures.py)
    effort_changed = pyqtSignal(str)  # empty: provider default, otherwise a supported reasoning level
    stop_requested = pyqtSignal()
    undo_requested = pyqtSignal()
    settings_requested = pyqtSignal()
    processing_catalogue_requested = pyqtSignal()
    library_requested = pyqtSignal()
    setup_requested = pyqtSignal()
    # « Try it on this project » of the welcome without a model: the agent on FilterMate Cloud
    # (ui/controllers/agent_welcome_cloud.py)
    try_cloud_requested = pyqtSignal()
    panels_requested = pyqtSignal()  # « + » of the dock, from the welcome: a duo built without the agent
    tour_requested = pyqtSignal()  # how FilterMate works, told in the thread (ui/controllers/welcome_tour.py)
    feedback_requested = pyqtSignal(str, str)  # a form of the feedback page of the site, and where it was clicked
    shown = pyqtSignal()  # the panel comes in view: its section opens, or the dock shows it
    new_conversation_requested = pyqtSignal()
    save_project_requested = pyqtSignal()
    microphone_requested = pyqtSignal()
    microphone_cancel_requested = pyqtSignal()
    redo_requested = pyqtSignal()
    history_requested = pyqtSignal()
    # The options of the agent from its network icon: the controller fills them when the menu opens.
    options_requested = pyqtSignal()
    source_toggled = pyqtSignal(str, bool)
    provider_chosen = pyqtSignal(str)  # the ``ident`` of the provider: the list may have changed since the menu opened
    provider_forgotten = pyqtSignal(str)
    settings_tab_requested = pyqtSignal(str)
    resend_requested = pyqtSignal(str)
    history_clear_requested = pyqtSignal()  # the list of the tab "All projects" emptied
    conversation_open_requested = pyqtSignal(str)
    step_undo_requested = pyqtSignal(int)
    compare_requested = pyqtSignal(int, int)  # the rank of a turn applied, its step (-1: the whole turn)
    card_compare_requested = pyqtSignal(object)  # the compare_key of a card of the thread (the controller set it)
    recipe_save_requested = pyqtSignal()
    recipe_run_requested = pyqtSignal(str)
    recipe_remove_requested = pyqtSignal(str)
    recipe_live_toggled = pyqtSignal(str, bool)
    layer_link_clicked = pyqtSignal(str)  # stable id of the layer clicked in an answer (legacy: its name)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName(PANEL_NAME)
        self._working = False
        self._running_posture = ""
        self._followup_mode = str(QSettings().value(_FOLLOWUP_MODE, "push"))
        # The questions of the panel (Auto, 5.1.4), apart so that a check can answer them without a window.
        self.ask_confirmation: Callable[[str, str], bool] = lambda title, text: ask_plain(self, title, text)
        self._send_stops = False
        self._speech_state = 'idle'
        self._speech_can_transcribe = False
        self._can_compare = False  # the dock has Compare and the history of the project
        self._in_answer = False
        self._ready = False
        self._by_hand = False  # the dock builds panels: the welcome says so while no model is set up
        # What the welcome without a model says of FilterMate Cloud: the trial the service offers (never promised before
        # it says so), and the words of the account after « Try it on this project » with the way out they lead to.
        self._cloud_offer = False
        self._cloud_words = ""
        self._cloud_way_out = ""
        # The state of QGIS and the project, read on the main thread by the controller (a ``Facts``); the requests of
        # the welcome follow it. None (a panel alone): unknown, and only requests that suppose nothing are offered.
        self.facts_provider: Optional[Callable[[], Facts]] = None
        self._examples_signature: Tuple[str, ...] = ()  # of the facts the requests on the welcome were drawn for
        self._examples_facts = Facts.unknown()  # the facts themselves
        self._hold = False  # a project is opening: the requests wait for it to settle
        self._facts_timer = QTimer(self)
        self._facts_timer.setSingleShot(True)
        self._facts_timer.setInterval(FACTS_SETTLE_MS)
        self._facts_timer.timeout.connect(self.refresh_examples)
        self.setStyleSheet(
            # Its own sheet wins over the rules of the accordion, which size every tool button as a section tab.
            f"QToolButton {{ min-width: {BUTTON_SIZE}px; max-width: {BUTTON_SIZE}px; min-height: {BUTTON_SIZE}px; "
            f"max-height: {BUTTON_SIZE}px; padding: 0; margin: 0; }}"
            "QToolButton::menu-indicator { image: none; }"
            f"QTextEdit, QListWidget {{ font-family: '{FONT_FAMILY}', sans-serif; }}"
            "")

        self.stack = QStackedWidget(self)
        self.stack.setObjectName("stackedWidget_agent")
        welcome = QScrollArea(self)  # it must not make the section taller than a small screen allows
        welcome.setObjectName("scrollArea_agent_welcome")
        welcome.setFrameShape(QFrame.Shape.NoFrame)
        welcome.setWidgetResizable(True)
        welcome.setMinimumHeight(THREAD_MIN_HEIGHT)
        welcome.setWidget(self._build_welcome())
        self.stack.addWidget(welcome)
        self.thread = AgentThread(lambda: self._tokens(), self._dark, self.undo_requested.emit, self,
                                  self.card_compare_requested.emit)
        self.thread.setMinimumHeight(THREAD_MIN_HEIGHT)
        self.thread.on_layer = self.layer_link_clicked.emit
        self.stack.addWidget(self.thread)
        self.stack.addWidget(self._build_history())
        self.stack.addWidget(self._build_reader())
        # The accordion gives the section a fixed height: the pages take what is left above the input, never
        # more (a stacked widget otherwise asks for the tallest of its pages, the hidden ones included).
        self.stack.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Ignored)
        self.stack.setMinimumHeight(THREAD_MIN_HEIGHT)

        self.progress = QProgressBar(self)
        self.progress.setObjectName("progressBar_agent")
        self.progress.setRange(0, 0)
        self.progress.setTextVisible(False)
        self.progress.setFixedHeight(PROGRESS_HEIGHT)
        self.progress.setVisible(False)

        self.status = QLabel(self)
        self.status.setObjectName("label_agent_status")
        self.status.setWordWrap(True)
        self.status.setTextFormat(Qt.TextFormat.PlainText)  # it can quote a provider or a model
        # A wrapping label reports a tall minimum at its narrowest: it must not push the input out of the section.
        self.status.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.status.setMaximumHeight(STATUS_MAX_HEIGHT)
        self.status.setVisible(False)  # only while it says something: the input sits right under the thread
        self.units_gauge = UnitsGauge(self)  # the units left of the Cloud account, once it said them
        self.fix_button = QPushButton(_tr("Open the settings"), self)
        self.fix_button.setObjectName("pushButton_agent_fix")
        self.fix_button.setVisible(False)
        self.fix_button.clicked.connect(self.settings_requested)
        self.undo_button = QPushButton(_tr("Undo this turn"), self)
        self.undo_button.setObjectName("pushButton_agent_undo")
        self.undo_button.clicked.connect(self.undo_requested)
        # Redo beside Undo (S2): one action bar under the thread instead of Undo here and Redo in the history only.
        self.redo_button = QPushButton(_tr("Redo"), self)
        self.redo_button.setObjectName("pushButton_agent_redo")
        self.redo_button.setToolTip(_tr("Do again the turn Undone last"))
        self.redo_button.clicked.connect(self.redo_requested)
        self.set_can_undo(False)
        self.set_can_redo(False)

        actions = QHBoxLayout()
        actions.setContentsMargins(0, 0, 0, 0)
        actions.setSpacing(4)
        self.activity_icon = AgentActivityIcon(self)
        # A click on the mark proposes actions that fit the moment (``_activity_entries``); the menu is filled when it
        # opens. ``activity_proposals`` is the controller's: the map improvements of core/agent/map_advice.py now, as
        # ``(label, what a click does)``.
        self.activity_proposals: Callable[[], Sequence[Tuple[str, Callable[[], None]]]] = lambda: ()
        # A bubble that the mark says (5.1.5): its tail points at the mark, its header says what the agent does now.
        self.activity_menu = BubbleMenu(self.activity_icon)
        self.activity_menu.setObjectName("menu_agent_activity")
        self.activity_menu.setToolTipsVisible(True)
        self._activity_menu_filled = False  # filled by ``open_activity_menu`` already: placed by its real size
        self.activity_menu.aboutToShow.connect(self._on_activity_menu_about_to_show)
        # At rest with a provider and something on the map, a click makes the agent look at the map and propose
        # (the controller sets ``look_starter``: True when the turn began); otherwise it opens the menu.
        self.look_starter: Callable[[], bool] = lambda: False
        self.activity_icon.clicked.connect(self._on_activity_clicked)
        # A right click always opens the menu: the look at the map takes the click, and the menu is still within reach.
        self.activity_icon.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.activity_icon.customContextMenuRequested.connect(lambda _position: self.open_activity_menu())
        self.activity_icon.hint_provider = self._look_cost
        actions.addWidget(self.activity_icon)
        actions.addWidget(self.status, 1)
        actions.addStretch(0)  # the gauge stays at the right while the status says nothing and is hidden
        actions.addWidget(self.units_gauge)
        actions.addWidget(self.fix_button)
        actions.addWidget(self.undo_button)
        actions.addWidget(self.redo_button)

        # A request sent while the agent works waits here, in view, and goes when the request under way ends
        # (2026-11-24: Enter did nothing then, and the text stayed in the line).
        self._queue = []
        # The identifier of the request the draft opens, once FilterMate Cloud transcribed a dictation for it, and those
        # of the messages waiting: the dictation and the request it became are one in the usage of the account.
        self.draft_request = ""
        self._queued_requests = {}
        self._queue_holds = 0
        self._queue_paused = False
        self.queue_row = QFrame(self)
        self.queue_row.setObjectName("frame_agent_queued")
        queue_layout = QHBoxLayout(self.queue_row)
        queue_layout.setContentsMargins(8, 3, 4, 3)
        queue_layout.setSpacing(6)
        self.queue_label = ElidedLabel("", self.queue_row)
        self.queue_label.setObjectName("label_agent_queued")
        self.queue_push = QPushButton(_tr("Send now"), self.queue_row)
        self.queue_push.setObjectName("pushButton_agent_queued_push")
        self.queue_push.setFlat(True)
        self.queue_push.setCursor(Qt.CursorShape.PointingHandCursor)
        self.queue_push.setToolTip(_tr("Send the first waiting message to the running agent"))
        self.queue_push.clicked.connect(self._push_queued)
        self.queue_cancel = QPushButton("\u2715", self.queue_row)
        self.queue_cancel.setObjectName("pushButton_agent_queued_cancel")
        self.queue_cancel.setFlat(True)
        self.queue_cancel.setCursor(Qt.CursorShape.PointingHandCursor)
        self.queue_cancel.setToolTip(_tr("Do not send it"))
        self.queue_cancel.clicked.connect(self.cancel_queued)
        queue_layout.addWidget(self.queue_label, 1)
        queue_layout.addWidget(self.queue_push)
        queue_layout.addWidget(self.queue_cancel)
        self.queue_row.setVisible(False)

        self.input = AgentInput(self)
        self.input.setObjectName("lineEdit_agent_input")
        self.input.setPlaceholderText(_tr("Ask for a filter…"))
        self.input.returnPressed.connect(self._on_send)
        self.input.push_pressed.connect(self._on_push)
        self.input.alternate_send_pressed.connect(lambda: self._on_send(alternate=True))
        self.input.layer_rows = lambda: self._layer_rows()  # (id, name, qualifier): the controller sets the layers
        self.mention_source: Callable[[], Sequence] = lambda: ()  # the controller sets it: the layers "@" offers
        self.input.escape_pressed.connect(self._on_escape)

        self.send_button = QToolButton(self)
        self.send_button.setObjectName("toolButton_agent_send")
        self.send_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.send_button.setIconSize(QSize(ICON_SIZE, ICON_SIZE))
        self.send_button.clicked.connect(self._on_send_or_stop)

        self.microphone_button = QToolButton(self)
        self.microphone_button.setObjectName('toolButton_agent_microphone')
        self.microphone_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.microphone_button.setIconSize(QSize(ICON_SIZE, ICON_SIZE))
        self.microphone_button.clicked.connect(self.microphone_requested)
        self.microphone_button.setToolTip(_tr('Dictate with the microphone'))
        self.microphone_button.setAccessibleName(_tr('Dictate with the microphone'))

        # The menu of the button "\u22ef" (5.1.4): seven entries, two levels. What the row under the line holds (mode,
        # effort, History, New conversation) and what the settings hold (the export folder, the MCP server, the
        # microphone, the Designer workspace, the recipes of the History) is not repeated here. The network mark above
        # it only shows what the agent does: no menu of its own.
        menu = _MultiSelectMenu(self)
        menu.setObjectName("menu_agent_more")
        self.sources_menu = _MultiSelectMenu(_tr("Sources"), menu)  # several sources ticked in a row, the menu open
        self.sources_menu.setObjectName("menu_agent_sources")
        menu.addMenu(self.sources_menu)
        self.models_menu = menu.addMenu(_tr("Model"))
        self.models_menu.setObjectName("menu_agent_models")
        # The work area of the agent: automatic unless chosen, the title says what it is now (``agent_area_menu.py``).
        self.area_menu = AreaMenu(menu)
        menu.addMenu(self.area_menu)
        self._option_menus = []
        menu.aboutToShow.connect(self.options_requested)
        menu.aboutToShow.connect(self.area_menu.refresh_title)
        menu.addSeparator()
        self.save_project_action = menu.addAction(_tr("Save project and layers\u2026"))
        self.save_project_action.triggered.connect(self.save_project_requested)
        self.settings_action = menu.addAction(_tr("Settings\u2026"))
        self.settings_action.triggered.connect(self.settings_requested)
        self.cloud_action = menu.addAction(_tr('Cloud account…'))
        self.cloud_action.setVisible(False)
        self.cloud_action.triggered.connect(lambda: self.settings_tab_requested.emit('cloud'))
        menu.addSeparator()
        self.help_menu = menu.addMenu(_tr("Help"))
        self.help_menu.setObjectName("menu_agent_help")
        self.tour_action = self.help_menu.addAction(_tr("How FilterMate works"))
        self.tour_action.triggered.connect(self.tour_requested)
        self.setup_action = self.help_menu.addAction(_tr("Set up FilterMate\u2026"))
        self.setup_action.triggered.connect(self.setup_requested)
        # The forms of the feedback page of the site, as in Vector > FilterMate (infrastructure/feedback_forms.py): that
        # page lists them all, the click opens it at the opinion form.
        self.feedback_action = self.help_menu.addAction(_tr("Give feedback\u2026"))
        self.feedback_action.triggered.connect(lambda: self.feedback_requested.emit("usage", "agent-menu"))
        self.more_button = QToolButton(self)
        self.more_button.setObjectName("toolButton_agent_more")
        self.more_button.setText("\u22ef")
        self.more_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.more_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.more_button.setToolTip(_tr("More actions"))
        self.more_button.setAccessibleName(_tr("More actions"))
        self.more_button.setMenu(menu)
        bubble(menu, self.more_button)  # a bubble from the button, its submenus too (bubble_menu.py)
        self.more_menu = menu

        ask = QHBoxLayout()
        ask.setContentsMargins(0, 0, 0, 0)
        ask.setSpacing(6)
        ask.addWidget(self.input, 1)
        ask.addWidget(self.microphone_button, 0, Qt.AlignmentFlag.AlignBottom)
        ask.addWidget(self.send_button, 0, Qt.AlignmentFlag.AlignBottom)  # at the last line of a request that grew

        self.speech_row = QFrame(self)
        self.speech_row.setObjectName('frame_agent_speech')
        speech_layout = QVBoxLayout(self.speech_row)
        speech_layout.setContentsMargins(8, 6, 8, 6)
        speech_layout.setSpacing(6)
        speech_status = QHBoxLayout()
        self.speech_label = ElidedLabel('', self.speech_row)
        self.speech_label.setObjectName('label_agent_speech')
        self.speech_label.setTextFormat(Qt.TextFormat.PlainText)
        self.speech_cancel = QPushButton(_tr('Cancel'), self.speech_row)
        self.speech_cancel.setObjectName('pushButton_agent_speech_cancel')
        self.speech_cancel.setFlat(True)
        self.speech_cancel.clicked.connect(self.microphone_cancel_requested)
        speech_status.addWidget(self.speech_label, 1)
        speech_status.addWidget(self.speech_cancel)
        speech_layout.addLayout(speech_status)
        self.speech_finish = ElidedButton(_tr('Stop recording and transcribe'), self.speech_row)
        self.speech_finish.setObjectName('pushButton_agent_speech_finish')
        self.speech_finish.setAccessibleName(_tr('Stop recording and transcribe'))
        self.speech_finish.setCursor(Qt.CursorShape.PointingHandCursor)
        self.speech_finish.clicked.connect(self.microphone_requested)
        speech_layout.addWidget(self.speech_finish)
        self.speech_progress = QProgressBar(self.speech_row)
        self.speech_progress.setObjectName('progressBar_agent_speech')
        self.speech_progress.setRange(0, 0)
        self.speech_progress.setTextVisible(False)
        self.speech_progress.setFixedHeight(PROGRESS_HEIGHT)
        self.speech_progress.hide()
        speech_layout.addWidget(self.speech_progress)
        self.speech_row.setVisible(False)

        self.destination = ElidedLabel("", self)
        self.destination.setObjectName("label_agent_destination")
        self.destination.setTextFormat(Qt.TextFormat.PlainText)
        self.destination.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        destination_policy = self.destination.sizePolicy()
        destination_policy.setRetainSizeWhenHidden(True)  # keep the groups apart without a provider
        self.destination.setSizePolicy(destination_policy)
        self.destination.setVisible(False)

        # The mode of the agent (2026-11-22, four since 5.1.4): Answer changes nothing, Propose shows each change first,
        # Act does it, Auto asks only for code, settings and connectors. Under the line, always in view: the user knows
        # what the next request will be allowed to do. Auto is picked here only, never by default.
        self.mode_button = QToolButton(self)
        self.mode_button.setObjectName("toolButton_agent_mode")
        self.mode_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.mode_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        # The mode in words (5.1.4): the decision that matters most for safety was an icon read as "play".
        self.mode_button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.mode_button.setIconSize(QSize(ACTION_ICON_SIZE, ACTION_ICON_SIZE))
        self.mode_button.setMinimumHeight(ACTION_BUTTON_SIZE)
        mode_menu = QMenu(self.mode_button)
        mode_menu.setObjectName("menu_agent_mode")
        self._mode_actions = {}
        for posture, label, words in (
                (RESPOND, _tr("Answer"), _tr("answers and reads, changes nothing")),
                (PROPOSE, _tr("Propose"), _tr("shows each change before applying it")),
                (POSTURE_ACT, _tr("Act"), _tr("does it, with the data of your sources; asks before files, removals, "
                                              "deletions and other addresses")),
                (AUTO, _tr("Auto"), _tr("does everything; asks only before code, settings and connectors"))):
            action = mode_menu.addAction(f"{label} \u2014 {words}")
            action.setCheckable(True)
            action.triggered.connect(lambda _checked=False, chosen=posture: self._pick_mode(chosen))
            self._mode_actions[posture] = (action, label)
        self.mode_button.setMenu(mode_menu)
        bubble(mode_menu, self.mode_button)
        self._mode = ""
        self._posture = ""
        self.set_mode(ACT)

        self.effort_button = QToolButton(self)
        self.effort_button.setObjectName("toolButton_agent_effort")
        self.effort_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.effort_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.effort_button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
        self.effort_button.setIconSize(QSize(ACTION_ICON_SIZE, ACTION_ICON_SIZE))
        self.effort_button.setFixedSize(ACTION_BUTTON_SIZE, ACTION_BUTTON_SIZE)
        self._effort_levels, self._effort, self._effort_actions = (), "", {}
        self.set_effort_options((), "")

        # Enter while the agent works guides the running request, or queues: the default is a setting now (Settings,
        # Provider tab), the other way is Ctrl+Shift+Enter. Nothing of it on the row.
        self._followup_actions = {}

        # A new conversation in one click once something was asked, and the History next to it, as words.
        self.new_button = QPushButton(_tr("New"), self)
        self.new_button.setObjectName("pushButton_agent_new")
        self.new_button.setFlat(True)
        self.new_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.new_button.setToolTip(_tr("Start afresh: the agent forgets this conversation, the changes stay"))
        self.new_button.clicked.connect(self.new_conversation_requested)
        self.history_button = QPushButton(_tr("History"), self)
        self.history_button.setObjectName("pushButton_agent_history")
        self.history_button.setFlat(True)
        self.history_button.setCheckable(True)
        self.history_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.history_button.setToolTip(_tr("What was asked, what changed, applied or undone"))
        self.history_button.clicked.connect(self._on_history_button)
        self._row_labels = True  # the words of History and New: dropped when the row is too narrow (``_fit_row``)
        navigation_buttons = QHBoxLayout()
        navigation_buttons.setContentsMargins(0, 0, 0, 0)
        navigation_buttons.setSpacing(6)
        navigation_buttons.addWidget(self.history_button)
        navigation_buttons.addWidget(self.new_button)
        navigation_buttons.addWidget(self.more_button)

        # The mode and the effort on the left, History, New and the menu on the right, with equal gaps inside each
        # group.
        settings_buttons = QHBoxLayout()
        settings_buttons.setContentsMargins(0, 0, 0, 0)
        settings_buttons.setSpacing(6)
        settings_buttons.addWidget(self.mode_button)
        settings_buttons.addWidget(self.effort_button)
        under = QHBoxLayout()
        under.setContentsMargins(0, 0, 0, 0)
        under.setSpacing(6)
        under.addLayout(settings_buttons)
        under.addWidget(self.destination, 1)
        under.addLayout(navigation_buttons)

        # Icon-only buttons of the thread's action bar keep the input usable in a narrow dock; their labels stay in
        # tooltips and accessible names. The buttons of the History carry their words.
        for button, title in ((self.undo_button, _tr("Undo this turn")),
                              (self.redo_button, _tr("Redo"))):
            detail = button.toolTip()
            button.setToolTip(f"{title}\n{detail}" if detail and detail != title else title)
            button.setText("")
            button.setAccessibleName(title)
            button.setProperty("fm_agent_action", True)
            button.setFixedSize(ACTION_BUTTON_SIZE, ACTION_BUTTON_SIZE)
            button.setIconSize(QSize(ACTION_ICON_SIZE, ACTION_ICON_SIZE))
            button.setCursor(Qt.CursorShape.PointingHandCursor)
        for button in (self.history_button, self.new_button):
            button.setProperty("fm_agent_chip", True)
            button.setIconSize(QSize(ACTION_ICON_SIZE, ACTION_ICON_SIZE))
        self.stack.currentChanged.connect(self._refresh_new_button)

        self._designer_mode = False  # the Designer workspace of the settings (the controller keeps the choice)
        self._set_commands()

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        layout.addWidget(self.progress)  # a thin bar under the header while the agent works (mockup)
        layout.addWidget(self.stack, 1)
        layout.addLayout(actions)
        layout.addWidget(self.queue_row)
        layout.addLayout(ask)
        layout.addWidget(self.speech_row)
        layout.addLayout(under)
        self.set_ready(False)
        self.set_followup_mode(self._followup_mode)
        self.set_working(False)
        self._setup_accessibility()
        self._fit_row()
        self.input.textChanged.connect(self._refresh_send_action)
        self.input.textChanged.connect(self._forget_empty_draft)
        self.input.draft_left.connect(lambda: setattr(self, "draft_request", ""))  # an earlier request, sent again
        self._refresh_look()

    def _setup_accessibility(self) -> None:
        """Names the controls for screen readers, and orders Tab from the line outward (S5)."""
        self.input.setAccessibleName(_tr("Request to the agent"))
        self.input.setAccessibleDescription(self.input.placeholderText())
        self.send_button.setAccessibleName(_tr("Send the request"))
        self.send_button.setAccessibleDescription(_tr("Enter sends in the selected mode. Esc stops. Ctrl+Shift+Enter uses the other mode."))
        self.history_button.setAccessibleName(_tr("Show the history"))
        self.new_button.setAccessibleName(_tr("Start a new conversation"))
        self.undo_button.setAccessibleName(_tr("Undo this turn"))
        self.redo_button.setAccessibleName(_tr("Redo the undone turn"))
        self.queue_cancel.setAccessibleName(_tr("Take the waiting requests back to the line"))
        self.setTabOrder(self.input, self.microphone_button)
        self.setTabOrder(self.microphone_button, self.send_button)
        self.setTabOrder(self.send_button, self.activity_icon)
        self.setTabOrder(self.activity_icon, self.speech_finish)
        self.setTabOrder(self.speech_finish, self.speech_cancel)
        self.setTabOrder(self.speech_cancel, self.mode_button)
        self.setTabOrder(self.mode_button, self.effort_button)
        self.setTabOrder(self.effort_button, self.history_button)
        self.setTabOrder(self.history_button, self.new_button)
        self.setTabOrder(self.new_button, self.more_button)
        self.setTabOrder(self.more_button, self.undo_button)
        self.setTabOrder(self.undo_button, self.redo_button)
        self.setTabOrder(self.redo_button, self.queue_push)
        self.setTabOrder(self.queue_push, self.queue_cancel)

    def _layer_rows(self) -> list:
        """(id, name, group) of the layers "@" offers: the group tells layers of the same name apart."""
        try:
            layers = list(self.mention_source())
        except Exception:  # a project closing
            return []
        try:
            from qgis.core import QgsProject
            root = QgsProject.instance().layerTreeRoot()
        except Exception:  # without a tree every layer stands by its name
            root = None
        rows = []
        for layer in layers:
            try:
                qualifier = ""
                if root is not None:
                    node = root.findLayer(layer.id())
                    parent = node.parent() if node is not None else None
                    if parent is not None and parent is not root:
                        qualifier = parent.name() or ""
                rows.append((layer.id(), layer.name(), qualifier))
            except Exception:  # one unreadable layer hides no other
                import logging
                logging.getLogger(__name__).debug("Layer omitted from agent mentions: unreadable layer", exc_info=True)
                continue
        return rows

    def _build_history(self) -> QWidget:
        """The History, in the section in place of the thread (5.1.4, never a window): the turns of this project and
        what each one changed, the requests of every project, the conversations kept, the recipes."""
        page = QFrame(self)
        page.setObjectName("frame_agent_history")
        self.back_button = QPushButton(_tr("Back to the conversation"), page)
        self.back_button.setObjectName("toolButton_agent_back")
        self.back_button.setFlat(True)
        self.back_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.back_button.setIconSize(QSize(ICON_SIZE, ICON_SIZE))
        self.back_button.setToolTip(_tr("Back to the conversation"))
        self.back_button.setAccessibleName(_tr("Back to the conversation"))
        self.back_button.clicked.connect(self.show_thread)
        self.history_count = ElidedLabel("", page)
        self.history_count.setObjectName("label_agent_history_count")
        self.history_count.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        header_bar = QWidget(page)
        header_bar.setObjectName("widget_agent_history_header")
        header = QHBoxLayout(header_bar)
        header.setContentsMargins(6, 4, 10, 4)
        header.setSpacing(8)
        header.addWidget(self.back_button)
        header.addWidget(self.history_count, 1)  # takes what is left, on the right

        # Project changes, individual requests, conversations restored without replaying their actions, recipes.
        self.history_tabs = QTabBar(page)
        self.history_tabs.setObjectName("tabBar_agent_history")
        self.history_tabs.setDrawBase(False)
        self.history_tabs.setExpanding(False)
        self.history_tabs.setUsesScrollButtons(False)  # a narrow dock cuts the words of the tabs, never hides a tab
        self.history_tabs.setElideMode(Qt.TextElideMode.ElideRight)
        self.history_tabs.addTab(_tr("This project"))
        self.history_tabs.addTab(_tr("All projects"))
        self.history_tabs.addTab(_tr("Conversations"))
        self.history_tabs.addTab(_tr("Recipes"))
        self.history_tabs.setTabToolTip(HISTORY_PROJECT, _tr("The requests of this project and what they changed"))
        self.history_tabs.setTabToolTip(HISTORY_ALL, _tr("The requests of every project kept on this computer"))
        self.history_tabs.setTabToolTip(HISTORY_CONVERSATIONS, _tr(
            'Up to 200 recent conversations on this computer. Other projects open for reading only.'))
        self.history_tabs.setTabToolTip(HISTORY_RECIPES, _tr("Run again the changes of a request, without the model"))
        self.history_tabs.currentChanged.connect(self._on_history_tab)

        def new_list(name: str, label: str) -> QListWidget:
            widget = QListWidget(page)
            widget.setObjectName(name)
            widget.setWordWrap(True)
            widget.setFrameShape(QFrame.Shape.NoFrame)
            widget.setAccessibleName(label)
            widget.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            return widget

        self.history_list = new_list("listWidget_agent_history", _tr("The requests of this project"))
        self.history_list.itemSelectionChanged.connect(self._on_turn_selected)
        self.global_list = new_list("listWidget_agent_history_all", _tr("The requests of every project"))
        self.global_list.itemSelectionChanged.connect(self._on_turn_selected)
        self.conversation_list = new_list("listWidget_agent_conversations", _tr("The conversations kept"))
        self.conversation_list.itemSelectionChanged.connect(self._on_turn_selected)
        self.conversation_list.itemDoubleClicked.connect(lambda _item: self._open_selected_conversation())
        self.recipe_list = new_list("listWidget_agent_recipes", _tr("The recipes of this project"))
        self.recipe_list.itemSelectionChanged.connect(self._on_recipe_selected)
        # What the recipe selected will do, read before it runs.
        self.recipe_steps_view = QPlainTextEdit(page)
        self.recipe_steps_view.setObjectName("plainTextEdit_agent_recipe_steps")
        self.recipe_steps_view.setReadOnly(True)
        self.recipe_steps_view.setFrameShape(QFrame.Shape.NoFrame)
        self.recipe_steps_view.setMaximumHeight(96)
        self.recipe_steps_view.setAccessibleName(_tr("The steps of the recipe"))
        self.recipe_steps_view.setVisible(False)
        recipes_page = QWidget(page)
        recipes_layout = QVBoxLayout(recipes_page)
        recipes_layout.setContentsMargins(0, 0, 0, 0)
        recipes_layout.setSpacing(0)
        self.recipe_empty = QLabel(_tr("No recipe in this project yet. Select a request in This project and keep it "
                                       "as a recipe."), recipes_page)
        self.recipe_empty.setObjectName("label_agent_recipes_empty")
        self.recipe_empty.setWordWrap(True)
        self.recipe_empty.setTextFormat(Qt.TextFormat.PlainText)
        self.recipe_empty.setContentsMargins(12, 12, 12, 12)
        recipes_layout.addWidget(self.recipe_empty)
        recipes_layout.addWidget(self.recipe_list, 1)
        recipes_layout.addWidget(self.recipe_steps_view)
        self.history_pages = QStackedWidget(page)
        self.history_pages.addWidget(self.history_list)
        self.history_pages.addWidget(self.global_list)
        self.history_pages.addWidget(self.conversation_list)
        self.history_pages.addWidget(recipes_page)
        self._project_count_text = ""
        self._global_count_text = ""
        self._conversation_count_text = ''
        self._recipe_count_text = ""

        def footer_button(name: str, text: str, tip: str = "", checkable: bool = False) -> QPushButton:
            button = ElidedButton(text, page)
            button.setObjectName(name)
            button.setAccessibleName(text)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setCheckable(checkable)
            button.setToolTip(plain_tooltip(f"{text}\n{tip}" if tip else text))
            return button

        self.history_undo_button = footer_button("pushButton_agent_history_undo", _tr("Undo the last"))
        self.history_undo_button.clicked.connect(self.undo_requested)
        self.history_redo_button = footer_button("pushButton_agent_history_redo", _tr("Redo"))
        self.history_redo_button.clicked.connect(self.redo_requested)
        self.step_button = footer_button("pushButton_agent_history_step", _tr("Undo back to here"),
                                         _tr("The layers as they were before this step of the last request"))
        self.step_button.setEnabled(False)
        self.step_button.clicked.connect(self._undo_to_selected_step)
        self.compare_button = footer_button("pushButton_agent_history_compare", _tr("Compare"),
                                            _tr("The map before this request or step left of a line, the map now on "
                                                "its right"))
        self.compare_button.setEnabled(False)
        self.compare_button.clicked.connect(self._compare_selected)
        self.resend_button = footer_button("pushButton_agent_resend", _tr("Send again"))
        self.resend_button.setEnabled(False)
        self.resend_button.clicked.connect(self._resend_selected)
        self.save_recipe_button = footer_button(
            "pushButton_agent_history_recipe", _tr("Save as recipe"),
            _tr("Keep the changes of this request to run them again without the model. Only the last request that "
                "changed something can be kept."))
        self.save_recipe_button.setEnabled(False)
        self.save_recipe_button.clicked.connect(self.recipe_save_requested)
        self.open_conversation_button = footer_button("pushButton_agent_open_conversation", _tr('Open conversation'))
        self.open_conversation_button.setEnabled(False)
        self.open_conversation_button.clicked.connect(self._open_selected_conversation)
        self.clear_global_button = footer_button(
            "pushButton_agent_history_clear", _tr("Empty the list"),
            _tr("Forget the requests of every project kept on this computer; the turns of the open project stay"))
        self.clear_global_button.clicked.connect(self.history_clear_requested)
        self.recipe_run_button = footer_button("pushButton_agent_recipe_run", _tr("Run without the model"))
        self.recipe_run_button.setEnabled(False)
        self.recipe_run_button.clicked.connect(self._run_selected_recipe)
        self.recipe_live_button = footer_button("pushButton_agent_recipe_live", _tr("Run again when its source is saved"),
                                                checkable=True)
        self.recipe_live_button.setEnabled(False)
        self.recipe_live_button.clicked.connect(self._toggle_selected_recipe_live)
        self.recipe_remove_button = footer_button("pushButton_agent_recipe_remove", _tr("Remove"))
        self.recipe_remove_button.setEnabled(False)
        self.recipe_remove_button.clicked.connect(self._remove_selected_recipe)
        # The buttons wanted by the tab and the selection, in this order, two or three to a row (``_arrange_footer``).
        self._footer_order = (self.history_undo_button, self.history_redo_button, self.resend_button,
                              self.save_recipe_button, self.compare_button, self.step_button,
                              self.clear_global_button, self.open_conversation_button, self.recipe_run_button,
                              self.recipe_live_button, self.recipe_remove_button)
        self._footer_wanted = set()
        footer = QWidget(page)
        footer.setObjectName("widget_agent_history_footer")
        self._footer_grid = QGridLayout(footer)
        self._footer_grid.setContentsMargins(8, 6, 8, 6)
        self._footer_grid.setHorizontalSpacing(6)
        self._footer_grid.setVerticalSpacing(4)

        layout = QVBoxLayout(page)
        layout.setContentsMargins(1, 1, 1, 1)
        layout.setSpacing(0)
        layout.addWidget(header_bar)
        layout.addWidget(self.history_tabs)
        layout.addWidget(self.history_pages, 1)
        layout.addWidget(footer)
        self._recipes = []
        self._can_save_recipe = False
        self._recipe_request = ""
        self._history_footer = footer
        for button in self._footer_order:
            button.setVisible(False)
        self._on_history_tab(HISTORY_PROJECT)
        return page

    def _build_reader(self) -> QWidget:
        """A conversation of another project, read in place of the thread: nothing of it is replayed, applied or sent
        to a model (5.1.4: it opened a window before)."""
        page = QFrame(self)
        page.setObjectName("frame_agent_reader")
        self.reader_back_button = QPushButton(_tr("Back to the history"), page)
        self.reader_back_button.setObjectName("pushButton_agent_reader_back")
        self.reader_back_button.setFlat(True)
        self.reader_back_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.reader_back_button.setIconSize(QSize(ICON_SIZE, ICON_SIZE))
        self.reader_back_button.setAccessibleName(_tr("Back to the history"))
        self.reader_back_button.clicked.connect(self.show_history)
        self.reader_title = ElidedLabel("", page)
        self.reader_title.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.reader_title.setObjectName("label_agent_reader_title")
        header_bar = QWidget(page)
        header_bar.setObjectName("widget_agent_reader_header")
        header = QHBoxLayout(header_bar)
        header.setContentsMargins(6, 4, 10, 4)
        header.setSpacing(8)
        header.addWidget(self.reader_back_button)
        header.addWidget(self.reader_title, 1)
        self.reader_note = QLabel(_tr("Read only: this conversation belongs to another project. Nothing in it is "
                                      "replayed or sent."), page)
        self.reader_note.setObjectName("label_agent_reader_note")
        self.reader_note.setWordWrap(True)
        self.reader_text = QPlainTextEdit(page)
        self.reader_text.setObjectName("plainTextEdit_agent_reader")
        self.reader_text.setReadOnly(True)
        self.reader_text.setFrameShape(QFrame.Shape.NoFrame)
        self.reader_text.setAccessibleName(_tr("The conversation"))
        layout = QVBoxLayout(page)
        layout.setContentsMargins(1, 1, 1, 1)
        layout.setSpacing(0)
        layout.addWidget(header_bar)
        layout.addWidget(self.reader_note)
        layout.addWidget(self.reader_text, 1)
        return page

    def show_conversation_reader(self, title: str, path: str, lines: Sequence[str]) -> None:
        """Read a conversation of another project here: its project, then its lines, as plain text."""
        self.reader_title.set_full_text(path or _tr("Project path unavailable"))
        self.reader_title.setAccessibleName(title)
        self.reader_text.setPlainText("\n\n".join(lines))
        self.reader_text.moveCursor(QTextCursor.MoveOperation.Start)
        self.stack.setCurrentIndex(_READER_PAGE)
        self.reader_text.setFocus()

    def _fit_footer(self) -> None:
        """Two buttons to a row in a narrow section, three in a wider one."""
        wanted = [button for button in self._footer_order if button in self._footer_wanted]
        columns = 2 if self.width() < 470 else 3
        if self.history_tabs.currentIndex() == HISTORY_RECIPES:
            columns = 1  # the words of a recipe's buttons are long: one to a row, whole
        while self._footer_grid.count():
            self._footer_grid.takeAt(0)
        for position, button in enumerate(wanted):
            self._footer_grid.addWidget(button, position // columns, position % columns)
        for button in self._footer_order:  # after the layout took them: it hides a widget it reparents
            button.setVisible(button in self._footer_wanted)
        for column in range(3):
            self._footer_grid.setColumnStretch(column, 1 if column < columns else 0)
        self._history_footer.setVisible(bool(wanted))

    def _on_history_tab(self, index: int) -> None:
        """What the tab offers: this project its undo and redo, the line selected its actions; all projects Send again
        and Empty the list; the conversations Open; the recipes Run, Run live and Remove."""
        self.history_pages.setCurrentIndex(index)
        self.history_count.set_full_text((self._project_count_text, self._global_count_text,
                                          self._conversation_count_text, self._recipe_count_text)[index])
        self._on_turn_selected()

    def _current_history_list(self) -> QListWidget:
        return (self.history_list, self.global_list, self.conversation_list, self.recipe_list)[
            self.history_tabs.currentIndex()]

    def set_conversations(self, entries, project: str, active: str) -> None:
        self.conversation_list.clear()
        palette, dark = self._tokens(), self._dark()
        for entry in entries:
            item = QListWidgetItem()
            item.setData(_CONVERSATION_ROLE, entry['id'])
            here = entry['project'] == project
            item.setData(_CONVERSATION_ROLE + 1, here)
            when = time.strftime('%d/%m %H:%M', time.localtime(entry['updated']))
            place = _tr('this project') if here else entry['path'] or _tr('Project path unavailable')
            state = _tr('current') if entry['id'] == active else ''
            item.setToolTip(plain_tooltip(place))
            self._history_row(item, when, short_request(entry['title']), place, state, True,
                              palette, dark, target=self.conversation_list)
        self._conversation_count_text = _tr('{} conversation(s)').format(len(entries))
        if self.history_tabs.currentIndex() == HISTORY_CONVERSATIONS:
            self.history_count.set_full_text(self._conversation_count_text)
        self._on_turn_selected()

    def _open_selected_conversation(self) -> None:
        items = self.conversation_list.selectedItems()
        if items and not self._working:
            self.conversation_open_requested.emit(str(items[0].data(_CONVERSATION_ROLE)))

    def set_global_history(self, entries, project_path: str = "") -> None:
        """``entries``: the requests of every project (core/agent/request_log.py), oldest first; those of the open
        project (``project_path``) say so."""
        dark = self._dark()
        palette = self._tokens()
        self.global_list.clear()
        words = {"changed": "", "unchanged": _tr("no change"), "stopped": _tr("stopped"), "failed": _tr("failed")}
        for item_data in entries:
            moment = time.localtime(item_data.get("time") or 0)
            when = time.strftime("%d/%m %H:%M", moment)
            request = item_data.get("request") or _tr("(no request)")
            here = bool(project_path) and item_data.get("path") == project_path
            project = _tr("this project") if here else (item_data.get("project") or _tr("project never saved"))
            layers = ", ".join(item_data.get("layers") or ()) or words.get(item_data.get("outcome"), "")
            where = " · ".join(part for part in (project, layers) if part)
            shown = short_request(request)  # the row shows the first lines; "Send again" resends the whole request
            item = QListWidgetItem()
            item.setData(_TURN_ROLE, item_data.get("request") or "")
            item.setToolTip(plain_tooltip(f"{time.strftime('%Y-%m-%d %H:%M', moment)}  {shown}\n{where}"
                                          + (f"\n{item_data.get('path')}" if item_data.get("path") else "")))
            self._history_row(item, when, shown, where, "", True, palette, dark, target=self.global_list)
        self.global_list.scrollToBottom()
        self._global_count_text = _tr("all projects · {} request(s)").format(len(entries))
        if self.history_tabs.currentIndex() == HISTORY_ALL:
            self.history_count.set_full_text(self._global_count_text)
        self._on_turn_selected()

    def show_history(self) -> None:
        self.stack.setCurrentIndex(_HISTORY_PAGE)

    def show_thread(self) -> None:
        self.stack.setCurrentIndex(_THREAD_PAGE if not self.thread.is_empty() else _WELCOME_PAGE)

    def _on_history_button(self) -> None:
        """The button of the row opens the History, and closes it again: back to the conversation."""
        if self.history_shown:
            self.show_thread()
        else:
            self.history_requested.emit()
        self._refresh_new_button()

    @property
    def history_shown(self) -> bool:
        """The History, or a conversation read from it, is in place of the thread."""
        return self.stack.currentIndex() in (_HISTORY_PAGE, _READER_PAGE)

    def set_history(self, turns, can_undo: bool, can_redo: bool) -> None:
        """``turns``: dicts with time, request, layers, applied; oldest first."""
        dark = self._dark()
        palette = self._tokens()
        self.history_list.clear()
        last_applied = max((index for index, turn in enumerate(turns) if turn.get("applied")), default=-1)
        for position, turn in enumerate(turns):
            when = time.strftime("%H:%M", time.localtime(turn.get("time") or 0))
            layers = ", ".join(turn.get("layers") or ())
            request = turn.get("request") or _tr("(no request)")
            # A turn that changed nothing has nothing to undo: no state (mockup: History board).
            state = "" if not layers else (_tr("applied") if turn.get("applied") else _tr("undone"))
            item = QListWidgetItem()
            item.setData(_TURN_ROLE, turn.get("request") or "")
            if turn.get("applied"):  # the turns applied come first, oldest first: the rank is the place in the list
                item.setData(_RANK_ROLE, position)
            item.setToolTip(plain_tooltip(f"{when}  {request}\n{layers or _tr('no change')}"
                                          + (f" · {state}" if state else "")))
            self._history_row(item, when, request, layers or _tr("no change"), state, bool(turn.get("applied")),
                              palette, dark)
            if position == last_applied:  # the steps of the last request can be undone one by one
                for number, label in enumerate(turn.get("steps") or ()):
                    step = QListWidgetItem()
                    step.setData(_TURN_ROLE, "")
                    step.setData(_STEP_ROLE, number)
                    step.setData(_RANK_ROLE, position)
                    step.setToolTip(plain_tooltip(label))
                    self._history_row(step, "", f"{number + 1}. {label}", "", "", True, palette, dark, step=True)
        self.history_list.scrollToBottom()
        self._project_count_text = _tr("this project · {} turn(s)").format(len(turns))
        if self.history_tabs.currentIndex() == HISTORY_PROJECT:
            self.history_count.set_full_text(self._project_count_text)
        self.history_count.setStyleSheet(f"color: {palette['fm_text_muted']};")
        self.history_undo_button.setEnabled(can_undo and not self._working)
        self.history_redo_button.setEnabled(can_redo and not self._working)
        self._on_turn_selected()

    def _history_row(self, item: QListWidgetItem, when: str, request: str, layers: str, state: str, applied: bool,
                     palette: dict, dark: bool, step: bool = False, target: Optional[QListWidget] = None) -> None:
        """One line of the history: time, request, what it changed, applied or undone; an undone one is dimmed. A
        screen reader hears the same words in one sentence (the line is a widget it cannot read by parts)."""
        target = target if target is not None else self.history_list
        muted = palette["fm_text_muted"]
        row = QWidget(target)
        row.setObjectName("widget_agent_history_row")
        row.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)  # the list keeps the selection
        layout = QHBoxLayout(row)
        layout.setContentsMargins(24 if step else 10, 6 if step else 8, 10, 6 if step else 8)
        layout.setSpacing(10)
        if when:
            time_label = QLabel(when, row)
            time_label.setStyleSheet(f"font-size: 11px; color: {muted};")
            layout.addWidget(time_label, 0, Qt.AlignmentFlag.AlignTop)
        column = QVBoxLayout()
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(2)
        title = ElidedLabel(request, row)
        title.setStyleSheet(f"font-size: {12 if step else 13}px; color: {palette['fm_text'] if applied and not step else muted};")
        column.addWidget(title)
        if layers:
            sub = ElidedLabel(layers, row)
            sub.setStyleSheet(f"font-size: 11px; color: {muted};")
            column.addWidget(sub)
        layout.addLayout(column, 1)
        if state:
            state_label = QLabel(state, row)
            state_label.setStyleSheet(f"font-size: 11px; color: {DONE_COLOR['dark' if dark else 'light'] if applied else muted};")
            layout.addWidget(state_label, 0, Qt.AlignmentFlag.AlignTop)
        for label in row.findChildren(QLabel):
            label.setTextFormat(Qt.TextFormat.PlainText)
            label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        spoken = ", ".join(part for part in (when, request, layers, state) if part)
        row.setAccessibleName(spoken)
        item.setData(Qt.ItemDataRole.AccessibleTextRole, spoken)
        target.addItem(item)
        item.setSizeHint(row.sizeHint())
        target.setItemWidget(item, row)

    def _on_turn_selected(self) -> None:
        tab = self.history_tabs.currentIndex()
        items = self._current_history_list().selectedItems()
        conversation = tab == HISTORY_CONVERSATIONS
        self.open_conversation_button.setEnabled(conversation and bool(items) and not self._working)
        self.open_conversation_button.set_full_text(_tr('Open conversation') if not items or
                                                    items[0].data(_CONVERSATION_ROLE + 1) else _tr('Read conversation'))
        self.open_conversation_button.setAccessibleName(self.open_conversation_button._full)
        step = items[0].data(_STEP_ROLE) if items else None
        typed_here = (bool(items) and step is None and bool(items[0].data(_TURN_ROLE))
                      and not str(items[0].data(_TURN_ROLE) or "").startswith(EXTERNAL_MARK))
        self.resend_button.setEnabled(typed_here and not self._working)
        self.step_button.setEnabled(step is not None and not self._working)
        # A turn undone is no longer on the map; while the agent works, the map is changing under the comparison.
        rank = items[0].data(_RANK_ROLE) if items else None
        self.compare_button.setEnabled(rank is not None and not self._working)
        self.clear_global_button.setEnabled(self.global_list.count() > 0 and not self._working)
        # Only the last request that changed something has its steps to keep: its line offers the recipe.
        ranks = [self.history_list.item(row).data(_RANK_ROLE) for row in range(self.history_list.count())
                 if self.history_list.item(row).data(_STEP_ROLE) is None]
        latest = max((rank for rank in ranks if rank is not None), default=None)  # the last turn applied
        kept = (tab == HISTORY_PROJECT and bool(items) and step is None and self._can_save_recipe
                and bool(self._recipe_request) and items[0].data(_RANK_ROLE) is not None
                and items[0].data(_RANK_ROLE) == latest
                and str(items[0].data(_TURN_ROLE) or "").strip()[:MAX_REQUEST_CHARS] == self._recipe_request[:MAX_REQUEST_CHARS])
        self.save_recipe_button.setEnabled(kept and not self._working)
        self._footer_wanted = {
            HISTORY_PROJECT: {self.history_undo_button, self.history_redo_button, self.resend_button,
                              self.save_recipe_button}
            | ({self.compare_button} if self._can_compare else set())
            | ({self.step_button} if step is not None else set()),
            HISTORY_ALL: {self.resend_button, self.clear_global_button},
            HISTORY_CONVERSATIONS: {self.open_conversation_button},
            HISTORY_RECIPES: {self.recipe_run_button, self.recipe_live_button, self.recipe_remove_button},
        }[tab]
        self._fit_footer()

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt name
        super().resizeEvent(event)
        self._fit_row()
        self.units_gauge.set_compact(self.width() < GAUGE_WORDS_WIDTH)
        if hasattr(self, "_footer_grid"):
            self._fit_footer()

    def _fit_row(self) -> None:
        """The words of History and New stay while the row holds them: the mode keeps its word, the menu its place.
        In a narrower dock the words go, the icons and the accessible names stay."""
        if not hasattr(self, "history_button") or self.width() <= 0:
            return
        spacing = 6
        always = [self.mode_button, self.more_button] + ([self.effort_button] if self.effort_button.isVisibleTo(self)
                                                         else [])
        words = {self.history_button: _tr("History"), self.new_button: _tr("New")}
        metrics = self.history_button.fontMetrics()
        extra = 2 * 8 + ACTION_ICON_SIZE + 6  # padding and icon of a chip with its word
        needed = sum(button.sizeHint().width() for button in always)
        needed += sum(metrics.horizontalAdvance(text) + extra for text in words.values())
        needed += spacing * (len(always) + len(words)) + 8  # the destination, if any, takes what is left
        chip = getattr(self, "area_chip", None)
        if chip is not None:  # the work area chip takes what is left too, above its few letters
            needed += chip.minimumWidth() + spacing
        full = needed <= self.width()
        self._row_labels = full
        for button, text in words.items():
            shown = text if full else ""
            if button.text() != shown:
                button.setText(shown)

    def set_can_compare(self, possible: bool) -> None:
        """Offer Compare on the turns and steps, and on the cards of the thread: only when the dock has the history of
        the project."""
        self._can_compare = bool(possible)
        self._on_turn_selected()
        self.thread.set_compare_possible(self._can_compare and not self._working)

    def _compare_selected(self) -> None:
        items = self.history_list.selectedItems()
        rank = items[0].data(_RANK_ROLE) if items else None
        step = items[0].data(_STEP_ROLE) if items else None
        if rank is not None and not self._working:
            self.compare_requested.emit(int(rank), int(step) if step is not None else -1)

    def _undo_to_selected_step(self) -> None:
        items = self.history_list.selectedItems()
        step = items[0].data(_STEP_ROLE) if items else None
        if step is not None and not self._working:
            self.step_undo_requested.emit(int(step))

    def _resend_selected(self) -> None:
        items = self._current_history_list().selectedItems()
        if items and not self._working:
            self.resend_requested.emit(str(items[0].data(_TURN_ROLE) or ""))

    # --- the recipes, third tab of the History -------------------------------------------------------------------

    def set_recipes(self, recipes, can_save: bool, last_request: str = "") -> None:
        """The recipes of the project in the tab Recipes, each with its steps in view before it runs; ``can_save``: a
        request that changed something can be kept, and ``last_request`` is its text (the line of the History that
        offers it)."""
        recipes = list(recipes)
        previous = self.selected_recipe_id()
        self._recipes, self._can_save_recipe = recipes, bool(can_save)
        self._recipe_request = str(last_request or "").strip()
        blocked = self.recipe_list.blockSignals(True)
        try:
            self.recipe_list.clear()
            palette, dark = self._tokens(), self._dark()
            for recipe in recipes:
                item = QListWidgetItem()
                item.setData(_RECIPE_ROLE, recipe["id"])
                steps = _tr("{} steps").format(len(recipe["steps"]))
                state = _tr("live") if recipe.get("live") else ""
                item.setToolTip(plain_tooltip(f"{recipe['name']}\n{steps}"))
                self._history_row(item, "", recipe["name"], steps, state, True, palette, dark, target=self.recipe_list)
                if recipe["id"] == previous:
                    item.setSelected(True)
                    self.recipe_list.setCurrentItem(item)
        finally:
            self.recipe_list.blockSignals(blocked)
        self._recipe_count_text = _tr("{} recipe(s)").format(len(recipes))
        if self.history_tabs.currentIndex() == HISTORY_RECIPES:
            self.history_count.set_full_text(self._recipe_count_text)
        self.recipe_empty.setVisible(not recipes)
        self.recipe_list.setVisible(bool(recipes))
        self._on_recipe_selected()
        self._on_turn_selected()

    def selected_recipe_id(self) -> str:
        items = self.recipe_list.selectedItems() if hasattr(self, "recipe_list") else []
        return str(items[0].data(_RECIPE_ROLE)) if items else ""

    def select_recipe(self, recipe_id: str) -> None:
        """Select the recipe ``recipe_id`` in the tab (the History then shows it)."""
        for row in range(self.recipe_list.count()):
            item = self.recipe_list.item(row)
            if item.data(_RECIPE_ROLE) == recipe_id:
                self.history_tabs.setCurrentIndex(HISTORY_RECIPES)
                self.recipe_list.setCurrentItem(item)
                item.setSelected(True)
                return

    def _on_recipe_selected(self) -> None:
        recipe = next((each for each in self._recipes if each["id"] == self.selected_recipe_id()), None)
        idle = not self._working
        self.recipe_run_button.setEnabled(recipe is not None and idle)
        self.recipe_remove_button.setEnabled(recipe is not None and idle)
        live = self.recipe_live_button
        if recipe is None:
            live.setEnabled(False)
            live.setChecked(False)
            self.recipe_steps_view.setVisible(False)
            return
        shown = recipe["steps"][:MAX_RECIPE_STEPS_SHOWN]
        lines = [f"{number}. {step['label']}" for number, step in enumerate(shown, 1)]
        if len(recipe["steps"]) > MAX_RECIPE_STEPS_SHOWN:
            lines.append(f"(+{len(recipe['steps']) - MAX_RECIPE_STEPS_SHOWN})")
        if collection := recipe.get("collection"):
            lines.extend(("", _tr("Source collection · {} · {}").format(collection["id"], collection["revision"])))
        self.recipe_steps_view.setPlainText("\n".join(lines))
        self.recipe_steps_view.setVisible(True)
        problem = recipe.get("live_problem", "")
        live.setChecked(bool(recipe.get("live")))
        live.setEnabled((not problem or bool(recipe.get("live"))) and idle)
        live.setToolTip(plain_tooltip(_tr("Not possible: {}").format(problem) if problem else _tr(
            "The targets follow the source: each time the edits of a source layer of this recipe are saved, the "
            "recipe runs again by itself, as one turn you can undo.")))

    def _run_selected_recipe(self) -> None:
        recipe_id = self.selected_recipe_id()
        if recipe_id and not self._working:
            self.recipe_run_requested.emit(recipe_id)

    def _toggle_selected_recipe_live(self) -> None:
        recipe_id = self.selected_recipe_id()
        if recipe_id and not self._working:
            self.recipe_live_toggled.emit(recipe_id, self.recipe_live_button.isChecked())

    def _remove_selected_recipe(self) -> None:
        recipe_id = self.selected_recipe_id()
        if recipe_id and not self._working:
            self.recipe_remove_requested.emit(recipe_id)

    @property
    def recipes(self):
        return list(self._recipes)

    def _build_welcome(self) -> QWidget:
        page = _WelcomePage(self)
        page.shown.connect(self._examples_on_screen)
        self.welcome_icon = QLabel(page)
        self.welcome_icon.setObjectName("label_agent_welcome_icon")
        self.welcome_icon.setFixedSize(WELCOME_ICON_SIZE, WELCOME_ICON_SIZE)
        self.welcome_title = QLabel(page)
        self.welcome_title.setObjectName("label_agent_welcome")
        self.welcome_title.setWordWrap(True)
        font = self.welcome_title.font()
        font.setBold(True)
        self.welcome_title.setFont(font)
        self.welcome_text = QLabel(page)
        self.welcome_text.setObjectName("label_agent_welcome_text")
        self.welcome_text.setWordWrap(True)
        # Without a model (mockup « Panneaux hybrides », 18/12/2026): the agent with a FilterMate Cloud account, first
        # in the keyboard order. The other ways in (a key of one's own, Ollama) and the setup stay, as links under it.
        self.try_button = QPushButton(_tr("Try it on this project"), page)
        self.try_button.setObjectName("pushButton_agent_try_cloud")
        self.try_button.setToolTip(_tr("With your FilterMate Cloud account, the agent reads this project and proposes "
                                       "dashboards for it."))
        self.try_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.try_button.clicked.connect(self.try_cloud_requested)
        self.cloud_note = QLabel(_tr("With a FilterMate Cloud account."), page)
        self.cloud_note.setObjectName("label_agent_welcome_cloud")
        self.cloud_note.setWordWrap(True)
        # Shown only when the service says it offers a trial (core/agent/cloud_session.trial_units).
        self.offer_label = QLabel(_tr("One analysis and one duo free."), page)
        self.offer_label.setObjectName("label_agent_welcome_offer")
        self.offer_label.setWordWrap(True)
        # What the account says after a click: signing in, a failure, or why it cannot be used yet. Its words come from
        # the service (an e-mail address): never read as HTML.
        self.account_words = QLabel(page)
        self.account_words.setObjectName("label_agent_welcome_account")
        self.account_words.setTextFormat(Qt.TextFormat.PlainText)
        self.account_words.setWordWrap(True)
        self.plans_button = QPushButton(page)
        self.plans_button.setObjectName("pushButton_agent_cloud_plans")
        self.plans_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.plans_button.clicked.connect(lambda: self.settings_tab_requested.emit("cloud"))
        self.configure_button = QPushButton(_tr("Other ways to connect…"), page)
        self.configure_button.setObjectName("pushButton_agent_other_providers")
        self.configure_button.setToolTip(_tr("Your own API key, or a local model with Ollama, in the agent settings"))
        self.configure_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.configure_button.clicked.connect(self.settings_requested)
        # The setup needs no model: cards of choices in the thread (ui/controllers/setup_wizard.py).
        self.setup_button = QPushButton(_tr("Set up FilterMate, no account needed"), page)
        self.setup_button.setObjectName("pushButton_agent_setup")
        self.setup_button.setToolTip(_tr("A few questions in the thread choose what FilterMate shows and does. Nothing "
                                         "is sent."))
        self.setup_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setup_button.clicked.connect(self.setup_requested)
        # Without a model the panels are still built by hand, on the page of « + » (mockup: « Sans l'agent »).
        self.hand_line = QFrame(page)
        self.hand_line.setObjectName("frame_agent_welcome_line")
        self.hand_line.setFixedHeight(1)
        self.hand_title = QLabel(_tr("Without the agent"), page)
        self.hand_title.setObjectName("label_agent_without_agent")
        self.hand_title.setWordWrap(True)
        self.hand_text = QLabel(_tr("Filter, explore, export and build your panels by hand: free, no account."), page)
        self.hand_text.setObjectName("label_agent_welcome_hand")
        self.hand_text.setWordWrap(True)
        self.hand_button = QPushButton(_tr("Build a duo by hand"), page)
        self.hand_button.setObjectName("pushButton_agent_by_hand")
        self.hand_button.clicked.connect(self.panels_requested)
        # What each section does, the panels, the buttons: told in the thread, with or without a model.
        self.tour_button = QPushButton(_tr("How FilterMate works"), page)
        self.tour_button.setObjectName("pushButton_agent_tour")
        self.tour_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.tour_button.clicked.connect(self.tour_requested)
        # AGENT is experimental: who uses it may want to try what comes next (the testers form of the site).
        # With a model the buttons above are hidden: the setup stays within reach, as a link under the requests.
        self.reconfigure_button = QPushButton(_tr("Reconfigure FilterMate…"), page)
        self.reconfigure_button.setObjectName("pushButton_agent_reconfigure")
        self.reconfigure_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.reconfigure_button.clicked.connect(self.setup_requested)
        self.testers_button = QPushButton(_tr("Become a tester of the new features"), page)
        self.testers_button.setObjectName("pushButton_agent_testers")
        self.testers_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.testers_button.clicked.connect(lambda: self.feedback_requested.emit("testers", "agent-welcome"))
        # A model that runs on this computer is a reason to choose it: the welcome says so (2026-11-24).
        self.welcome_local = QLabel(_tr("The model runs on this computer: your project and your requests are not sent "
                                        "to an AI service."), page)
        self.welcome_local.setObjectName("label_agent_welcome_local")
        self.welcome_local.setWordWrap(True)
        self.welcome_local.setVisible(False)
        self.try_label = QLabel(_tr("TRY"), page)
        self.try_label.setObjectName("label_agent_try")
        page.setObjectName("widget_agent_welcome")
        layout = QVBoxLayout(page)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(10)
        layout.addWidget(self.welcome_icon)
        layout.addWidget(self.welcome_title)
        layout.addWidget(self.welcome_text)
        layout.addWidget(self.try_button)  # the width of the welcome, as the mockup draws it
        notes = QVBoxLayout()  # the two sentences under the button read as one small note
        notes.setContentsMargins(0, 0, 0, 0)
        notes.setSpacing(0)
        notes.addWidget(self.cloud_note)
        notes.addWidget(self.offer_label)
        layout.addLayout(notes)
        layout.addWidget(self.account_words)
        links = QVBoxLayout()
        links.setContentsMargins(0, 0, 0, 0)
        links.setSpacing(0)
        links.addWidget(self.plans_button, 0, Qt.AlignmentFlag.AlignLeft)
        links.addWidget(self.configure_button, 0, Qt.AlignmentFlag.AlignLeft)
        links.addWidget(self.setup_button, 0, Qt.AlignmentFlag.AlignLeft)
        layout.addLayout(links)
        layout.addWidget(self.hand_line)
        layout.addWidget(self.hand_title)
        layout.addWidget(self.hand_text)
        layout.addWidget(self.hand_button)
        layout.addWidget(self.welcome_local)
        layout.addSpacing(4)
        layout.addWidget(self.try_label)
        self.example_buttons = []
        self.example_keys = ()
        self.example_places = {}
        self._examples_seen = False
        for _index in range(EXAMPLES_SHOWN):
            button = ExampleButton(page)
            button.setObjectName("pushButton_agent_example")
            button.clicked.connect(lambda _checked=False, shown=button: self.use_example(shown.request()))
            layout.addWidget(button)
            self.example_buttons.append(button)
        self.shuffle_examples()
        self.more_examples_button = QPushButton(_tr("Other ideas"), page)
        self.more_examples_button.setObjectName("pushButton_agent_other_ideas")
        self.more_examples_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.more_examples_button.clicked.connect(lambda: self.shuffle_examples(force=True))
        layout.addWidget(self.more_examples_button, 0, Qt.AlignmentFlag.AlignLeft)
        layout.addWidget(self.reconfigure_button, 0, Qt.AlignmentFlag.AlignLeft)  # under what the welcome offers
        layout.addWidget(self.tour_button, 0, Qt.AlignmentFlag.AlignLeft)  # under what the welcome offers, either way
        layout.addWidget(self.testers_button, 0, Qt.AlignmentFlag.AlignLeft)
        layout.addStretch(1)
        # The keyboard goes as the eye does: « Try it on this project » first, its links, then the duo by hand.
        for before, after in ((self.try_button, self.plans_button), (self.plans_button, self.configure_button),
                              (self.configure_button, self.setup_button), (self.setup_button, self.hand_button)):
            QWidget.setTabOrder(before, after)
        self.set_ready(False)
        return page

    # --- look -----------------------------------------------------------------

    def _tokens(self) -> dict:
        """The colors of the theme, with the accent color of the system when the settings ask for it
        (``ui/styles/accent_color.py``): the thread and what carries the accent of this section."""
        return accent_color.agent_tokens(self._dark())

    def refresh_accent(self) -> None:
        """The option of the accent color changed, or the system's did: read it again and draw the section again."""
        accent_color.refresh()
        self._refresh_look()

    def _dark(self) -> bool:
        # The theme of the dock (its sheet, then its icon manager) before the palette, which can be the other
        # theme: QGIS may run a dark system palette under the light FilterMate theme, and the reverse.
        return bool(plugin_is_dark(self))

    def _refresh_look(self) -> None:
        """Icons and colors of the current theme, as the mockup draws them."""
        dark = self._dark()
        palette = self._tokens()
        muted = palette["fm_text_muted"]
        self.units_gauge.set_colors(palette)
        self.destination.setStyleSheet(f"color: {muted};")
        self.input.hint_color = QColor(muted)  # the hint of the empty line, drawn by AgentInput
        self.input.viewport().update()
        stopping = self._working and not self.input.text().strip()
        send_color = palette["fm_danger"] if stopping else palette["fm_accent"]
        mic_color = {'recording': palette['fm_danger'], 'transcribing': palette['fm_accent']}.get(
            self._speech_state, palette['fm_text'])
        sheet = (
            # The dock pads every frame by 6 px: the panel and its pages sit on the edges of the section headers.
            f"QFrame#{PANEL_NAME}, QStackedWidget#stackedWidget_agent {{ padding: 0px; margin: 0px; border: none;"
            " background: transparent; }"
            # Its own sheet wins over the rules of the accordion, which size every tool button as a section tab.
            f"QToolButton {{ min-width: {BUTTON_SIZE}px; max-width: {BUTTON_SIZE}px; min-height: {BUTTON_SIZE}px; "
            f"max-height: {BUTTON_SIZE}px; padding: 0; margin: 0; }}"
            "QToolButton::menu-indicator { image: none; }"
            f"QListWidget {{ font-family: '{FONT_FAMILY}', sans-serif; }}"
            # Several lines since 2026-11-24 (AgentInput sets its height): the object name of the line it was is kept.
            f"QPlainTextEdit#lineEdit_agent_input {{ border: 1px solid {palette['fm_field_border']}; border-radius: 6px;"
            f" padding: 2px 6px; background: {palette['fm_field']}; color: {palette['fm_text']}; }}"
            f"QPlainTextEdit#lineEdit_agent_input:focus {{ border-color: {palette['fm_accent']}; }}"
            # Without an account the line takes nothing: it looks so, and its hint says what to do.
            f"QPlainTextEdit#lineEdit_agent_input:disabled {{ background: {palette['fm_header']};"
            f" border-color: {palette['fm_group_border']}; color: {palette['fm_text_disabled']}; }}"
            f"QFrame#frame_agent_queued {{ background: {palette['fm_group']}; border: 1px dashed"
            f" {palette['fm_group_border']}; border-radius: 6px; }}"
            f"QLabel#label_agent_queued {{ font-size: 12px; color: {muted}; background: transparent; border: none; }}"
            f"QPushButton#pushButton_agent_queued_cancel {{ border: none; background: transparent; color: {muted};"
            " padding: 0 4px; min-height: 0; min-width: 0; }"
            f"QPushButton#pushButton_agent_queued_push {{ border: none; background: transparent;"
            f" color: {palette['fm_accent']}; padding: 0 4px; min-height: 0; min-width: 0; }}"
            f"QToolButton#toolButton_agent_send {{ min-width: {INPUT_HEIGHT}px; max-width: {INPUT_HEIGHT}px;"
            f" min-height: {INPUT_HEIGHT}px; max-height: {INPUT_HEIGHT}px; border: none; border-radius: 6px; }}"
            "QToolButton#widget_agent_activity { min-width: 32px; max-width: 32px; min-height: 32px;"
            " max-height: 32px; border: none; background: transparent; }"
            f"QToolButton#toolButton_agent_microphone {{ min-width: {INPUT_HEIGHT - 2}px; max-width: {INPUT_HEIGHT - 2}px;"
            f" min-height: {INPUT_HEIGHT - 2}px; max-height: {INPUT_HEIGHT - 2}px;"
            f" border-radius: 6px; background: {palette['fm_field']}; }}"
            f"QFrame#frame_agent_speech {{ background: {palette['fm_group']}; border: 1px solid"
            f" {palette['fm_group_border']}; border-radius: 6px; padding: 0; }}"
            "QLabel#label_agent_speech { border: none; background: transparent; }"
            f"QPushButton#pushButton_agent_speech_finish {{ background: {palette['fm_accent']};"
            f" color: {palette['fm_accent_text']}; border: 1px solid transparent; border-radius: 4px; padding: 6px; min-height: 20px; }}"
            f"QPushButton#pushButton_agent_speech_finish:disabled {{ background: {palette['fm_field']}; color: {muted}; }}"
            f"QPushButton#pushButton_agent_speech_finish:focus {{ border-color: {palette['fm_accent_text']}; }}"
            f"QPushButton#pushButton_agent_speech_cancel {{ color: {muted}; background: transparent; border: none;"
            " padding: 2px 0; min-width: 0; min-height: 0; }"
            "QToolButton#toolButton_agent_effort {"
            f" min-width: {ACTION_BUTTON_SIZE}px; max-width: {ACTION_BUTTON_SIZE}px;"
            f" min-height: {ACTION_BUTTON_SIZE}px; max-height: {ACTION_BUTTON_SIZE}px; border: 1px solid transparent;"
            " border-radius: 6px; background: transparent; }"
            f"QToolButton#toolButton_agent_effort:hover {{ background: {palette['fm_hover']}; }}"
            f"QToolButton#toolButton_agent_effort:focus {{ border-color: {palette['fm_accent']}; }}"
            # The mode is a chip with its word: it takes the width of the word, never the square of the other buttons.
            f"QToolButton#toolButton_agent_mode {{ min-width: 0; max-width: 4000px; min-height: {ACTION_BUTTON_SIZE}px;"
            f" max-height: {ACTION_BUTTON_SIZE}px; padding: 0 8px 0 6px; font-size: 12px; font-weight: 600;"
            f" color: {palette['fm_text']}; border: 1px solid {palette['fm_group_border']}; border-radius: 6px;"
            f" background: {palette['fm_group']}; }}"
            f"QToolButton#toolButton_agent_mode:hover {{ background: {palette['fm_hover']}; }}"
            f"QToolButton#toolButton_agent_mode:focus {{ border-color: {palette['fm_accent']}; }}"
            # The button of the menu: three drawn dots in a framed square, as the mode chip next to it, so it is seen.
            f"QToolButton#toolButton_agent_more {{ min-width: {ACTION_BUTTON_SIZE}px; max-width: {ACTION_BUTTON_SIZE}px;"
            f" min-height: {ACTION_BUTTON_SIZE}px; max-height: {ACTION_BUTTON_SIZE}px; font-size: 16px;"
            f" font-weight: 700; color: {palette['fm_text']}; border: 1px solid {palette['fm_group_border_on']};"
            f" border-radius: 6px; background: {palette['fm_group']}; padding: 0; }}"
            f"QToolButton#toolButton_agent_more:hover {{ background: {palette['fm_hover']};"
            f" border-color: {palette['fm_field_hover']}; }}"
            f"QToolButton#toolButton_agent_more:pressed"
            f" {{ background: {palette['fm_active']}; border-color: {palette['fm_active_border']}; }}"
            f"QToolButton#toolButton_agent_more:focus {{ border-color: {palette['fm_accent']}; }}"
            # The frame alone paints the background: a viewport or a page with one of its own squares the corners.
            "QScrollArea#scrollArea_agent_welcome > QWidget#qt_scrollarea_viewport, QWidget#widget_agent_welcome"
            " { background: transparent; }"
            f"QScrollArea#scrollArea_agent_welcome {{ background: {palette['fm_list']}; border: 1px solid"
            f" {palette['fm_group_border']}; border-radius: 6px; }}"
            f"QLabel#label_agent_welcome {{ font-size: 14px; font-weight: 600; color: {palette['fm_text']}; }}"
            f"QLabel#label_agent_welcome_text, QLabel#label_agent_welcome_hand, QLabel#label_agent_welcome_cloud,"
            f" QLabel#label_agent_welcome_offer {{ font-size: 12px; color: {muted}; }}"
            f"QLabel#label_agent_without_agent {{ font-size: 12px; font-weight: 600; color: {palette['fm_text']}; }}"
            f"QFrame#frame_agent_welcome_line {{ background: {palette['fm_group_border']}; border: none; }}"
            f"QLabel#label_agent_try {{ font-size: 11px; font-weight: 600; color: {muted}; letter-spacing: 1px; }}"
            f"QPushButton#pushButton_agent_example {{ text-align: left; padding: 8px 10px; font-size: 13px;"
            f" border: 1px solid {palette['fm_group_border']}; border-radius: 6px; background: {palette['fm_group']};"
            f" color: {palette['fm_text']}; }}"
            f"QPushButton#pushButton_agent_example:hover {{ border-color: {palette['fm_active_border']}; }}"
            # The one button of the welcome without a model: the primary button of the dock, in its accent colour.
            f"QPushButton#pushButton_agent_try_cloud {{ padding: 8px 16px; font-weight: 600;"
            f" border: 1px solid transparent; border-radius: 6px; background: {palette['fm_accent']};"
            f" color: {palette['fm_accent_text']}; }}"
            f"QPushButton#pushButton_agent_try_cloud:focus {{ border-color: {palette['fm_accent_text']}; }}"
            f"QPushButton#pushButton_agent_by_hand {{ padding: 8px 16px;"
            f" border: 1px solid {palette['fm_group_border']}; border-radius: 6px; background: {palette['fm_group']};"
            f" color: {palette['fm_text']}; }}"
            f"QPushButton#pushButton_agent_by_hand:hover, QPushButton#pushButton_agent_by_hand:focus"
            f" {{ border-color: {palette['fm_active_border']}; }}"
            f"QFrame#{PANEL_NAME} QPushButton[fm_agent_action=\"true\"] {{ padding: 0; margin: 0; border: 1px solid transparent;"
            f" border-radius: 6px; background: transparent; min-width: {ACTION_BUTTON_SIZE}px;"
            f" max-width: {ACTION_BUTTON_SIZE}px; min-height: {ACTION_BUTTON_SIZE}px;"
            f" max-height: {ACTION_BUTTON_SIZE}px; }}"
            f"QFrame#{PANEL_NAME} QPushButton[fm_agent_action=\"true\"]:hover {{ background: {palette['fm_hover']};"
            f" border-color: {palette['fm_field_border']}; }}"
            f"QFrame#{PANEL_NAME} QPushButton[fm_agent_action=\"true\"]:checked {{ background: {palette['fm_active']};"
            f" border-color: {palette['fm_active_border']}; }}"
            f"QFrame#{PANEL_NAME} QPushButton[fm_agent_action=\"true\"]:focus {{ border-color: {palette['fm_accent']}; }}"
            f"QFrame#{PANEL_NAME} QPushButton[fm_agent_action=\"true\"]:disabled {{ background: transparent; border-color: transparent; }}"
            # History and New: icon and word, as wide as the word needs (the icon alone when the row is narrow).
            f"QFrame#{PANEL_NAME} QPushButton[fm_agent_chip=\"true\"] {{ padding: 0 8px; margin: 0; font-size: 12px;"
            f" color: {palette['fm_text']}; border: 1px solid transparent; border-radius: 6px; background: transparent;"
            f" min-width: 0; min-height: {ACTION_BUTTON_SIZE}px; max-height: {ACTION_BUTTON_SIZE}px; }}"
            f"QFrame#{PANEL_NAME} QPushButton[fm_agent_chip=\"true\"]:hover {{ background: {palette['fm_hover']};"
            f" border-color: {palette['fm_field_border']}; }}"
            f"QFrame#{PANEL_NAME} QPushButton[fm_agent_chip=\"true\"]:checked {{ background: {palette['fm_active']};"
            f" border-color: {palette['fm_active_border']}; }}"
            f"QFrame#{PANEL_NAME} QPushButton[fm_agent_chip=\"true\"]:focus {{ border-color: {palette['fm_accent']}; }}"
            f"QFrame#{PANEL_NAME} QPushButton[fm_agent_chip=\"true\"]:disabled {{ color: {muted}; background: transparent;"
            " border-color: transparent; }"
            f"QPushButton#pushButton_agent_tour, QPushButton#pushButton_agent_testers,"
            f" QPushButton#pushButton_agent_reconfigure, QPushButton#pushButton_agent_other_ideas,"
            f" QPushButton#pushButton_agent_other_providers, QPushButton#pushButton_agent_setup,"
            f" QPushButton#pushButton_agent_cloud_plans {{ padding: 4px 0; font-size: 12px;"
            f" font-weight: 500; border: none; background: transparent; color: {palette['fm_accent']}; text-align: left; }}"
            f"QPushButton#pushButton_agent_tour:hover, QPushButton#pushButton_agent_testers:hover,"
            f" QPushButton#pushButton_agent_reconfigure:hover, QPushButton#pushButton_agent_other_ideas:hover,"
            f" QPushButton#pushButton_agent_other_providers:hover, QPushButton#pushButton_agent_setup:hover,"
            f" QPushButton#pushButton_agent_cloud_plans:hover {{ text-decoration: underline; }}"
            f"QPushButton#pushButton_agent_other_providers:focus, QPushButton#pushButton_agent_setup:focus,"
            f" QPushButton#pushButton_agent_cloud_plans:focus {{ text-decoration: underline; }}"
            f"QLabel#label_agent_welcome_account {{ font-size: 12px; color: {muted}; border: none; border-left: 2px solid"
            f" {palette['fm_group_border']}; padding: 0 0 0 10px; }}"
            f"QLabel#label_agent_welcome_local {{ font-size: 12px; color: {muted}; border: none; border-left: 2px solid"
            f" {palette['fm_accent']}; padding: 0 0 0 10px; }}"
            f"QFrame#frame_agent_reader {{ background: {palette['fm_list']}; border: 1px solid"
            f" {palette['fm_group_border']}; border-radius: 6px; }}"
            f"QWidget#widget_agent_reader_header {{ background: transparent; border: none; border-bottom: 1px solid"
            f" {palette['fm_group_border']}; }}"
            f"QLabel#label_agent_reader_note {{ font-size: 11px; color: {muted}; padding: 6px 10px; }}"
            "QPlainTextEdit#plainTextEdit_agent_reader, QPlainTextEdit#plainTextEdit_agent_recipe_steps"
            " { background: transparent; border: none; }"
            f"QFrame#frame_agent_history {{ background: {palette['fm_list']}; border: 1px solid"
            f" {palette['fm_group_border']}; border-radius: 6px; }}"
            f"QWidget#widget_agent_history_header {{ background: transparent; border: none; border-bottom: 1px solid"
            f" {palette['fm_group_border']}; }}"
            f"QWidget#widget_agent_history_footer {{ background: {palette['fm_group']}; border: none; border-top: 1px solid"
            f" {palette['fm_group_border']}; border-bottom-left-radius: 6px; border-bottom-right-radius: 6px; }}"
            "QListWidget#listWidget_agent_history, QListWidget#listWidget_agent_history_all,"
            " QListWidget#listWidget_agent_conversations, QListWidget#listWidget_agent_recipes { background: transparent;"
            " border: none; outline: 0; }"
            f"QListWidget#listWidget_agent_history::item, QListWidget#listWidget_agent_history_all::item,"
            f" QListWidget#listWidget_agent_conversations::item, QListWidget#listWidget_agent_recipes::item {{"
            f" border-bottom: 1px solid {palette['fm_group']}; }}"
            f"QListWidget#listWidget_agent_history::item:selected, QListWidget#listWidget_agent_history_all::item:selected"
            f", QListWidget#listWidget_agent_conversations::item:selected, QListWidget#listWidget_agent_recipes::item:selected"
            f" {{ background: {palette['fm_active']}; }}"
            f"QTabBar#tabBar_agent_history {{ background: transparent; }}"
            f"QTabBar#tabBar_agent_history::tab {{ font-size: 12px; padding: 5px 12px; margin: 0; border: none;"
            f" border-bottom: 2px solid transparent; background: transparent; color: {muted}; }}"
            f"QTabBar#tabBar_agent_history::tab:selected {{ color: {palette['fm_text']}; border-bottom-color:"
            f" {palette['fm_accent']}; font-weight: 600; }}"
            f"QTabBar#tabBar_agent_history::tab:hover {{ color: {palette['fm_text']}; }}"
            f"QFrame#frame_agent_history QPushButton {{ font-size: 12px; min-height: 0; padding: 4px 10px; }}"
            f"QPushButton#toolButton_agent_back, QPushButton#pushButton_agent_reader_back {{ color: {palette['fm_text']};"
            " background: transparent; border: none; text-align: left; padding: 4px 6px; }"
            f"QPushButton#toolButton_agent_back:hover, QPushButton#pushButton_agent_reader_back:hover {{"
            f" color: {palette['fm_accent']}; }}"
            f"QPlainTextEdit#plainTextEdit_agent_recipe_steps, QPlainTextEdit#plainTextEdit_agent_reader {{"
            f" font-family: '{FONT_FAMILY}', sans-serif; font-size: 12px; color: {palette['fm_text']}; }}")
        if sheet != self.styleSheet() and not getattr(self, "_styling", False):
            self._styling = True  # a new sheet is itself a style change: it must not come back here
            try:
                self.setStyleSheet(sheet)
            finally:
                self._styling = False
        # What changes with the state (Send or Stop, the microphone at rest, recording, transcribing) is in the sheet
        # of its own widget: in the sheet of the panel, a first letter typed while the agent works, each start and end
        # of a request or of a dictation polished every answer of the thread again (5 s with 20 answers, 2026-11-30).
        # A widget's own sheet wins over the panel's whatever the state: the focus ring of the microphone is here too.
        for widget, own in (
                (self.send_button, f"QToolButton#toolButton_agent_send {{ background: {send_color}; }}"),
                (self.microphone_button,
                 f"QToolButton#toolButton_agent_microphone {{ border: 1px solid {mic_color}; }}"
                 f"QToolButton#toolButton_agent_microphone:focus {{ border-color: {palette['fm_accent']}; }}"),
                (self.speech_label, f"QLabel#label_agent_speech {{ color: {mic_color}; }}")):
            if widget.styleSheet() != own:
                widget.setStyleSheet(own)
        self.thread.refresh_look()
        send = render_icon("agent_stop" if stopping else "agent_send", dark, palette["fm_accent_text"])
        if send is not None:
            self.send_button.setIcon(send)
        microphone = render_icon('agent_microphone' if self._speech_state == 'idle' else 'agent_stop', dark, mic_color)
        if microphone is not None:
            self.microphone_button.setIcon(microphone)
        self._refresh_action_icons(dark)
        back = render_icon("undo", dark)
        if back is not None:
            self.back_button.setIcon(back)
            self.reader_back_button.setIcon(back)
        welcome = render_icon("agent_network", dark, palette["fm_accent"])
        if welcome is not None:
            self.welcome_icon.setPixmap(welcome.pixmap(WELCOME_ICON_SIZE, WELCOME_ICON_SIZE))
        self.activity_icon.refresh_look(dark)
        self.activity_menu.set_look(palette)
        for name in ("more_button", "mode_button", "effort_button"):  # the look is refreshed while they are made
            button = getattr(self, name, None)
            if button is not None and button.menu() is not None:  # the bubbles of the row take the colors of the theme, their submenus too
                bubble(button.menu(), button, palette)
        more = render_icon("agent_more", dark, palette["fm_text"])
        if more is not None:  # the text "\u22ef" stays its name, and its look without QtSvg
            self.more_button.setIcon(more)
            self.more_button.setIconSize(QSize(MORE_ICON_SIZE, MORE_ICON_SIZE))

    def _refresh_action_icons(self, dark: bool) -> None:
        """One icon language for the toolbar, menus and recipe actions, in either theme."""
        if hasattr(self, "effort_button"):
            self._refresh_effort_button()
        # Keep the posture distinct from Push and Recipes, in the toolbar and its menu.
        if hasattr(self, "_mode_actions"):
            for each, key, fallback in (
                    (RESPOND, "agent", QStyle.StandardPixmap.SP_MessageBoxInformation),
                    (PROPOSE, "agent_propose", QStyle.StandardPixmap.SP_FileDialogDetailedView),
                    (POSTURE_ACT, "play", QStyle.StandardPixmap.SP_MediaPlay),
                    (AUTO, "agent_auto", QStyle.StandardPixmap.SP_MediaSeekForward)):
                icon = render_icon(key, dark)
                self._mode_actions[each][0].setIcon(
                    icon if icon is not None else self.style().standardIcon(fallback))
            self.mode_button.setIcon(self._mode_actions[self._posture][0].icon())
        for name, key, fallback in (
                ("history_button", "history", QStyle.StandardPixmap.SP_FileDialogDetailedView),
                ("new_button", "new_conversation", QStyle.StandardPixmap.SP_FileDialogNewFolder),
                ("undo_button", "undo", QStyle.StandardPixmap.SP_ArrowBack),
                ("redo_button", "redo", QStyle.StandardPixmap.SP_ArrowForward)):
            button = getattr(self, name, None)
            if button is not None:
                icon = render_icon(key, dark)
                button.setIcon(icon if icon is not None else self.style().standardIcon(fallback))
        for name, key in (("sources_menu", "projection"), ("models_menu", "agent"), ("area_menu", "layers"),
                          ("settings_action", "settings"),
                          ("setup_action", "settings"), ("tour_action", "help"), ("help_menu", "help"),
                          ("feedback_action", "agent"), ("save_project_action", "save"),
                          ("history_undo_button", "undo"), ("history_redo_button", "redo"),
                          ("resend_button", "refresh"), ("step_button", "undo"), ("compare_button", "compare"),
                          ("clear_global_button", "trash"), ("save_recipe_button", "save"),
                          ("recipe_run_button", "play"), ("recipe_live_button", "refresh"),
                          ("recipe_remove_button", "trash"), ("open_conversation_button", "history")):
            target = getattr(self, name, None)
            icon = render_icon(key, dark)
            if target is not None and icon is not None:
                target.setIcon(icon)

    def changeEvent(self, event) -> None:  # noqa: N802 - Qt name
        super().changeEvent(event)
        changes = [getattr(QEvent.Type, name) for name in ("PaletteChange", "StyleChange", "ApplicationPaletteChange",
                                                            "ThemeChange") if hasattr(QEvent.Type, name)]
        if event.type() in changes and hasattr(self, "speech_finish") and not getattr(self, "_styling", False):
            if event.type() != QEvent.Type.StyleChange:  # the system's accent may have changed with its palette
                accent_color.refresh()
            self._refresh_look()

    def showEvent(self, event) -> None:  # noqa: N802 - Qt name
        super().showEvent(event)
        accent_color.refresh()  # the user may have changed the color of the system while the panel was away
        self._refresh_look()
        self.input.setFocus()
        self.shown.emit()

    # --- state ----------------------------------------------------------------

    @staticmethod
    def _effort_label(value: str) -> str:
        return {"": _tr("Automatic"), "none": _tr("Minimal"), "low": _tr("Low"),
                "medium": _tr("Medium"), "high": _tr("High"), "xhigh": _tr("Very high"),
                "max": _tr("Maximum")}.get(value, _tr("Automatic"))

    def set_effort_options(self, levels, current: str = "") -> None:
        """Show only this model's supported controls; opening the menu never changes its default."""
        known = {"none", "low", "medium", "high", "xhigh", "max"}
        self._effort_levels = tuple(dict.fromkeys(level for level in levels if level in known))
        self._effort = current if current in self._effort_levels else ""
        menu = QMenu(self.effort_button)
        menu.setObjectName("menu_agent_effort")
        self._effort_action_group = QActionGroup(menu)
        self._effort_action_group.setExclusive(True)
        self._effort_actions = {}
        for level in ("",) + self._effort_levels:
            action = menu.addAction(self._effort_label(level))
            action.setCheckable(True)
            self._effort_action_group.addAction(action)
            action.triggered.connect(lambda _checked=False, chosen=level: self._pick_effort(chosen))
            self._effort_actions[level] = action
        previous = self.effort_button.menu()
        self.effort_button.setMenu(menu)
        bubble(menu, self.effort_button, self._tokens())
        if previous is not None:
            previous.deleteLater()
        self.effort_button.setVisible(bool(self._effort_levels))
        self.effort_button.setEnabled(bool(self._effort_levels) and not self._working)
        self._refresh_effort_button()
        self._fit_row()

    def effort_speed(self) -> float:
        """The pace of the activity mark for the effort chosen: the lowest level of the model slowest, the highest
        fastest, the default of the model (and a model without an effort) as it always was."""
        return effort_speed(self._effort_levels, self._effort)

    def _refresh_effort_button(self) -> None:
        for level, action in self._effort_actions.items():
            action.setChecked(level == self._effort)
        tooltip = _tr("Reasoning effort: {}").format(self._effort_label(self._effort))
        tooltip += "\n" + _tr("More effort can take longer and use more tokens.")
        self.effort_button.setToolTip(tooltip)
        self.effort_button.setAccessibleName(_tr("Reasoning effort: {}").format(self._effort_label(self._effort)))
        self.effort_button.setAccessibleDescription(tooltip)
        dark = self._dark()
        # The gauge shows the level: filled up to it, its needle there; dashed for the default of the model.
        color = self._tokens()["fm_accent" if self._effort else "fm_icon"]  # the accent of the section, as Send
        icon = render_icon(effort_icon_key(self._effort), dark, color)
        self.effort_button.setIcon(icon if icon is not None else self.style().standardIcon(
            QStyle.StandardPixmap.SP_ComputerIcon))
        if not self._working:  # a request under way keeps the pace it began with (the button is off then anyway)
            self.activity_icon.set_speed(self.effort_speed())
        for level, action in self._effort_actions.items():  # the same drawings in the menu of the button
            level_icon = render_icon(effort_icon_key(level), dark)
            if level_icon is not None:
                action.setIcon(level_icon)

    def _pick_effort(self, value: str) -> None:
        if self._working or (value and value not in self._effort_levels):
            self._refresh_effort_button()
            return
        before, self._effort = self._effort, value
        self._refresh_effort_button()
        if before != value:
            self.effort_changed.emit(value)

    def fill_options(self, sources, providers) -> None:
        """The menu of the button "\u22ef" opens: ``sources`` ``[(source id, name)]``, the ones ticked (the whole catalog
        is in the settings), ``providers`` ``[(label, current, ident)]``."""
        for submenu in self._option_menus:  # clear() leaves the submenus alive: they would pile up
            submenu.deleteLater()
        self._option_menus = []
        self.sources_menu.clear()
        for source_id, name in sources:
            action = self.sources_menu.addAction(name.replace("&", "&&"))  # user/QGIS names
            action.setCheckable(True)
            action.setChecked(True)
            action.triggered.connect(lambda checked, source_id=source_id: self.source_toggled.emit(source_id, checked))
        if not sources:
            self.sources_menu.addAction(_tr("No source enabled")).setEnabled(False)
        self.sources_menu.addSeparator()
        self.sources_menu.addAction(_tr("Choose sources\u2026")).triggered.connect(
            lambda: self.settings_tab_requested.emit("sources"))
        self.models_menu.clear()
        others = []
        for label, current, ident in providers:
            action = self.models_menu.addAction(label.replace("&", "&&"))
            action.setCheckable(True)
            action.setChecked(bool(current))
            if current:  # chosen again: it stays the one in use
                action.triggered.connect(lambda checked, action=action: action.setChecked(True))
            else:
                action.triggered.connect(lambda checked, ident=ident: self.provider_chosen.emit(ident))
                others.append((ident, label))
        if others:
            forget = self.models_menu.addMenu(_tr("Remove from the list"))
            self._option_menus.append(forget)
            for ident, label in others:
                forget.addAction(label.replace("&", "&&")).triggered.connect(
                    lambda checked=False, ident=ident: self.provider_forgotten.emit(ident))
        if self._effort_levels:  # what the button of the row offers, where the model is chosen too
            self.models_menu.addSeparator()
            effort = self.models_menu.addMenu(_tr("Reasoning effort"))
            effort.setEnabled(not self._working)
            self._option_menus.append(effort)
            for level in ("",) + self._effort_levels:
                action = effort.addAction(self._effort_label(level))
                action.setCheckable(True)
                action.setChecked(level == self._effort)
                level_icon = render_icon(effort_icon_key(level), self._dark())
                if level_icon is not None:
                    action.setIcon(level_icon)
                action.triggered.connect(lambda _checked=False, chosen=level: self._pick_effort(chosen))
        self.models_menu.addSeparator()
        self.models_menu.addAction(_tr("Other provider or model\u2026")).triggered.connect(
            lambda: self.settings_tab_requested.emit("provider"))

    def set_ready(self, ready: bool, destination: str = "", local: bool = False) -> None:
        """Whether a provider is set up; ``destination`` says where the requests go, ``local`` whether its model runs
        on this computer (core/agent/local_model.py)."""
        self._ready = ready
        if ready:  # what the account said of « Try it on this project » is over: never back when the model goes
            self._cloud_words, self._cloud_way_out, self._cloud_offer = "", "", False
        if hasattr(self, "welcome_local"):
            self.welcome_local.setVisible(bool(ready and local))
        if ready:
            # What the agent does goes beyond filters (2026-11-24): open data, relief, styles, charts, layouts.
            self.welcome_title.setText(_tr("What should the agent do?"))
            self.welcome_text.setText(_tr("Filter, find open data, style or map: describe it in your own words. The "
                                          "agent reads the project and shows each step. Each turn can be undone."))
        else:
            # The welcome of the mockup when no model is set up (18/12/2026): the agent with a FilterMate Cloud account.
            self.welcome_title.setText(_tr("The agent reads your project and builds your dashboards"))
            self.welcome_text.setText(_tr("It finds the links between your layers, picks the right widgets and combines "
                                          "buildings, imagery and LiDAR. It also runs processing, looks for plugins "
                                          "and data, and prepares print layouts."))
        self.welcome_icon.setVisible(not ready)
        self.try_button.setVisible(not ready)
        self.cloud_note.setVisible(not ready)
        self.configure_button.setVisible(not ready and not CLOUD_ONLY)  # the Cloud copy has no other way
        self.setup_button.setVisible(not ready)
        self._say_cloud()
        self._say_by_hand()
        self.reconfigure_button.setVisible(ready)  # without a model, the button above does the same
        # Nothing can be asked before a provider is set up (mockup: Welcome board); the menu still opens the settings.
        if hasattr(self, "send_button"):
            self.input.setEnabled(ready)
            self._refresh_placeholder()
            self.send_button.setEnabled((ready or self._working) and (self._speech_state == 'idle' or self._working))
            self.microphone_button.setEnabled(ready and not self._working
                                             and (self._speech_state != 'recording' or self._speech_can_transcribe))
        if hasattr(self, "try_label"):
            self.try_label.setVisible(ready)
        if hasattr(self, "example_buttons"):
            self._show_examples()
            if ready:
                self._examples_on_screen()  # the welcome may be there: its requests come in sight
        if hasattr(self, "destination"):
            text = _tr("Sent to: {}").format(destination) if ready and destination else ""
            self.destination.set_full_text(text)
            self.destination.setAccessibleName(text)
            self.destination.setVisible(bool(ready and destination))

    def set_by_hand(self, available: bool) -> None:
        """Whether the dock builds panels without the agent (« + »): the welcome offers it while no model is set up."""
        self._by_hand = bool(available)
        self._say_by_hand()

    def _say_by_hand(self) -> None:
        shown = self._by_hand and not self._ready
        for name in ("hand_line", "hand_title", "hand_text", "hand_button"):
            widget = getattr(self, name, None)
            if widget is not None:
                widget.setVisible(shown)

    def set_cloud_offer(self, available: bool) -> None:
        """Whether FilterMate Cloud said it offers a trial (core/agent/cloud_session.trial_units): only then does the
        welcome without a model say « One analysis and one duo free. ». Never kept while a model is set up: it would
        come back when the model goes (set_ready)."""
        self._cloud_offer = bool(available) and not self._ready
        self._say_cloud()

    def set_cloud_words(self, text: str = "", way_out: str = "") -> None:
        """What the account says under « Try it on this project » (signing in, a failure, why it cannot be used yet),
        and where it leads: ``plans`` (the offers of the Cloud account page), ``account`` (that page, for its billing)
        or nothing (« Build a duo by hand » is under it, and the button can be clicked again). "" says nothing.
        Never kept while a model is set up, as ``set_cloud_offer``."""
        self._cloud_words = "" if self._ready else str(text or "").strip()
        self._cloud_way_out = way_out if way_out in ("plans", "account") and not self._ready else ""
        self._say_cloud()

    def _say_cloud(self) -> None:
        if not hasattr(self, "try_button"):
            return
        idle = not self._ready
        self.offer_label.setVisible(idle and self._cloud_offer)
        self.account_words.setText(breakable(self._cloud_words))
        self.account_words.setVisible(idle and bool(self._cloud_words))
        self.plans_button.setText(_tr("See the plans") if self._cloud_way_out == "plans" else _tr("Cloud account…"))
        self.plans_button.setToolTip(_tr("The offers and the billing of your FilterMate Cloud account, in the agent "
                                         "settings"))
        self.plans_button.setVisible(idle and bool(self._cloud_way_out))

    def _read_facts(self) -> Facts:
        """The state of QGIS and the project now; unknown when there is no reader or it fails (a layer destroyed, a
        project closing): the requests are then the neutral ones."""
        if self.facts_provider is None:
            return Facts.unknown()
        try:
            facts = self.facts_provider()
        except Exception:  # nothing may come out of a reading: the welcome must still draw
            return Facts.unknown()
        return facts if isinstance(facts, Facts) else Facts.unknown()

    def _seen_examples(self) -> List[str]:
        value = QSettings().value(_LAST_EXAMPLES, "")
        return [str(key) for key in (list(value) if isinstance(value, (list, tuple)) else str(value or "").split(","))]

    def _set_examples(self, keys: Sequence[str], facts: Facts, redraw: bool = False) -> None:
        """Put these requests on the buttons, each in its place; a set that is not the one before counts as unseen."""
        keys = tuple(keys)
        old_texts = tuple(button.request() for button in self.example_buttons)
        old_places = self.example_places
        data = [example for example in EXAMPLE_CATALOG if example.key in keys and example.group == DATA
                and example.key != 'people_selected']
        discovery = not facts.known or not (facts.vectors or facts.rasters or facts.point_clouds or facts.focus)
        if discovery:
            recent = list(QSettings().value(_RECENT_PLACES, []) or [])
            self.example_places = draw_places(data, recent + [p.id for p in old_places.values()],
                                             current={} if redraw else old_places)
        else:
            self.example_places = {example.key: facts.focus for example in data} if facts.focus else {}
        if keys != self.example_keys:
            self._examples_seen = False
        self.example_keys = keys
        self._examples_facts = facts
        self._examples_signature = facts.signature()
        for index, button in enumerate(self.example_buttons):
            if index < len(keys):
                text = example_text(keys[index], facts, self.example_places.get(keys[index]))
                place = self.example_places.get(keys[index])
                if place:
                    summary = example_text(keys[index]) + '\n' + place.label.split(';', 1)[0]
                else:
                    names, field = _example_context(keys[index], facts)
                    context = ' · '.join(names + ((field,) if field else ()))
                    summary = example_text(keys[index]) + '\n' + context if context else ''
                if text != button.request():
                    button.set_request(text, summary)
            button.setProperty("fm_example_drawn", index < len(keys))
        if tuple(button.request() for button in self.example_buttons) != old_texts:
            self._examples_seen = False
        self._show_examples()

    def shuffle_examples(self, force: bool = False) -> None:
        """Other requests on the welcome, true of the project now, none of the set seen last (kept across sessions of
        QGIS).

        A set nobody saw stays while the project stays as it was drawn for: the thread is cleared twice when QGIS
        starts or a project opens (the project closed, then the one read), and a conversation restored hides the
        welcome. Drawing then would count as seen a set that never was, and bring back the one seen before.

        While a project opens (``hold_examples``) nothing is drawn: the layer that will be active is not set yet, and
        the set would change 300 ms later. The requests that are no longer true are only hidden until then."""
        facts = self._read_facts()
        if self._hold:
            self._hide_false_examples(facts)
            return
        if not force and self.example_keys and not self._examples_seen and facts.signature() == self._examples_signature:
            return
        self._examples_seen = False
        previous = tuple(dict.fromkeys(self._seen_examples() + list(self.example_keys)))
        self._set_examples(pick_examples(qgis_locale(), previous, facts=facts), facts, redraw=True)
        if force:
            self._examples_on_screen()

    def hold_examples(self) -> None:
        """A project is opening or closing: the requests are brought up to date once it has settled (the active layer
        is set after the project is read), not drawn again for the instant in between."""
        self._hold = True
        self._facts_timer.start()

    def stop_following(self) -> None:
        """The controller is shut down: nothing is read of the project any more, a change that was about to be read
        reads nothing."""
        self._facts_timer.stop()
        self._hold = False
        self.facts_provider = None

    def _hide_false_examples(self, facts: Facts) -> None:
        tokens = facts.tokens()
        for index, key in enumerate(self.example_keys):
            if index < len(self.example_buttons) and not set(example_needs(key)) <= tokens:
                self.example_buttons[index].setProperty("fm_example_drawn", False)
        self._show_examples()

    def facts_changed(self) -> None:
        """The project changed (a layer, the selection, a filter, the active layer): the requests are read again once
        the changes stop, so a burst of them (a project loading) is one reading."""
        self._facts_timer.start()

    def refresh_examples(self) -> None:
        """Bring the requests up to date when what they depend on changed since they were drawn; not otherwise, so a
        set the user is reading stays while the project stays as it is. Only the requests that are no longer true go,
        and one the change makes possible comes (``core/agent/example_prompts.py: adjust``): the others stay."""
        if not hasattr(self, "example_buttons"):
            return
        held, self._hold = self._hold, False
        facts = self._read_facts()
        if facts.signature() == self._examples_signature and not held:
            return
        self._adjust_examples(facts)
        if self._ready and self.isVisible() and self.stack.currentIndex() == _WELCOME_PAGE:
            self._examples_on_screen()

    def _adjust_examples(self, facts: Facts) -> None:
        if not self.example_keys:
            self.shuffle_examples()
            return
        keys = adjust_examples(qgis_locale(), self.example_keys, self._seen_examples(), self._examples_facts, facts)
        self._set_examples(keys, facts)

    def _examples_on_screen(self) -> None:
        """The welcome may be on screen: its requests are brought up to date if the project changed since (a signal
        can be missed, or come while the panel was hidden), and count as seen if they are still there in a moment. A
        set shown for an instant (the thread cleared for the project closed, then for the one read) is not."""
        facts = self._read_facts()
        if facts.signature() != self._examples_signature and not self._hold:
            self._adjust_examples(facts)
        if not self._examples_seen and self.example_keys:
            keys = self.example_keys
            texts = tuple(button.request() for button in self.example_buttons)
            QTimer.singleShot(EXAMPLES_SEEN_MS, lambda: self._examples_still_there(keys, texts))

    def _examples_still_there(self, keys, texts=None) -> None:
        try:
            there = (keys == self.example_keys and (texts is None or texts == tuple(button.request() for button in self.example_buttons))
                     and self._ready and self.isVisible()
                     and self.stack.currentIndex() == _WELCOME_PAGE)
        except RuntimeError:  # the panel is gone with its dock
            return
        if there and not self._examples_seen:
            self._examples_seen = True
            QSettings().setValue(_LAST_EXAMPLES, ",".join(keys))
            recent = list(QSettings().value(_RECENT_PLACES, []) or [])
            places = [p.id for p in self.example_places.values() if not p.id.startswith('view:')]
            QSettings().setValue(_RECENT_PLACES, list(dict.fromkeys(places + recent))[:24])

    def _show_examples(self) -> None:
        for button in self.example_buttons:
            button.setVisible(bool(self._ready and button.property("fm_example_drawn")))
        if hasattr(self, 'more_examples_button'):
            self.more_examples_button.setVisible(bool(self._ready))

    def use_example(self, text: str) -> None:
        self.input.setText(text)
        self.draft_request = ""  # another text than the one dictated
        self.input.setFocus()

    def _write_proposal(self, text: str) -> None:
        """A request of the menu of the mark goes in the line; a draft already there stays, the request after it."""
        draft = self.input.text().rstrip()
        request = self.draft_request
        self.use_example(f"{draft}\n{text}" if draft else text)
        self.draft_request = request if draft else ""

    def set_mode(self, mode: str) -> None:
        """Show ``mode`` as the one picked, without telling anyone (the controller restores the saved one).

        Takes a posture (``respond``/``propose``/``act``/``auto``) or a legacy mode (``ask``/``plan``/``act``,
        core/agent/postures.py): the icon shows the posture, ``mode()`` still reads the legacy mode (Act for Auto).
        """
        posture = as_posture(mode)
        self._posture = posture
        self._mode = posture_to_mode(posture)
        for each, (action, _label) in self._mode_actions.items():
            action.setChecked(each == self._posture)
        label = self._mode_actions[self._posture][1]
        self.mode_button.setText(f"{label} \u25be")  # the word of the mode, and the arrow of a menu
        self.mode_button.setAccessibleName(labelled(_tr('What the agent may do'), label))
        self.mode_button.setToolTip(label + '\n' + _tr(
            "What the agent may do: Answer reads and changes nothing. Propose shows each change before applying it. "
            "Act changes the project and brings in the data of the sources you enabled; it asks before files written, "
            "layers removed, features deleted, any other address, code, settings and connectors. Auto asks only "
            "before code, the settings of FilterMate and connectors."))
        self._refresh_placeholder()
        if hasattr(self, "thread"):
            self._refresh_followup_hint()
            self._refresh_look()
        self._fit_row()  # the word of the mode is another width

    def _refresh_placeholder(self) -> None:
        """The line to ask says what the next request may do: the posture picked under it (2026-11-24)."""
        if not hasattr(self, "input"):
            return
        if not self._ready:
            # The welcome above says the same: the agent comes with a FilterMate Cloud account (2026-12-23: the line
            # read "Connect a provider to start"). The line is disabled; its tooltip and screen readers say why.
            hint = _tr("Connect to FilterMate Cloud to start")
            self.input.setPlaceholderText(hint)
            self.input.setToolTip(hint)
            self.input.setAccessibleDescription(hint)
            return
        # Propose asks as Act does, and says its name: nothing is planned first since the postures
        # (2026-11-29: the line still read "Describe what to plan…").
        # Auto says its name the same way: the next request asks nearly nothing.
        self.input.setPlaceholderText({RESPOND: _tr("Ask a question about the project…"),
                                       PROPOSE: "{} · {}".format(_tr("Propose"), _tr("Ask the agent…")),
                                       AUTO: "{} · {}".format(_tr("Auto"), _tr("Ask the agent…"))}.get(
                                           self._posture, _tr("Ask the agent…")))
        if hasattr(self, "send_button"):  # screen readers hear what the line now takes (S5)
            hint = _tr('Type / for skills or @ for project layers. Enter/Tab chooses a skill; Enter sends the edited request.')
            self.input.setToolTip(hint)
            self.input.setAccessibleDescription(self.input.placeholderText() + '\n' + hint)

    def mode(self) -> str:
        return self._mode

    def posture(self) -> str:
        """The posture picked under the line (``respond``/``propose``/``act``/``auto``, core/agent/postures.py)."""
        return self._posture or posture_from_mode(self._mode)

    def _confirm_auto(self) -> bool:
        """The first time Auto is chosen, the user is told what it does without asking and what it still asks: a
        refusal leaves the mode as it was. An agreement is kept (it is not asked again), and only a pick in the menu of
        the mode gets here: Auto is never set by itself, nor by the model."""
        if str(QSettings().value(_AUTO_CONFIRMED, "false")).lower() in ("true", "1"):
            return True
        if not self.ask_confirmation(_tr("Auto mode"), _tr(
                "Auto does everything without asking: it reads any address, writes exports, removes layers and "
                "deletes features. It still asks before running code, changing the settings of FilterMate and using "
                "connectors.\n\nUse Auto?")):
            return False
        QSettings().setValue(_AUTO_CONFIRMED, "true")
        return True

    def _pick_mode(self, mode: str) -> None:
        if as_posture(mode) == AUTO and self._posture != AUTO and not self._confirm_auto():
            self.set_mode(self._posture)  # the menu shows the mode in use again
            return
        before = (self._posture, self._mode)
        self.set_mode(mode)  # also checks the action again when the one already picked is clicked
        if (self._posture, self._mode) != before:
            self.posture_changed.emit(self._posture)
            self.mode_changed.emit(self._mode)

    def set_speech_state(self, state: str, text: str = '', *, can_transcribe: bool = True) -> None:
        self._speech_state = state
        self._speech_can_transcribe = state == 'recording' and can_transcribe
        self.speech_row.setVisible(state != 'idle')
        self.speech_label.set_full_text(text)
        self.speech_label.setAccessibleName(text)
        self.speech_finish.setVisible(state == 'recording')
        self.speech_finish.setEnabled(self._speech_can_transcribe)
        self.speech_progress.setVisible(state == 'transcribing')
        self.speech_progress.setAccessibleName(text)
        cancel = _tr('Cancel transcription') if state == 'transcribing' else _tr('Cancel dictation')
        self.speech_cancel.setToolTip(cancel)
        self.speech_cancel.setAccessibleName(cancel)
        self.microphone_button.setEnabled(self._ready and not self._working
                                         and (state != 'recording' or self._speech_can_transcribe))
        title = {'recording': _tr('Stop recording and transcribe'),
                 'transcribing': _tr('Cancel transcription')}.get(state, _tr('Dictate with the microphone'))
        self.microphone_button.setToolTip(title)
        self.microphone_button.setAccessibleName(title)
        self.send_button.setEnabled((self._ready or self._working) and (state == 'idle' or self._working))
        self._refresh_activity_interaction()
        self._refresh_look()

    def insert_draft_text(self, text: str) -> None:
        """Insert plain text at the caret, preserving any selection, draft edits and the input undo history."""
        cursor = self.input.textCursor()
        cursor.clearSelection()
        previous, following = QTextCursor(cursor), QTextCursor(cursor)
        previous.movePosition(QTextCursor.MoveOperation.PreviousCharacter, QTextCursor.MoveMode.KeepAnchor)
        following.movePosition(QTextCursor.MoveOperation.NextCharacter, QTextCursor.MoveMode.KeepAnchor)
        left = ' ' if previous.selectedText() and not previous.selectedText().isspace() else ''
        right = ' ' if following.selectedText() and not following.selectedText().isspace() else ''
        cursor.insertText(left + text + right)
        self.input.setTextCursor(cursor)
        self.input.setFocus()

    def set_activity_phase(self, phase: str) -> None:
        self.activity_icon.set_phase(phase)

    def activity_phase(self) -> str:
        return self.activity_icon.phase

    def set_running_posture(self, posture: str) -> None:
        self._running_posture = posture_or_default(posture)
        self._refresh_followup_hint()

    def set_working(self, working: bool) -> None:
        """While the agent works the next request can be typed, and the button stops it."""
        self._working = working
        # The pace of this request is the effort in force as it begins; after it, the effort in force then.
        self.activity_icon.set_speed(self.effort_speed(), sync=False)
        self.activity_icon.set_working(working)
        if working and self._speech_state != 'idle':
            self.microphone_cancel_requested.emit()
        self.microphone_button.setEnabled(self._ready and not working
                                         and (self._speech_state != 'recording' or self._speech_can_transcribe))
        self.progress.setVisible(working)
        self.effort_button.setEnabled(bool(self._effort_levels) and not working)
        self.history_undo_button.setEnabled(self.history_undo_button.isEnabled() and not working)
        self.history_redo_button.setEnabled(self.history_redo_button.isEnabled() and not working)
        if hasattr(self, "history_button"):
            self.redo_button.setEnabled(getattr(self, "_redo_possible", False) and not working)
            self.history_button.setEnabled(not working)
        self._on_turn_selected()
        self._on_recipe_selected()
        self.thread.set_compare_possible(self._can_compare and not working)  # the map changes under the comparison
        self._refresh_send_action()
        self.send_button.setEnabled((self._ready or working) and (self._speech_state == 'idle' or working))
        self._refresh_followup_hint()
        if not working and self._queue and not getattr(self, "_queue_paused", False):
            QTimer.singleShot(0, self._send_queued)  # once the engine let go of the request that ended
        self._refresh_new_button()
        self._refresh_look()

    @property
    def designer_mode(self):
        """The Designer workspace is on (a setting of the Provider tab; the controller keeps the choice)."""
        return self._designer_mode

    def set_designer_mode(self, enabled):
        self._designer_mode = bool(enabled)

    def _set_commands(self) -> None:
        """/ideas, /styles, /layout and /themes write an editable request in the line (/brainstorm is the skill)."""
        from ...core.agent.design_workspace import STARTERS
        self.input.commands = tuple(
            (name, _tr('Insert an editable request: {}').format(title), _tr(STARTERS[kind]))
            for name, kind, title in (("ideas", "brainstorm", _tr("Ideas")), ("styles", "styles", _tr("Styles")),
                                      ("layout", "layout", _tr("Print layout")),
                                      ("themes", "themes", _tr("Map themes"))))

    def set_can_undo(self, possible: bool) -> None:
        """Undo sits on the cards of the last step (mockup); the button below only when no card can hold it."""
        on_cards = self.thread.set_undo_possible(possible)
        self.undo_button.setEnabled(possible)
        self.undo_button.setVisible(possible and not on_cards)
        self._undo_possible = possible

    def undo_offered(self) -> bool:
        return getattr(self, "_undo_possible", False)

    def set_can_redo(self, possible: bool) -> None:
        """Redo beside Undo: no card holds it, so the button shows whenever a turn waits to be done again."""
        self.redo_button.setEnabled(bool(possible) and not self._working)
        self.redo_button.setVisible(bool(possible))
        self._redo_possible = bool(possible)

    def set_status(self, text: str, error: bool = False, offer_settings: bool = False, tooltip: str = "") -> None:
        danger = tokens(self._dark())["fm_danger"]
        self.status.setStyleSheet(f"color: {danger};" if error else "")
        self.status.setText(text)
        self.status.setToolTip(plain_tooltip(tooltip))
        self.status.setAccessibleDescription(tooltip)  # a tooltip is not read by a screen reader
        self.status.setVisible(bool(text))
        self.fix_button.setVisible(offer_settings)

    def set_units(self, left, cost=None) -> str:
        """The units left of the Cloud account (``cloud_usage.Balance``, None hides them) and what the last request cost
        (``RequestCost``). Returns the words of that cost, "" when it is not known."""
        words = cost_words(cost, qgis_locale())
        self.units_gauge.tell(left, words, cost is None or cost.confirmed)
        return words

    @property
    def followup_mode(self) -> str:
        """What Enter does while the agent works: ``push`` guides the running request, ``queue`` waits."""
        return self._followup_mode

    def set_followup_mode(self, mode: str, persist: bool = False) -> None:
        """Choose whether Enter steers the running exchange or queues the next one."""
        self._followup_mode = mode if mode in ("push", "queue") else "push"
        if persist:
            QSettings().setValue(_FOLLOWUP_MODE, self._followup_mode)
        self._refresh_followup_hint()
        self._refresh_send_action()

    def _refresh_followup_hint(self) -> None:
        running = getattr(self, '_running_posture', '')
        if self._working and running and running != self._posture:
            current = self._mode_actions[running][1]
            chosen = self._mode_actions[self._posture][1]
            self.thread.set_hint(_tr("Current request: {}. Next message: {}. It will wait for the current request.").format(current, chosen))
            return
        push = self._followup_mode == "push"
        # What the keys do, in the words of the user; the longer sentence (as it was) in the tooltip.
        text = (_tr("Enter: tell the agent now. Ctrl+Shift+Enter: send when it is done.") if push else
                _tr("Enter: send when the agent is done. Ctrl+Shift+Enter: tell it now."))
        more = (_tr("Enter guides the running request. Ctrl+Shift+Enter queues a follow-up.") if push else
                _tr("Enter queues a follow-up. Ctrl+Shift+Enter guides the running request."))
        self.thread.set_hint(text if self._working else "", more)

    def _refresh_send_action(self) -> None:
        self._refresh_activity_interaction()
        stopping = self._working and not self.input.text().strip()
        tooltip = (_tr("Stop (Esc)") if stopping else
                   _tr("Send to the running agent (Enter)") if self._working and self._followup_mode == "push" else
                   _tr("Queue the request (Enter)") if self._working else _tr("Send (Enter)"))
        self.send_button.setToolTip(tooltip)
        self.send_button.setAccessibleName(_tr("Stop the agent") if stopping else _tr("Send the request"))
        if stopping != self._send_stops:
            self._send_stops = stopping
            self._refresh_look()

    def look_possible(self) -> bool:
        """A click on the mark can make the agent look at the map: a provider is set up, no request runs, no dictation,
        and there is a layer to look at."""
        if not self._ready or self._working or self._speech_state != "idle" or self.history_shown:
            return False
        facts = self._read_facts()
        return bool(facts.known and facts.layers > 0)

    def _look_cost(self) -> str:
        """What a click on the mark does and costs, for its tooltip, when it makes the agent look."""
        if not self.look_possible():
            return ""
        return _tr("A click makes the agent look at the map and recent conversation to propose varied next steps: "
                   "a few requests go to the model, with an image of the map when it can read one. "
                   "You can choose step-by-step guidance. Right-click for the other actions.")

    @property
    def suggestion_guidance(self) -> bool:
        return str(QSettings().value(_SUGGESTION_GUIDANCE, "false")).lower() in ("true", "1")

    def set_suggestion_guidance(self, enabled: bool) -> None:
        QSettings().setValue(_SUGGESTION_GUIDANCE, bool(enabled))

    def _on_activity_clicked(self) -> None:
        try:
            if self.look_possible() and self.look_starter():
                return
        except Exception:  # a look that fails to begin leaves the menu, never an error of Python in a slot
            import logging
            logging.getLogger(__name__).debug("Agent: the look at the map could not begin", exc_info=True)
        self.open_activity_menu()

    def open_activity_menu(self) -> None:
        """The bubble of the mark, pointing at it: filled first, so it is placed by the size of what it says."""
        icon = self.activity_icon
        menu = self.activity_menu
        self._fill_activity_menu()
        self._activity_menu_filled = True
        menu.set_header(phase_label(icon.display_phase), icon.phase_color() or self._tokens()["fm_accent"])
        menu.open_from(icon)

    def _on_activity_menu_about_to_show(self) -> None:
        if self._activity_menu_filled:  # opened by ``open_activity_menu``: not asked twice for the proposals
            self._activity_menu_filled = False
            return
        self._fill_activity_menu()

    def activity_entries(self) -> List[Tuple[str, str, Callable[[], None]]]:
        """What a click on the activity mark proposes now, as ``(text, tooltip, what a click does)``; nothing is done
        before one is chosen.

        * a request is running: stop it, and what the panel already offers for a message waiting (send it now, take it
          back to the line); never a second request in parallel;
        * no provider set up: connect one, set FilterMate up (no account needed), how it works;
        * otherwise three or four requests true of the project now, the very ones of the welcome (written in the line,
          as a click on them there does), after the improvements of the map the controller proposes (sent, as the
          buttons under an answer are); in a project with no layer, the last entry chooses the sources.
        """
        if self._working:
            entries = [(_tr("Stop the agent"), _tr("Stop (Esc)"), self._stop_running)]
            if self._queue:
                entries.append((_tr("Send now"), _tr("Send the first waiting message to the running agent"),
                                self._push_queued))
                entries.append((_tr("Take the waiting requests back to the line"), "", self.cancel_queued))
            return entries
        processing = (_tr("Processing catalogue"), "", self.processing_catalogue_requested.emit)
        library = (_tr("Agent library"), "", self.library_requested.emit)
        if not self._ready:
            # The Cloud copy has no key of the user nor Ollama to offer.
            return [(_tr("Connect to FilterMate Cloud") if CLOUD_ONLY else _tr("Connect a provider"),
                     QCoreApplication.translate("AgentChat", 'Connect to FilterMate in the agent settings.') if CLOUD_ONLY
                     else _tr("It needs an AI provider: your own API key, or a local model with "
                              "Ollama. Nothing is sent before you agree."),
                     self.settings_requested.emit),
                    (_tr("Set up FilterMate, no account needed"), "", self.setup_requested.emit),
                    (_tr("How FilterMate works"), "", self.tour_requested.emit), processing, library]
        entries = []
        try:
            proposals = list(self.activity_proposals())[:MAX_ACTIVITY_PROPOSALS]
        except Exception:  # a proposal is never worth a menu that does not open
            proposals = []
        entries.extend((label, "", callback) for label, callback in proposals)
        facts = self._read_facts()
        empty_project = facts.known and not (facts.vectors or facts.rasters or facts.point_clouds)
        room = MAX_ACTIVITY_ENTRIES - len(entries) - 2 - (1 if empty_project else 0)
        for button in self.example_buttons:
            if room <= 0:
                break
            if button.property("fm_example_drawn") and button.request():
                request = button.request()
                entries.append((request, request, lambda text=request: self._write_proposal(text)))
                room -= 1
        entries.extend((processing, library))
        if empty_project:
            entries.append((_tr("Choose sources\u2026"), "", lambda: self.settings_tab_requested.emit("sources")))
        if not entries:  # never an empty popup: the tour is always there
            entries.append((_tr("How FilterMate works"), "", self.tour_requested.emit))
        return entries

    def _fill_activity_menu(self) -> None:
        menu = self.activity_menu
        menu.clear()
        metrics = menu.fontMetrics()
        for text, tooltip, callback in self.activity_entries():
            shown = metrics.elidedText(text, Qt.TextElideMode.ElideRight, ACTIVITY_MENU_TEXT_WIDTH)
            action = menu.addAction(shown.replace("&", "&&"))
            action.setToolTip(plain_tooltip(tooltip or text))
            action.triggered.connect(lambda _checked=False, run=callback: run())

    def _refresh_activity_interaction(self) -> None:
        if self._speech_state in ('recording', 'transcribing'):
            interaction = 'listening' if self._speech_state == 'recording' else 'transcribing'
        elif self.input.text().strip():
            interaction = 'drafting'
        elif self._queue:
            interaction = 'queued'
        else:
            interaction = ''
        self.activity_icon.set_interaction(interaction)

    def _on_send(self, alternate: bool = False) -> None:
        if self._speech_state != 'idle':
            return  # dictation is always reviewed in the draft before it can be sent
        text = self.input.text().strip()
        if not text:
            return
        if self._working:
            pushing = self._followup_mode == "push"
            if pushing != alternate:
                self.push_requested.emit(text)
                return
            self._queue.append((text, self._posture))
            self._keep_request(text)
            self.input.clear()
            self._refresh_queue_row()
            return
        self.send_requested.emit(text)

    def _on_push(self) -> None:
        """Ctrl+Enter sends normally when idle, and steers the active request while working."""
        if self._speech_state != 'idle':
            return
        text = self.input.text().strip()
        if not text:
            return
        if self._working:
            self.push_requested.emit(text)  # the controller clears the draft only once accepted
        else:
            self._on_send()

    @property
    def queued(self) -> str:
        return "\n".join(text for text, _posture in self._queue)

    def queue_message(self, text: str, posture: str, first: bool = False) -> None:
        entry = (text, posture_or_default(posture))
        if first:
            self._queue.insert(0, entry)
        else:
            self._queue.append(entry)
            if self.input.text().strip() == text.strip():
                self._keep_request(text)
        self._refresh_queue_row()

    def _keep_request(self, text: str) -> None:
        """The draft waits in the pile: the request its dictation opened waits with it."""
        if self.draft_request:
            self._queued_requests[text], self.draft_request = self.draft_request, ""

    def take_request(self, text: str, queued: bool = False) -> str:
        """The identifier of the request ``text`` opens, given once: the one its dictation has, "" without one."""
        if queued:
            return self._queued_requests.pop(text, "")
        request, self.draft_request = self.draft_request, ""
        return request

    def _forget_empty_draft(self) -> None:
        """What was dictated is gone from the line: what is typed next is another request."""
        if not self.input.text().strip():
            self.draft_request = ""

    def _refresh_queue_row(self) -> None:
        """The pile waiting, numbered once there are several: the first line of each, in order."""
        self._refresh_activity_interaction()
        queue = list(getattr(self, "_queue", ()))
        if not queue:
            self.queue_row.setVisible(False)
            return
        firsts = [" ".join(request.split()) for request, _posture in queue]
        if len(queue) == 1:
            self.queue_label.set_full_text(_tr("Next: {}").format(firsts[0]))
        else:
            shown = " · ".join(f"{number}. {first}" for number, first in enumerate(firsts, 1))
            self.queue_label.set_full_text(_tr("Next ({}): {}").format(len(queue), shown))
        self.queue_label.setToolTip(plain_tooltip("\n".join(f"{number}. {request}"
                                                            for number, (request, _posture) in enumerate(queue, 1))))
        self.queue_row.setVisible(True)

    def pause_queued(self) -> None:
        """Stop halts the agent: the requests waiting stay in view and do not go by themselves (the one stopped comes
        back in the line); ✕ puts them in the line."""
        if self._queue:
            self._queue_paused = True
            self.queue_cancel.setToolTip(_tr("Put them back in the line"))

    def cancel_queued(self) -> None:
        """The requests waiting go back to the line, after what is there, to be changed or sent later."""
        queue, self._queue = list(self._queue), []
        self._queue_paused = False
        self.queue_cancel.setToolTip(_tr("Do not send them"))
        self.queue_row.setVisible(False)
        if queue:
            typed = self.input.text().rstrip()
            back = "\n".join(text for text, _posture in queue)
            waiting = [self._queued_requests.pop(text, "") for text, _posture in queue]
            self.input.setText(f"{typed}\n{back}" if typed else back)
            self.draft_request = self.draft_request or next(filter(None, waiting), "")

    def _send_queued(self) -> None:
        """The request under way ended: the first one waiting goes, from the line (the controller empties it once
        sent; refused, it stays there). What was typed meanwhile waits behind the pile, not in the bin (audit of
        2026-11-24: the waiting request overwrote the draft, and after a provider error the returned request too)."""
        if getattr(self, "_queue_paused", False) or self._queue_holds:
            return  # stopped: they wait for the user
        if not self._queue or self._working:
            return
        text, posture = self._queue.pop(0)
        self._refresh_queue_row()
        self.queued_send_requested.emit(text, posture)

    @contextmanager
    def hold_queued(self):
        """Temporarily hold automatic follow-ups during a native modal interface handoff."""
        self._queue_holds += 1
        try:
            yield
        finally:
            self._queue_holds -= 1
            if not self._queue_holds:
                QTimer.singleShot(0, self._send_queued)

    def _push_queued(self) -> None:
        """Promote the first waiting message without replacing the draft typed meanwhile."""
        if not self._queue:
            return
        text, posture = self._queue.pop(0)
        self._refresh_queue_row()
        self.queued_push_requested.emit(text, posture)

    def restore_queued(self, text: str, posture: str) -> None:
        self._queue.insert(0, (text, posture))
        self.pause_queued()
        self._refresh_queue_row()

    def _on_send_or_stop(self) -> None:
        if self._working and not self.input.text().strip():
            self.pause_queued()
            self.stop_requested.emit()
        else:
            self._on_send()

    def _stop_running(self) -> None:
        """Stop, whatever the line holds (the button of the line sends instead when it holds a message)."""
        self.pause_queued()
        self.stop_requested.emit()

    def _on_escape(self) -> None:
        if self._speech_state != 'idle':
            self.microphone_cancel_requested.emit()
            return
        if self._working:
            self.pause_queued()
            self.stop_requested.emit()

    def clear_input(self) -> None:
        self.input.clear()

    def clear_thread(self) -> None:
        if self._speech_state != 'idle':
            self.microphone_cancel_requested.emit()
        self._queue = []  # a new conversation, another project: what waited for the old one does not go
        self._queued_requests = {}
        self._queue_paused = False
        self.queue_row.setVisible(False)
        self.thread.clear()
        self.set_can_undo(False)
        self.set_can_redo(False)
        self._in_answer = False
        self.set_status("")
        if hasattr(self, "example_buttons"):
            self.shuffle_examples()  # a new conversation offers other requests
        self.stack.setCurrentIndex(_WELCOME_PAGE)
        self._refresh_new_button()
        if hasattr(self, "example_buttons"):
            self._examples_on_screen()  # the welcome may have been on screen already: no show event then
        self.activity_icon.set_phase('idle')
        self._refresh_activity_interaction()

    def end_answer(self) -> None:
        """What comes next starts on its own line."""
        self._in_answer = False
        self.thread.end_answer()

    # --- the conversation -------------------------------------------------------

    def _show_conversation(self) -> None:
        if not self.history_shown:
            self.stack.setCurrentIndex(_THREAD_PAGE)
        self._refresh_new_button()

    def _refresh_new_button(self) -> None:
        """Keep navigation in place; a fresh conversation is offered once there is something to clear."""
        if hasattr(self, "new_button"):
            # The thread page is shown before its first line is added (_show_conversation).
            has_conversation = not self.thread.is_empty() or self.stack.currentIndex() == _THREAD_PAGE
            self.new_button.setEnabled(has_conversation and not self._working)
            self.history_button.setChecked(self.history_shown)

    def add_user(self, text: str) -> None:
        """A request of the user, in a tinted bubble on the right."""
        self.input.remember(text)
        self._show_conversation()
        self.thread.add_user(text)
        self._in_answer = False

    def add_action(self, text: str, succeeded: bool = True, detail: str = "", count: str = "",
                   strong: Sequence[str] = (), undone: bool = False):
        """Something the agent changed, or failed to change, in a card (returned); ``count`` is what it kept
        (``12 / 586``).

        ``strong``: the layer names of ``text``, shown in bold.
        """
        self._show_conversation()
        card = self.thread.add_card(text, succeeded, detail, count, strong, undone)
        self._in_answer = False
        return card

    def add_chart(self, title: str, svg: str, caption: str, on_save=None, on_layout=None):
        """A chart the agent drew (returned), with buttons to save it or put it in a print layout."""
        self._show_conversation()
        card = self.thread.add_chart(title, svg, caption, on_save, on_layout)
        self._in_answer = False
        return card

    def add_code(self, title: str, kind: str, summary: str, code: str, outline, on_install, on_save, on_copy):
        """A script or a Processing model the agent wrote (returned), with buttons to install it, save it or copy it."""
        self._show_conversation()
        card = self.thread.add_code(title, kind, summary, code, outline, on_install, on_save, on_copy)
        self._in_answer = False
        return card

    def add_output(self, path: str, name: str, is_dir: bool = False) -> None:
        self._show_conversation()
        self.thread.add_output(path, name, is_dir)
        self._in_answer = False

    def show_error(self, title: str, detail: str = "", offer_settings: bool = False, action: str = "",
                   on_action=None, second: str = "", on_second=None) -> None:
        """A request that failed, as a card in the thread (mockup: Error board).

        Every error carries its recourse (S5): opening the settings, or ``action`` running ``on_action``
        (sending the returned request again), never bare text. ``second``: a link in the card beside the button (the
        settings, when sending again may work too).
        """
        self._show_conversation()
        label = _tr("Open the settings") if offer_settings else action
        callback = self.settings_requested.emit if offer_settings else on_action
        self.thread.add_error(title, detail, label, callback, second, on_second)
        self._in_answer = False

    def begin_step(self) -> None:
        self.thread.begin_step()

    def add_settings_card(self, texts: dict, lines, reason: str, offer: bool = False):
        """A change of the settings of FilterMate asked in the thread, with Apply and Cancel (agent_thread)."""
        self._show_conversation()
        card = self.thread.add_settings_card(texts, lines, reason, offer)
        self._in_answer = False
        return card

    def add_panels_card(self, texts: dict, proposals):
        """Custom panels proposed for the project, with Create and Dismiss (agent_thread.PanelsCard)."""
        self._show_conversation()
        card = self.thread.add_panels_card(texts, proposals)
        self._in_answer = False
        return card

    def add_memory_card(self, texts: dict, text: str, editable: bool, buttons, notes=()):
        """A note the agent proposes to keep from one project to the next, or to forget (agent_thread.MemoryCard)."""
        self._show_conversation()
        card = self.thread.add_memory_card(texts, text, editable, buttons, notes)
        self._in_answer = False
        return card

    def add_question_card(self, texts: dict, questions, free_other: bool = True):
        """The questions of ask_user in the thread, with choices to click and a free Other (agent_thread).

        The thread is shown even from the history page: the turn waits for the answer.
        """
        self.stack.setCurrentIndex(_THREAD_PAGE)
        card = self.thread.add_question_card(texts, questions, free_other=free_other)
        self._in_answer = False
        return card

    def add_confirm_card(self, texts: dict, text: str, with_conversation: bool):
        """A question of the permissions in the thread (agent_thread.ConfirmCard), shown even from the history page:
        the turn waits for the answer."""
        self.stack.setCurrentIndex(_THREAD_PAGE)
        self._refresh_new_button()
        card = self.thread.add_confirm_card(texts, text, with_conversation)
        self._in_answer = False
        return card

    def add_link(self, label: str, on_click, tooltip: str = "") -> None:
        """A button the agent puts in the thread: the user goes to a setting when they want. ``tooltip``: what a click
        sends or does, when the label is shorter than it."""
        self._show_conversation()
        self.thread.add_link(label, on_click, tooltip)
        self._in_answer = False

    def add_proposals(self, texts: dict, items, *, guidance=None, refresh=None) -> None:
        """What the agent offers after a request: one strip under the answer, ``items`` as ``(label, on_click)`` or
        ``(label, on_click, tooltip)`` (agent_thread.ProposalStrip). Nothing is applied by showing it."""
        self._show_conversation()
        self.thread.add_proposals(texts, items, guidance=guidance, refresh=refresh)
        self._in_answer = False

    def add_note(self, text: str) -> None:
        """A remark of the panel itself, muted."""
        self._show_conversation()
        self.thread.add_note(text)
        self._in_answer = False

    def add_text(self, text: str) -> None:
        """More of the answer being written."""
        self._show_conversation()
        self.thread.add_text(text)
        self._in_answer = True

    def add_step(self, text: str) -> None:
        """What the running request is doing now."""
        self._show_conversation()
        self.thread.add_step(text)

    def finish_steps(self, succeeded: bool = True) -> None:
        self.thread.finish_steps(succeeded)

    def clear_steps(self) -> None:
        self.thread.clear_steps()


def _key_page(preset: str) -> Optional[str]:
    """Where the user makes a key for ``preset``; None for none (FilterMate Cloud, Ollama), and in the plugin of
    FilterMate Cloud, which has no other provider (model_list.py stays in the repository)."""
    try:
        from ...core.agent.providers.model_list import KEY_PAGES
    except ImportError:
        return None
    return KEY_PAGES.get(preset)


class AgentSettingsDialog(QDialog):
    """Provider, model, key and what may leave this machine."""

    def __init__(self, values, target_of, parent=None, tester=None, mcp_error="",
                 project_layers=(), tools=(), provider_tester=None, databases=(), memory=None, memory_error="",
                 memory_sources=(), memory_active="", memory_file="", designer=False, followup="push",
                 export_folder="", folder_chooser=None, microphone_setup=None, confirm=None, accent="auto",
                 auto_accent=None, custom_accent=None, color_picker=None, cloud_library=None,
                 cloud_before_change=None, cloud_changed=None) -> None:
        super().__init__(parent)
        # What the menu of the agent held before 5.1.4 and the settings hold now: the Designer workspace, what Enter
        # does while the agent works, the folder of the exports (``folder_chooser`` asks for another and returns its
        # path or None), the microphone (``microphone_setup`` opens its own dialog). ``confirm(title, text)``
        # answers the question asked before the MCP server is turned on (a check answers it without a window).
        self._designer_before = bool(designer)
        self._followup_before = followup if followup in ("push", "queue") else "push"
        # The accent color: its mode, what ``auto`` follows now as (``#rrggbb``, ``qgis`` or ``system``) or None when
        # nothing can be read, the color picked for ``custom`` (or None), and ``color_picker(current)`` which asks for a
        # color and returns ``#rrggbb`` (None when cancelled; a check answers it without a window).
        self._accent_before = accent if accent in accent_color.MODES else accent_color.AUTO
        self._auto_accent = auto_accent
        self._custom_accent = accent_color.valid(custom_accent)
        self._color_picker = color_picker or self._ask_color
        self._export_folder = str(export_folder or "")
        self._folder_chooser = folder_chooser
        self._microphone_setup = microphone_setup
        self._confirm = confirm or (lambda title, text: ask_plain(self, title, text))
        # The notes kept from one project to the next (core/agent/memory.py), for the Memory tab: None with
        # ``memory_error`` when the file cannot be read. ``memory_sources``: (signature, name) of the layers of the open
        # project; ``memory_active``: the signature of the active one; ``memory_file``: where the notes are kept.
        self._memory_before = memory
        self._memory_error = str(memory_error or "")
        self._memory_sources = [(signature, name) for signature, name in memory_sources]
        self._memory_active = memory_active
        self._memory_file = str(memory_file or "")
        # The PostgreSQL connections of QGIS, as sources: read from QGIS, never added nor removed here.
        self._databases = tuple(databases)
        # (name, title, risk class) of the tools of the chat, for the exceptions of the Tools tab.
        self._tools = list(tools)
        # (layer id, name, protected) of the open project, for the protected layers of the Permissions tab.
        self._project_layers = list(project_layers)
        self.setProperty(OWN_STYLE_PROPERTY, True)  # styled as the mockup draws it: the dock must not reset it
        self.setWindowTitle(_tr("FilterMate agent"))
        self._tester = tester
        # (preset, model, address, typed key) -> (it answers, what to say, the chat models it lists): the Test button.
        self._provider_tester = provider_tester
        self._testing = False  # a provider is being tested: the wait spins the event loop, a second click is ignored
        self._close_asked = None  # the result of a Save, a Cancel or an Esc that came during a test: done() waits for its end
        self._values = values
        self._target_of = target_of
        self.forget_key = False
        self.preset = QComboBox(self)
        for name in PRESETS:
            self.preset.addItem(preset_label(name), name)
        self.preset.setCurrentIndex(max(self.preset.findData(values.preset), 0))
        self.model_label = QLabel(_tr("Model"), self)
        self.model = QComboBox(self)
        self.model.setEditable(True)
        self.base_url = QLineEdit(values.base_url, self)
        self.address_label = QLabel(_tr("Address"), self)
        self.key_label = QLabel(_tr("API key"), self)
        self.key = QLineEdit(self)
        self.key.setEchoMode(QLineEdit.EchoMode.Password)
        self.forget_button = QPushButton(_tr("Remove"), self)
        self.forget_button.setObjectName("pushButton_agent_forget_key")
        self.forget_button.setToolTip(_tr("Remove the stored key"))
        self.forget_button.clicked.connect(self._on_forget)
        self.key_link = QLabel(self)
        self.key_link.setObjectName("label_agent_key_link")
        self.key_link.setTextFormat(Qt.TextFormat.RichText)  # the one address is ours (KEY_PAGES), the text escaped
        self.key_link.setOpenExternalLinks(True)
        self.provider_test_button = QPushButton(_tr("Test"), self)
        self.provider_test_button.setObjectName("pushButton_agent_provider_test")
        self.provider_test_button.setToolTip(_tr("Send one short request to this provider, and list its models"))
        self.provider_test_button.setEnabled(provider_tester is not None)
        self.provider_test_button.clicked.connect(self._on_test_provider)
        # Ollama: where to install it when it does not answer, and a model to download when it lacks the one wanted.
        self.ollama_install_note = QLabel(self)
        self.ollama_install_note.setObjectName("label_agent_ollama_install")
        self.ollama_install_note.setTextFormat(Qt.TextFormat.RichText)  # the page is ours, the rest escaped
        self.ollama_install_note.setOpenExternalLinks(True)
        self.ollama_install_note.setWordWrap(True)
        self.ollama_refresh_button = QPushButton(_tr("Refresh"), self)
        self.ollama_refresh_button.setObjectName("pushButton_agent_ollama_refresh")
        self.ollama_refresh_button.setToolTip(_tr("Look for Ollama and the models it has installed"))
        self.ollama_refresh_button.clicked.connect(self._fetch_ollama_models)
        self.ollama_install_row = QWidget(self)
        install_layout = QHBoxLayout(self.ollama_install_row)
        install_layout.setContentsMargins(0, 0, 0, 0)
        install_layout.setSpacing(6)
        install_layout.addWidget(self.ollama_install_note, 1)
        install_layout.addWidget(self.ollama_refresh_button)
        self.ollama_download_button = QPushButton(_tr("Download"), self)
        self.ollama_download_button.setObjectName("pushButton_agent_ollama_download")
        self.ollama_download_button.setToolTip(_tr("Download this model into Ollama"))
        self.ollama_download_button.clicked.connect(self._on_download_model)
        self.ollama_progress = QProgressBar(self)
        self.ollama_progress.setObjectName("progressBar_agent_ollama_pull")
        self.ollama_progress.setTextVisible(False)
        self.ollama_cancel_button = QPushButton(_tr("Cancel"), self)
        self.ollama_cancel_button.setObjectName("pushButton_agent_ollama_cancel")
        self.ollama_cancel_button.clicked.connect(self._on_cancel_download)
        self.ollama_download_row = QWidget(self)
        download_layout = QHBoxLayout(self.ollama_download_row)
        download_layout.setContentsMargins(0, 0, 0, 0)
        download_layout.setSpacing(6)
        download_layout.addWidget(self.ollama_download_button)
        download_layout.addWidget(self.ollama_progress, 1)
        download_layout.addWidget(self.ollama_cancel_button)
        self._ollama_up = None  # None: not asked yet; False: no answer at the address; True: it lists its models
        self._ollama_installed = ()  # the chat models it listed
        self._pull_reply = None  # the download of a model, while it runs
        self._pull_model = ""
        self._pull_address = ""
        self._pull_buffer = bytearray()
        self._pull_end = None  # why it ended: "success", "failed", "cancelled", "silent" or "closing"
        self._pull_idle = QTimer(self)
        self._pull_idle.setSingleShot(True)
        self._pull_idle.setInterval(OLLAMA_PULL_IDLE_MS)
        self._pull_idle.timeout.connect(self._on_pull_idle)
        self.provider_result = QLabel(self)
        self.provider_result.setObjectName("label_agent_settings_note")
        self.provider_result.setTextFormat(Qt.TextFormat.PlainText)  # a provider words its errors: never read as HTML
        self.provider_result.setWordWrap(True)
        self.provider_result.setVisible(False)
        self.key_note = QLabel(_tr("The key is kept in the authentication database of QGIS, never in a settings file. "
                                   "It is only sent to this address."), self)
        self.key_note.setObjectName("label_agent_settings_note")
        self.key_note.setWordWrap(True)
        self.local_filtering_only = QCheckBox(_tr("Only the tools that filter, for a slow computer"), self)
        self.local_filtering_only.setObjectName("checkBox_agent_local_filtering_only")
        self.local_filtering_only.setChecked(values.local_filtering_only)
        self.local_filtering_only.setToolTip(_tr(
            "Ticked, the local model gets only the tools that read and filter the project: about half as much to read "
            "at each request. Measured with qwen3.5:4b, every tool answered as well, or better."))
        self.haiku_optimized = QCheckBox(_tr("Haiku optimized for FilterMate"), self)
        self.haiku_optimized.setObjectName("checkBox_agent_haiku_optimized")
        self.haiku_optimized.setChecked(bool(getattr(values, 'haiku_optimized', False)))
        self.haiku_optimized.setToolTip(_tr(
            "Specialized GIS instructions, shorter history and answers, and low reasoning effort by default. "
            "Your permissions and tools stay the same. Available with Claude Haiku 5.5."))
        self.send_values = QCheckBox(_tr("Allow attribute values to be sent"), self)
        self.send_values.setChecked(values.send_values)
        values_note = QLabel(_tr("Without it, the agent does not read the values of your fields. Those already written "
                                 "in your filters and favorites are still sent."), self)
        values_note.setObjectName("label_agent_settings_sub")
        values_note.setWordWrap(True)
        self.expert_python = QCheckBox(_tr("Expert: let the agent run Python code in QGIS"), self)
        self.expert_python.setObjectName("checkBox_agent_expert_python")
        self.expert_python.setChecked(values.expert_python)
        expert_note = QLabel(_tr("Each run shows you the whole code and asks you first. The code runs with your rights: "
                                 "it can change your data and your files, and undoing the turn does not take it back. "
                                 "For those who read Python."), self)
        expert_note.setObjectName("label_agent_settings_sub")
        expert_note.setWordWrap(True)
        self._expert_note = expert_note  # shown in the Permissions tab
        leaving = QLabel(_tr("WHAT LEAVES THIS MACHINE"), self)
        leaving.setObjectName("label_agent_settings_heading")
        notice = QLabel(_tr(
            "Your request, the names of your layers and fields, your filter expressions and the results of the tools "
            "of the agent, to this provider and under its terms. The conversation is kept on this computer for each "
            "project, until you start a new one."), self)
        notice.setWordWrap(True)
        self.consent = QCheckBox(self)
        consent_note = QLabel(_tr("Choosing another provider or address asks for this agreement again."), self)
        consent_note.setObjectName("label_agent_consent_note")
        consent_note.setWordWrap(True)
        consent_box = QFrame(self)
        consent_box.setObjectName("frame_agent_consent")
        consent_layout = QVBoxLayout(consent_box)
        consent_layout.setContentsMargins(10, 8, 10, 8)
        consent_layout.setSpacing(2)
        consent_layout.addWidget(self.consent)
        consent_layout.addWidget(consent_note)
        self._models_reply = None  # the request listing the models of Ollama, while it runs
        self._closing = False  # done() has begun: no new request (the address loses the focus while it hides)
        self._key_target = None  # the server the key field is for: another one starts with an empty field
        from ...adapters.agent.cloud_account import CloudAccountWidget
        self.cloud_account = CloudAccountWidget(self._cloud_origin, self, cloud_before_change)
        if cloud_library is not None:
            self.cloud_account.enable_library(*cloud_library)
        if cloud_changed:
            self.cloud_account.account_changed.connect(cloud_changed)
        self.finished.connect(lambda _result: self.cloud_account.close_account_page())
        self.cloud_link = QPushButton(_tr('Cloud account…'), self)
        self.cloud_link.clicked.connect(lambda: self.select_tab('cloud'))
        self.preset.currentIndexChanged.connect(self._on_preset)
        self.base_url.textChanged.connect(self._on_destination)
        self.base_url.editingFinished.connect(self._fetch_ollama_models)
        self._on_preset()
        self.model.setEditText(values.model or ('claude-haiku-5-5' if values.preset == 'filtermate_cloud' else ''))
        self.model.editTextChanged.connect(self._update_ollama_widgets)
        self.model.editTextChanged.connect(self._update_haiku_optimization)
        self._update_ollama_widgets()
        self._update_haiku_optimization()

        key_row = QHBoxLayout()
        key_row.setContentsMargins(0, 0, 0, 0)
        key_row.setSpacing(6)
        key_row.addWidget(self.key, 1)
        key_row.addWidget(self.forget_button)
        key_box = QVBoxLayout()
        key_box.setContentsMargins(0, 0, 0, 0)
        key_box.setSpacing(2)
        key_box.addLayout(key_row)
        key_box.addWidget(self.key_link)
        model_row = QHBoxLayout()
        model_row.setContentsMargins(0, 0, 0, 0)
        model_row.setSpacing(6)
        model_row.addWidget(self.model, 1)
        model_row.addWidget(self.provider_test_button)
        model_box = QVBoxLayout()
        model_box.setContentsMargins(0, 0, 0, 0)
        model_box.setSpacing(2)
        model_box.addLayout(model_row)
        model_box.addWidget(self.ollama_install_row)
        model_box.addWidget(self.ollama_download_row)
        model_box.addWidget(self.provider_result)
        form = QFormLayout()
        form.addRow(_tr("Provider"), self.preset)
        form.addRow(self.model_label, model_box)
        form.addRow(self.key_label, key_box)
        form.addRow(self.address_label, self.base_url)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel, self)
        self.save_button = buttons.button(QDialogButtonBox.StandardButton.Save)
        self.save_button.setObjectName("pushButton_agent_settings_save")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        line = QFrame(self)
        line.setObjectName("frame_agent_settings_line")
        line.setFixedHeight(1)
        general = QWidget(self)
        general_layout = QVBoxLayout(general)
        general_layout.setSpacing(10)
        general_layout.addLayout(form)
        general_layout.addWidget(self.cloud_link)
        general_layout.addWidget(self.key_note)
        general_layout.addWidget(self.local_filtering_only)
        general_layout.addWidget(self.haiku_optimized)
        self.tool_families = QCheckBox(_tr("Offer only the tools a request needs (the agent adds the others)"), self)
        self.tool_families.setObjectName("checkBox_agent_tool_families")
        self.tool_families.setChecked(values.tool_families)
        self.tool_families.setToolTip(_tr(
            "Lighter requests: the tools that filter, read and show are always offered; the agent sees a one-line "
            "list of the others and adds those a request needs. Other applications always get every tool."))
        general_layout.addWidget(self.tool_families)
        self.designer_workspace = QCheckBox(_tr("Advanced Designer workspace"), self)
        self.designer_workspace.setObjectName("checkBox_agent_designer")
        self.designer_workspace.setChecked(self._designer_before)
        self.designer_workspace.setToolTip(_tr(
            "Styles, labels, QGIS map themes and print layouts, designed together. The agent starts again with other "
            "tools. Type /ideas, /styles, /layout or /themes in the line of the chat for an editable request."))
        general_layout.addWidget(self.designer_workspace)
        self.followup_choice = QComboBox(self)
        self.followup_choice.setObjectName("comboBox_agent_followup")
        self.followup_choice.addItem(_tr("Push: guide the running request"), "push")
        self.followup_choice.addItem(_tr("Queue: wait for the current request to finish"), "queue")
        self.followup_choice.setCurrentIndex(max(self.followup_choice.findData(self._followup_before), 0))
        self.followup_choice.setAccessibleName(_tr("Messages sent while the agent works"))
        followup_row = QHBoxLayout()
        followup_row.setContentsMargins(0, 0, 0, 0)
        followup_row.setSpacing(8)
        followup_label = QLabel(_tr("Messages sent while the agent works"), self)
        followup_label.setBuddy(self.followup_choice)
        followup_row.addWidget(followup_label)
        followup_row.addWidget(self.followup_choice, 1)
        general_layout.addLayout(followup_row)
        self._build_accent_choice(general_layout)
        general_layout.addWidget(line)
        general_layout.addWidget(leaving)
        general_layout.addWidget(notice)
        general_layout.addWidget(self.send_values)
        general_layout.addWidget(values_note)
        general_layout.addWidget(consent_box)
        general_layout.addStretch(1)
        self.tabs = QTabWidget(self)
        # Pages by key, for a link of the agent (show_settings_link) that opens one of them.
        self._tab_pages = {"provider": general}
        self.tabs.addTab(general, _tr("Provider"))
        self._tab_pages['cloud'] = self.cloud_account
        self.tabs.addTab(self.cloud_account, _tr('Cloud account'))
        self._tab_pages["sources"] = self._build_sources(values)
        self.tabs.addTab(self._tab_pages["sources"], _tr("Sources"))
        self._tab_pages["permissions"] = self._build_permissions(values)
        self.tabs.addTab(self._tab_pages["permissions"], _tr("Permissions"))
        self._tab_pages["memory"] = self._build_memory(values)
        self.tabs.addTab(self._tab_pages["memory"], _tr("Memory & history").replace("&", "&&"))  # no mnemonic
        self._tab_pages["integrations"] = self._build_applications(values)
        self.tabs.addTab(self._tab_pages["integrations"], _tr("Integrations"))
        self.tabs.currentChanged.connect(self._settings_tab_changed)
        if mcp_error and self.mcp_enabled is not None:
            self.mcp_result.setText(_tr("The MCP server could not start: {}").format(mcp_error))
        layout = QVBoxLayout(self)
        layout.addWidget(self.tabs)
        layout.addWidget(buttons)
        self._style_dialog()

    def showEvent(self, event) -> None:  # noqa: N802 - Qt name
        super().showEvent(event)
        # As a child of the dock, its sheet is set again once shown: polished earlier, it may not apply.
        QTimer.singleShot(0, self._style_dialog)

    def _style_dialog(self) -> None:
        """The look of the mockup (Settings and Sources boards), in the colors of the theme of QGIS."""
        dark = self.palette().window().color().lightness() < 128
        palette = tokens(dark)
        muted = palette["fm_text_muted"]
        sheet = (
            f"QLabel#label_agent_settings_note {{ font-size: 11px; color: {muted}; border: none; border-left: 2px solid"
            f" {palette['fm_group_border']}; padding: 0 0 0 10px; }}"
            f"QLabel#label_agent_settings_sub {{ font-size: 11px; color: {muted}; padding-left: 24px; }}"
            f"QLabel#label_agent_settings_heading {{ font-size: 12px; font-weight: 600; color: {muted};"
            " letter-spacing: 1px; }"
            f"QFrame#frame_agent_settings_line {{ background: {palette['fm_group_border']}; border: none; }}"
            f"QFrame#frame_agent_consent {{ border: 1px solid {palette['fm_active_border']}; border-radius: 6px;"
            f" background: {palette['fm_active']}; }}"
            "QFrame#frame_agent_consent QCheckBox { font-weight: 500; }"
            f"QLabel#label_agent_consent_note {{ font-size: 11px; color: {palette['fm_accent']}; padding-left: 24px;"
            " background: transparent; }"
            f"QPushButton#pushButton_agent_settings_save, QPushButton#pushButton_agent_add_source {{ font-weight: 500;"
            f" border: none; border-radius: 6px; padding: 5px 16px; background: {palette['fm_accent']};"
            f" color: {palette['fm_accent_text']}; }}")
        self.setStyleSheet("")  # the same text again would not polish anew
        self.setStyleSheet(sheet)

    def _build_permissions(self, values) -> QWidget:
        """What narrows the agent of the chat besides its mode (core.agent.postures), in one tab (5.1.4, the former
        Autonomy and Tools): the expert mode, the layers protected, the folder of the exports, then the exceptions by
        tool, folded and with a filter (about a hundred tools)."""
        page = QWidget(self)
        layout = QVBoxLayout(page)
        layout.setSpacing(4)
        note = QLabel(_tr('The mode picked under the line of the chat says what the agent may do: Answer, Propose, Act '
                          'or Auto. When the agent asks, "Yes for this conversation" lets that action run without '
                          "asking again, until a new conversation, another project or another mode. Python code of "
                          "the expert mode is asked at every run. Recipes and other applications (MCP) always ask "
                          "before reaching outside."), page)
        note.setObjectName("label_agent_settings_note")
        note.setWordWrap(True)
        layout.addWidget(note)
        layout.addSpacing(10)
        layout.addWidget(self.expert_python)
        layout.addWidget(self._expert_note)
        layout.addSpacing(10)
        protected_title = QLabel(_tr("LAYERS PROTECTED FROM THE AGENT (THIS PROJECT)"), page)
        protected_title.setObjectName("label_agent_settings_heading")
        self.protected_layers = QListWidget(page)
        self.protected_layers.setObjectName("listWidget_agent_protected_layers")
        self.protected_layers.setMaximumHeight(110)
        self.protected_layers.setAccessibleName(_tr("Layers protected from the agent"))
        for layer_id, name, protected in self._project_layers:
            item = QListWidgetItem(name, self.protected_layers)
            item.setData(Qt.ItemDataRole.UserRole, layer_id)
            item.setToolTip(plain_tooltip(layer_id))
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Checked if protected else Qt.CheckState.Unchecked)
        protected_note = QLabel(_tr("The agent reads them and uses them as a source, but never changes them: no "
                                    "filter, style, edit, field, join, new name or removal, whatever the mode, in a "
                                    "recipe too, and for other applications. Kept in the project."), page)
        protected_note.setObjectName("label_agent_settings_sub")
        protected_note.setWordWrap(True)
        for widget in (protected_title, self.protected_layers, protected_note):
            widget.setVisible(bool(self._project_layers))
            layout.addWidget(widget)
        layout.addSpacing(10)
        # The folder the agent exports to: it was a line of the menu, apart from every other setting. It is kept as
        # soon as it is chosen, as it was.
        folder_title = QLabel(_tr("FOLDER OF THE EXPORTS"), page)
        folder_title.setObjectName("label_agent_settings_heading")
        self.export_folder_label = ElidedLabel(self._export_folder or _tr("Not chosen yet: asked at the first export"),
                                               page)
        self.export_folder_label.setObjectName("label_agent_export_folder")
        self.export_folder_label.setAccessibleName(_tr("Default export folder"))
        self.export_folder_button = QPushButton(_tr("Choose\u2026"), page)
        self.export_folder_button.setObjectName("pushButton_agent_export_folder")
        self.export_folder_button.setEnabled(self._folder_chooser is not None)
        self.export_folder_button.clicked.connect(self._on_choose_export_folder)
        folder_row = QHBoxLayout()
        folder_row.setContentsMargins(0, 0, 0, 0)
        folder_row.setSpacing(6)
        folder_row.addWidget(self.export_folder_label, 1)
        folder_row.addWidget(self.export_folder_button)
        layout.addWidget(folder_title)
        layout.addLayout(folder_row)
        layout.addSpacing(10)
        self._build_standing(page, layout, values)
        if self._tools:
            self._build_tool_rules(page, layout, values)
        layout.addStretch(1)
        return page

    def _on_choose_export_folder(self) -> None:
        path = self._folder_chooser(self) if self._folder_chooser is not None else None
        if path is not None:
            self._export_folder = str(path)
            self.export_folder_label.set_full_text(self._export_folder)

    def _standing_title(self, key: str) -> str:
        """What an entry of "never ask again" reads as: the title of its tool, a file of this computer, an address."""
        tool, _, _target = key.partition("@")
        if tool == "add_layer":
            return _tr("Files of this computer (add a layer)")
        titles = {name: title for name, title, _risk in self._tools}
        return titles.get(tool, tool)

    def _build_standing(self, page, layout, values) -> None:
        """What the user allowed from a card with "Never ask again": listed here, each one ticked, to untick (it is
        asked again once saved). Nothing in the list: nothing shown. The chat only: recipes and the MCP server of the
        plugin never read these."""
        keys = list(getattr(values, "standing_keys", []) or [])
        self._standing_title_label = QLabel(_tr("NEVER ASK AGAIN"), page)
        self._standing_title_label.setObjectName("label_agent_settings_heading")
        self.standing_list = QListWidget(page)
        self.standing_list.setObjectName("listWidget_agent_standing")
        self.standing_list.setMaximumHeight(110)
        self.standing_list.setAccessibleName(_tr("Never ask again"))
        for key in keys:
            item = QListWidgetItem(self._standing_title(key), self.standing_list)
            item.setData(Qt.ItemDataRole.UserRole, key)
            item.setToolTip(plain_tooltip(key))
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Checked)
        self._standing_note = QLabel(_tr("What you allowed from a card with \u201cNever ask again\u201d: the agent does it "
                                         "without asking, in every conversation, in the chat only (recipes and other "
                                         "applications still ask). Untick one to be asked again."), page)
        self._standing_note.setObjectName("label_agent_settings_sub")
        self._standing_note.setWordWrap(True)
        for widget in (self._standing_title_label, self.standing_list, self._standing_note):
            widget.setVisible(bool(keys))
            layout.addWidget(widget)
        if keys:
            layout.addSpacing(10)

    def chosen_standing(self) -> list:
        """The entries of "never ask again" still ticked."""
        return [self.standing_list.item(row).data(Qt.ItemDataRole.UserRole) for row in range(self.standing_list.count())
                if self.standing_list.item(row).checkState() == Qt.CheckState.Checked]

    def _build_tool_rules(self, page, layout, values) -> None:
        """Exceptions by tool: always ask, always allow or never, instead of what the mode says. Folded until asked
        for (opened when a rule is set), with a filter on the name."""
        rules = getattr(values, "rules", {}) or {}
        self.tool_rules_toggle = QToolButton(page)
        self.tool_rules_toggle.setObjectName("toolButton_agent_tool_rules")
        self.tool_rules_toggle.setCheckable(True)
        self.tool_rules_toggle.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.tool_rules_toggle.setText(_tr("Exceptions by tool ({})").format(len(self._tools)))
        self.tool_rules_toggle.setAccessibleName(self.tool_rules_toggle.text())
        self.tool_rules_toggle.setCursor(Qt.CursorShape.PointingHandCursor)
        self.tool_rules_toggle.setStyleSheet("QToolButton { border: none; font-weight: 600; text-align: left;"
                                             " min-width: 0; max-width: 4000px; }")
        hint = QLabel(_tr("By default each tool follows the mode picked under the line of the chat. An exception holds "
                          "for that tool alone: Never also hides it from the agent and refuses it in recipes and to "
                          "other applications; Always allow does not go past the Answer mode, and Python code is "
                          "still read and confirmed at every run."), page)
        hint.setObjectName("label_agent_settings_note")
        hint.setWordWrap(True)
        self.tool_filter = QLineEdit(page)
        self.tool_filter.setObjectName("lineEdit_agent_tool_filter")
        self.tool_filter.setPlaceholderText(_tr("Filter the tools"))
        self.tool_filter.setClearButtonEnabled(True)
        self.tool_filter.setAccessibleName(_tr("Filter the tools"))
        self.tool_rules = QTreeWidget(page)
        self.tool_rules.setObjectName("treeWidget_agent_tool_rules")
        self.tool_rules.setColumnCount(3)
        self.tool_rules.setHeaderLabels([_tr("Tool"), _tr("Kind"), _tr("Rule")])
        self.tool_rules.setRootIsDecorated(True)
        self.tool_rules.setMinimumHeight(140)
        self._rule_boxes = {}
        kinds = {0: _tr("reads"), 1: _tr("view"), 2: _tr("project"), 3: _tr("edit buffer"), 4: _tr("irreversible"),
                 5: _tr("outside")}
        # change_settings: asked like an irreversible change, but undone with the turn (words of the undo, translated)
        settings_kind = QCoreApplication.translate("AgentChat", "settings of FilterMate")
        choices = [("", _tr("As the mode says")), ("ask", _tr("Always ask")), ("allow", _tr("Always allow")),
                   ("never", _tr("Never"))]
        for name, title, risk in sorted(self._tools, key=lambda row: (row[2], row[1].lower())):
            kind = settings_kind if name in ("change_settings", "apply_settings_profile") else kinds.get(risk, "")
            item = QTreeWidgetItem(self.tool_rules, [title, kind, ""])
            item.setToolTip(0, name)
            item.setData(0, _TURN_ROLE, f"{title} {name} {kind}".lower())
            box = QComboBox(self.tool_rules)
            for value, label in choices:
                if value == "allow" and name == "run_pyqgis":
                    continue  # code is confirmed at every run
                box.addItem(label, value)
            box.setCurrentIndex(max(box.findData(rules.get(name, "")), 0))
            box.setAccessibleName(labelled(title, _tr('Rule')))
            self.tool_rules.setItemWidget(item, 2, box)
            self._rule_boxes[name] = box
        self.tool_rules.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.tool_rules_body = QWidget(page)
        body = QVBoxLayout(self.tool_rules_body)
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(4)
        body.addWidget(hint)
        body.addWidget(self.tool_filter)
        body.addWidget(self.tool_rules, 1)
        self.tool_filter.textChanged.connect(self._filter_tools)
        self.tool_rules_toggle.toggled.connect(self._fold_tool_rules)
        layout.addWidget(self.tool_rules_toggle)
        layout.addWidget(self.tool_rules_body, 1)
        self.tool_rules_toggle.setChecked(any(rules.get(name) for name in self._rule_boxes))
        self._fold_tool_rules(self.tool_rules_toggle.isChecked())

    def _fold_tool_rules(self, opened: bool) -> None:
        self.tool_rules_toggle.setArrowType(Qt.ArrowType.DownArrow if opened else Qt.ArrowType.RightArrow)
        self.tool_rules_body.setVisible(bool(opened))

    def _filter_tools(self, text: str) -> None:
        """Only the tools whose title, name or kind holds what was typed."""
        needle = " ".join(str(text).lower().split())
        for row in range(self.tool_rules.topLevelItemCount()):
            item = self.tool_rules.topLevelItem(row)
            item.setHidden(bool(needle) and needle not in str(item.data(0, _TURN_ROLE)))

    def chosen_tool_rules(self) -> dict:
        """The exceptions chosen, without the tools left as the mode says."""
        return {name: box.currentData() for name, box in getattr(self, "_rule_boxes", {}).items() if box.currentData()}

    def chosen_protected(self):
        """The ids of the layers ticked as protected."""
        return [self.protected_layers.item(row).data(Qt.ItemDataRole.UserRole)
                for row in range(self.protected_layers.count())
                if self.protected_layers.item(row).checkState() == Qt.CheckState.Checked]

    # --- the Memory tab: the notes kept from one project to the next (core/agent/memory.py) ------------------------

    def _build_memory(self, values) -> QWidget:
        """The notes for every project and for each source, written, corrected and removed here; saved with Save.

        The dialog works on a copy (``_memory_rows``) and gives the changes (``memory_changes``): they are made on the
        file as it is at that time, which another QGIS may have written meanwhile."""
        page = QWidget(self)
        layout = QVBoxLayout(page)
        layout.setSpacing(6)
        self.memory_enabled = QCheckBox(_tr("Keep notes from one project to the next"), page)
        self.memory_enabled.setObjectName("checkBox_agent_memory")
        self.memory_enabled.setChecked(bool(getattr(values, "memory", True)))
        self.keep_history = QCheckBox(_tr("Keep the requests of every project"), page)
        self.keep_history.setObjectName("checkBox_agent_keep_history")
        self.keep_history.setChecked(bool(getattr(values, "keep_request_history", True)))
        self.keep_history.setToolTip(_tr("The tab All projects of the history: what was asked, where and when, "
                                         "kept on this computer"))
        note = QLabel(_tr(
            "Notes you write here stay in a file of this computer (agent_memory.json, in the FilterMate folder of the "
            "QGIS profile). They are sent to your provider with a request: those for every project always, those of a "
            "layer when a layer of the same source is in the open project. Double-click a note to correct it."), page)
        note.setObjectName("label_agent_settings_sub")
        note.setWordWrap(True)
        self.memory_notes = QTreeWidget(page)
        self.memory_notes.setObjectName("treeWidget_agent_memory")
        self.memory_notes.setHeaderHidden(True)
        self.memory_notes.setRootIsDecorated(False)
        self.memory_notes.setWordWrap(True)
        self.memory_notes.setMinimumHeight(160)
        before = self._memory_before.notes if self._memory_before is not None else ()
        self._memory_rows = [{"id": row.id, "scope": row.scope, "signature": row.signature, "label": row.label,
                              "text": row.text, "with_values": row.with_values} for row in before]
        self.memory_place = QComboBox(page)
        self.memory_place.setObjectName("comboBox_agent_memory_place")
        self.memory_place.addItem(_tr("Every project"), "")
        seen = set()
        for signature, name in self._memory_sources:
            if signature and signature not in seen:  # a layer held in memory has no source to remember
                seen.add(signature)
                self.memory_place.addItem(name, signature)
                self.memory_place.setItemData(self.memory_place.count() - 1, plain_tooltip(signature),
                                              Qt.ItemDataRole.ToolTipRole)
        self.memory_text = QLineEdit(page)
        self.memory_text.setObjectName("lineEdit_agent_memory_text")
        self.memory_text.setMaxLength(MAX_NOTE_CHARS)
        self.memory_text.setPlaceholderText(_tr("A note, in one sentence"))
        self.memory_add = QPushButton(_tr("Add"), page)
        self.memory_add.setObjectName("pushButton_agent_memory_add")
        add_row = QHBoxLayout()
        add_row.setContentsMargins(0, 0, 0, 0)
        add_row.setSpacing(6)
        add_row.addWidget(self.memory_place)
        add_row.addWidget(self.memory_text, 1)
        add_row.addWidget(self.memory_add)
        self.memory_remove = QPushButton(_tr("Remove"), page)
        self.memory_remove.setObjectName("pushButton_agent_memory_remove")
        self.memory_forget_all = QPushButton(_tr("Forget everything"), page)
        self.memory_forget_all.setObjectName("pushButton_agent_memory_forget_all")
        self.memory_open = QPushButton(_tr("Open the file"), page)
        self.memory_open.setObjectName("pushButton_agent_memory_open")
        self.memory_open.setEnabled(bool(self._memory_file))
        self.memory_open.setToolTip(plain_tooltip(self._memory_file))
        buttons = QHBoxLayout()
        buttons.setContentsMargins(0, 0, 0, 0)
        buttons.setSpacing(6)
        buttons.addWidget(self.memory_remove)
        buttons.addWidget(self.memory_forget_all)
        buttons.addStretch(1)
        buttons.addWidget(self.memory_open)
        self.memory_status = QLabel(page)
        self.memory_status.setObjectName("label_agent_settings_note")
        self.memory_status.setTextFormat(Qt.TextFormat.PlainText)  # it may quote why the file is not read
        self.memory_status.setWordWrap(True)
        layout.addWidget(self.memory_enabled)
        layout.addWidget(self.keep_history)
        layout.addWidget(note)
        layout.addWidget(self.memory_notes, 1)
        layout.addLayout(add_row)
        layout.addLayout(buttons)
        layout.addWidget(self.memory_status)
        self.memory_add.clicked.connect(self._on_memory_add)
        self.memory_text.returnPressed.connect(self._on_memory_add)
        self.memory_text.textChanged.connect(self._update_memory_buttons)
        self.memory_place.currentIndexChanged.connect(self._update_memory_buttons)
        self.memory_remove.clicked.connect(self._on_memory_remove)
        self.memory_forget_all.clicked.connect(self._on_memory_forget_all)
        self.memory_open.clicked.connect(self._on_memory_open)
        self.memory_notes.itemChanged.connect(self._on_memory_edited)
        self.memory_notes.itemSelectionChanged.connect(self._update_memory_buttons)
        self.send_values.toggled.connect(self._update_memory_status)
        self.memory_enabled.toggled.connect(self._update_memory_status)
        self._fill_memory()
        return page

    def keyPressEvent(self, event) -> None:  # noqa: N802 - Qt name
        """Enter in the line of a note adds the note (``returnPressed``): it must not also reach the dialog, which
        would press Save and close with every setting."""
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and self.memory_text.hasFocus():
            event.accept()
            return
        super().keyPressEvent(event)

    @property
    def _memory_readable(self) -> bool:
        return self._memory_before is not None

    def _memory_place_full(self, signature: str) -> bool:
        there = sum(1 for row in self._memory_rows if row["signature"] == signature
                    and row["scope"] == (SCOPE_SOURCE if signature else SCOPE_USER))
        return there >= (MAX_SOURCE_NOTES if signature else MAX_USER_NOTES) or len(self._memory_rows) >= MAX_NOTES

    def _fill_memory(self) -> None:
        """The tree from the working copy: the notes for every project, then each source under its name."""
        tree = self.memory_notes
        tree.blockSignals(True)
        tree.clear()
        groups = {}
        # Every project first, then each source in the order its first note was written; a row keeps its rank.
        for rank, row in sorted(enumerate(self._memory_rows), key=lambda item: item[1]["scope"] != SCOPE_USER):
            key = row["signature"] if row["scope"] == SCOPE_SOURCE else ""
            parent = groups.get(key)
            if parent is None:
                title = _tr("Every project") if not key else f"{row['label'] or key} ({key})"
                parent = groups[key] = QTreeWidgetItem(tree, [title])
                parent.setFlags(Qt.ItemFlag.ItemIsEnabled)
                font = parent.font(0)
                font.setBold(True)
                parent.setFont(0, font)
            item = QTreeWidgetItem(parent, [row["text"]])
            item.setData(0, Qt.ItemDataRole.UserRole, rank)
            item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsEditable)
        tree.expandAll()
        tree.blockSignals(False)
        self._update_memory_buttons()
        self._update_memory_status()

    def _update_memory_buttons(self, *_args) -> None:
        readable = self._memory_readable
        signature = self.memory_place.currentData() or ""
        full = self._memory_place_full(signature)
        for widget in (self.memory_notes, self.memory_place, self.memory_text):
            widget.setEnabled(readable)
        self.memory_add.setEnabled(readable and not full and bool(self.memory_text.text().strip()))
        self.memory_add.setToolTip(_tr("This list is full: remove a note first.") if full else "")
        chosen_item = self.memory_notes.currentItem()
        self.memory_remove.setEnabled(readable and chosen_item is not None and chosen_item.parent() is not None)
        self.memory_forget_all.setEnabled(readable and bool(self._memory_rows))

    def _update_memory_status(self, *_args) -> None:
        """How many of the notes go with a request in the open project, as the chat chooses them."""
        if not self._memory_readable:
            self.memory_status.setText(_tr("The memory file cannot be read ({}). Correct it or remove it: nothing is "
                                           "written to it meanwhile.").format(self._memory_error))
            self.memory_status.setVisible(True)
            return
        notes = tuple(Note(id=row["id"] or f"new{rank}", scope=row["scope"], text=row["text"],
                           signature=row["signature"], label=row["label"], with_values=row["with_values"])
                      for rank, row in enumerate(self._memory_rows))
        selection = memory_chosen(Memory(notes=notes), self._memory_sources, self._memory_active,
                                  share_values=self.send_values.isChecked())
        text = _tr("Sent with this project: {} of {} notes.").format(selection.sent, len(notes))
        if selection.held_back:
            text += " " + _tr("{} not sent: they hold attribute values, which you do not share.").format(
                selection.held_back)
        self.memory_status.setText(text)
        # Unticked, none is sent: the count would say otherwise.
        self.memory_status.setVisible(bool(notes) and self.memory_enabled.isChecked())

    def _on_memory_add(self) -> None:
        text = " ".join(self.memory_text.text().split())[:MAX_NOTE_CHARS]
        signature = self.memory_place.currentData() or ""
        if not text or not self._memory_readable or self._memory_place_full(signature):
            return
        scope = SCOPE_SOURCE if signature else SCOPE_USER
        same = any(row["scope"] == scope and row["signature"] == signature and row["text"].casefold() == text.casefold()
                   for row in self._memory_rows)
        if not same:  # the same note at the same place is kept once
            self._memory_rows.append({"id": "", "scope": scope, "signature": signature,
                                      "label": self.memory_place.currentText() if signature else "", "text": text,
                                      "with_values": False})
        self.memory_text.clear()
        self._fill_memory()

    def _on_memory_edited(self, item, _column=0) -> None:
        rank = item.data(0, Qt.ItemDataRole.UserRole)
        if rank is None or not 0 <= rank < len(self._memory_rows):
            return
        row = self._memory_rows[rank]
        text = " ".join(item.text(0).split())[:MAX_NOTE_CHARS]
        twin = any(other is not row and other["scope"] == row["scope"] and other["signature"] == row["signature"]
                   and other["text"].casefold() == text.casefold() for other in self._memory_rows)
        if text and not twin and text != row["text"]:
            row["text"], row["with_values"] = text, False  # the user's own words now
        if item.text(0) != row["text"]:  # emptied, or the same as another note of its place: it comes back as it was
            # The item is corrected where it stands: the tree is not filled again from the signal of its own editor.
            self.memory_notes.blockSignals(True)
            item.setText(0, row["text"])
            self.memory_notes.blockSignals(False)
        self._update_memory_status()

    def _on_memory_remove(self) -> None:
        item = self.memory_notes.currentItem()
        rank = item.data(0, Qt.ItemDataRole.UserRole) if item is not None else None
        if rank is not None and 0 <= rank < len(self._memory_rows):
            del self._memory_rows[rank]
            self._fill_memory()

    def _on_memory_forget_all(self) -> None:
        if self._memory_rows and ask_plain(self, self.windowTitle(),
                                           _tr("Forget every note kept from one project to the next?")):
            self._memory_rows = []
            self._fill_memory()

    def _on_memory_open(self) -> None:
        """The file in the application of the system for it, or its folder while no note is kept yet."""
        import os
        path = self._memory_file
        if path and not os.path.exists(path):
            path = os.path.dirname(path)
        if path and os.path.exists(path):
            QDesktopServices.openUrl(QUrl.fromLocalFile(path))

    def memory_changes(self) -> list:
        """What Save makes of the notes, as ``core.agent.memory.applied`` takes it: the notes removed, those whose text
        changed, those added. [] when the file could not be read, or nothing changed."""
        if not self._memory_readable:
            return []
        before = {note.id: note for note in self._memory_before.notes}
        kept = {row["id"] for row in self._memory_rows if row["id"]}
        changes = [(REMOVE, note_id) for note_id in before if note_id not in kept]
        changes += [(EDIT, row["id"], row["text"]) for row in self._memory_rows
                    if row["id"] in before and before[row["id"]].text != row["text"]]
        changes += [(ADD, row["scope"], row["signature"], row["label"], row["text"]) for row in self._memory_rows
                    if not row["id"]]
        return changes

    TAB_ALIASES = SETTINGS_TAB_ALIASES

    def _settings_tab_changed(self, _index: int) -> None:
        if self.tabs.currentWidget() is self.cloud_account:
            QTimer.singleShot(0, self.cloud_account.refresh_when_open)

    def select_tab(self, key: str) -> None:
        """Open the tab ``key`` (provider, sources, permissions, memory, integrations; the names of before 5.1.4,
        autonomy, tools and other_applications, still lead to their new tab); an unknown one is ignored."""
        page = self._tab_pages.get(self.TAB_ALIASES.get(key, key))
        if page is not None:
            self.tabs.setCurrentWidget(page)
            if key == "tools" and hasattr(self, "tool_rules_toggle"):
                self.tool_rules_toggle.setChecked(True)  # a link to the tools shows them

    def tab_title(self, key: str) -> str:
        page = self._tab_pages.get(self.TAB_ALIASES.get(key, key))
        return self.tabs.tabText(self.tabs.indexOf(page)) if page is not None else ""

    def _build_applications(self, values) -> QWidget:
        """The MCP server of the plugin (off by default, and only ever reachable from this computer), then the
        microphone. The plugin of FilterMate Cloud has no MCP server of its own: the microphone alone."""
        self._mcp_token = self._mcp_token_start = values.mcp_token
        page = QWidget(self)
        layout = QVBoxLayout(page)
        self.mcp_enabled = None
        if not CLOUD_ONLY:
            self._build_mcp(page, layout, values)
        mic_title = QLabel(_tr("MICROPHONE"), page)
        mic_title.setObjectName("label_agent_settings_heading")
        mic_note = QLabel(_tr("Dictate a request instead of typing it: the service that transcribes it, and its key."),
                          page)
        mic_note.setObjectName("label_agent_settings_sub")
        mic_note.setWordWrap(True)
        self.microphone_button = QPushButton(_tr("Set up the microphone\u2026"), page)
        self.microphone_button.setObjectName("pushButton_agent_microphone_setup")
        self.microphone_button.setEnabled(self._microphone_setup is not None)
        self.microphone_button.clicked.connect(lambda: self._microphone_setup() if self._microphone_setup else None)
        layout.addWidget(mic_title)
        layout.addWidget(mic_note)
        layout.addWidget(self.microphone_button, 0, Qt.AlignmentFlag.AlignLeft)
        layout.addStretch(1)
        return page

    def _build_mcp(self, page, layout, values) -> None:
        """The MCP server of the plugin, above the microphone (core/agent/mcp_server.py, in the repository only)."""
        from ...core.agent.mcp_server import claude_code_command, claude_desktop_config, client_config
        hint = QLabel(_tr("Claude Code or another MCP client on this computer can then filter your layers, once FilterMate "
                          "has been opened, under the rules of this panel: the same sources, the same confirmations, and "
                          "filters can be undone here. That application sends what it reads to its own AI provider."), page)
        hint.setWordWrap(True)
        self.mcp_enabled = QCheckBox(_tr("Let other applications on this computer drive FilterMate (MCP server)"), page)
        self.mcp_enabled.setChecked(values.mcp_enabled)
        self.mcp_enabled.toggled.connect(self._on_mcp_toggled)
        self.mcp_enabled.clicked.connect(self._confirm_mcp)  # a click of the user, not the state read from the settings
        self.mcp_port = QSpinBox(page)
        self.mcp_port.setRange(1024, 65535)
        self.mcp_port.setValue(values.mcp_port)
        self.mcp_address = QLabel(page)
        self.mcp_address.setTextFormat(Qt.TextFormat.PlainText)
        self.mcp_address.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.mcp_port.valueChanged.connect(self._refresh_mcp_address)
        self.copy_config_button = QPushButton(_tr("Copy the configuration"), page)
        self.copy_config_button.setObjectName("pushButton_agent_mcp_copy_config")
        self.copy_config_button.clicked.connect(lambda: self._copy_mcp(client_config))
        self.copy_desktop_button = QPushButton(_tr("Copy for Claude Desktop"), page)
        self.copy_desktop_button.setObjectName("pushButton_agent_mcp_copy_desktop")
        self.copy_desktop_button.setToolTip(_tr("Through mcp-remote, which needs Node.js: Claude Desktop starts local servers "
                                                "as programs."))
        self.copy_desktop_button.clicked.connect(lambda: self._copy_mcp(claude_desktop_config))
        self.copy_command_button = QPushButton(_tr("Copy the Claude Code command"), page)
        self.copy_command_button.setObjectName("pushButton_agent_mcp_copy_command")
        self.copy_command_button.clicked.connect(lambda: self._copy_mcp(claude_code_command))
        self.new_token_button = QPushButton(_tr("New access token"), page)
        self.new_token_button.setObjectName("pushButton_agent_mcp_new_token")
        self.new_token_button.setToolTip(_tr("Applications already set up will have to be set up again."))
        self.new_token_button.clicked.connect(self._on_new_mcp_token)
        self.mcp_result = QLabel(page)
        self.mcp_result.setTextFormat(Qt.TextFormat.PlainText)
        self.mcp_result.setWordWrap(True)
        form = QFormLayout()
        form.addRow(_tr("Port"), self.mcp_port)
        form.addRow(_tr("Address"), self.mcp_address)
        row = QHBoxLayout()
        row.addWidget(self.copy_config_button)
        row.addWidget(self.copy_desktop_button)
        row.addWidget(self.copy_command_button)
        row.addWidget(self.new_token_button)
        row.addStretch(1)
        line = QFrame(page)
        line.setObjectName("frame_agent_settings_line")
        line.setFixedHeight(1)
        layout.addWidget(hint)
        layout.addWidget(self.mcp_enabled)
        layout.addLayout(form)
        layout.addLayout(row)
        layout.addWidget(self.mcp_result)
        layout.addSpacing(10)
        layout.addWidget(line)
        self._refresh_mcp_address()
        self._on_mcp_toggled(values.mcp_enabled)

    def _refresh_mcp_address(self, _value: int = 0) -> None:
        from ...core.agent.mcp_server import server_url
        self.mcp_address.setText(server_url(self.mcp_port.value()))

    def _confirm_mcp(self, on: bool) -> None:
        """Turned on by the user: told what it lets other applications do; a refusal leaves it off."""
        if on and not self._confirm(_tr("MCP server"), _tr(
                "The MCP server lets other applications on this computer drive QGIS with the tools of FilterMate, "
                "within the limits of the Act mode: the same sources, protected layers and confirmations. Only an "
                "application that has the access token can connect. That application sends what it reads to its own "
                "AI provider.\n\nTurn the MCP server on?")):
            self.mcp_enabled.setChecked(False)
            self._mcp_token = self._mcp_token_start  # the token the click made is not kept

    def _on_mcp_toggled(self, on: bool) -> None:
        from ...core.agent.mcp_server import new_token
        if on and not self._mcp_token:
            self._mcp_token = new_token()
        for widget in (self.mcp_port, self.copy_config_button, self.copy_desktop_button, self.copy_command_button,
                       self.new_token_button):
            widget.setEnabled(on)

    def _on_new_mcp_token(self) -> None:
        from ...core.agent.mcp_server import new_token
        self._mcp_token = new_token()
        self.mcp_result.setText(_tr("New token: it applies once these settings are saved."))

    def _copy_mcp(self, text_for) -> None:
        QApplication.clipboard().setText(text_for(self.mcp_port.value(), self._mcp_token))
        self.mcp_result.setText(_tr("Copied, with the access token: keep it to yourself. Save these settings for it to apply."))

    def chosen_mcp_token(self) -> str:
        return self._mcp_token

    def chosen_mcp(self, values) -> Tuple[bool, int, str]:
        """The MCP server as set here (on, its port, its token); as ``values`` holds it in the plugin of FilterMate
        Cloud, which shows no such setting."""
        if self.mcp_enabled is None:
            return values.mcp_enabled, values.mcp_port, values.mcp_token
        return self.mcp_enabled.isChecked(), self.mcp_port.value(), self._mcp_token

    def chosen_designer(self) -> bool:
        return self.designer_workspace.isChecked()

    def chosen_followup(self) -> str:
        return str(self.followup_choice.currentData() or "push")

    def chosen_accent(self) -> str:
        """``auto``, ``plugin`` or ``custom``: the mode of the accent color of the conversation."""
        return str(self.accent_choice.currentData() or accent_color.AUTO)

    def chosen_custom_accent(self) -> Optional[str]:
        """The color picked for the ``custom`` mode as ``#rrggbb``: what the swatch shows when the mode is custom (the
        picker may have been cancelled), else the one stored, None when there is none."""
        return self._swatch_color() if self.chosen_accent() == accent_color.CUSTOM else self._custom_accent

    def _ask_color(self, current: str) -> Optional[str]:
        from qgis.PyQt.QtWidgets import QColorDialog
        color = QColorDialog.getColor(QColor(current), self, _tr("Accent color of the conversation"))
        return color.name() if color.isValid() else None

    def _swatch_color(self) -> str:
        """What the swatch shows: the color picked, else the one ``auto`` follows, else FilterMate's."""
        followed = accent_color.valid(self._auto_accent[0]) if self._auto_accent else None
        return self._custom_accent or followed or tokens(plugin_is_dark(self))["fm_accent"]

    def _pick_accent(self) -> None:
        picked = accent_color.valid(self._color_picker(self._swatch_color()))
        if picked:
            self._custom_accent = picked
            self._show_accent_mode()

    def _show_accent_mode(self) -> None:
        """The swatch (custom mode only) and the note (what the automatic mode follows) for the mode in the combo."""
        mode = self.chosen_accent()
        swatch = self._swatch_color()
        self.accent_swatch.setVisible(mode == accent_color.CUSTOM)
        self.accent_swatch.setStyleSheet(f"QPushButton {{ background: {swatch}; border: 1px solid "
                                         f"{tokens(plugin_is_dark(self))['fm_text_muted']}; border-radius: 3px; }}")
        self.accent_swatch.setToolTip(_tr("Pick the accent color: {}").format(swatch))
        self.accent_note.setVisible(mode == accent_color.AUTO)

    def _build_accent_choice(self, layout) -> None:
        """The accent color of the conversation: followed from QGIS then the system (the default), FilterMate's, or one
        the user picks; the note says which color the automatic mode follows now."""
        self.accent_choice = QComboBox(self)
        self.accent_choice.setObjectName("comboBox_agent_accent")
        self.accent_choice.addItem(_tr("Automatic (QGIS, then your system)"), accent_color.AUTO)
        self.accent_choice.addItem(_tr("FilterMate color"), accent_color.PLUGIN)
        self.accent_choice.addItem(_tr("Custom color"), accent_color.CUSTOM)
        self.accent_choice.setCurrentIndex(max(self.accent_choice.findData(self._accent_before), 0))
        label_text = _tr("Accent color of the conversation")
        self.accent_choice.setAccessibleName(label_text)
        self.accent_swatch = QPushButton(self)
        self.accent_swatch.setObjectName("pushButton_agent_accent_custom")
        self.accent_swatch.setFixedSize(28, 22)
        self.accent_swatch.setCursor(Qt.CursorShape.PointingHandCursor)
        self.accent_swatch.setAccessibleName(_tr("Pick the custom accent color"))
        self.accent_swatch.clicked.connect(self._pick_accent)
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(8)
        label = QLabel(label_text, self)
        label.setBuddy(self.accent_choice)
        row.addWidget(label)
        row.addWidget(self.accent_choice, 1)
        row.addWidget(self.accent_swatch)
        layout.addLayout(row)
        shown = accent_color.valid(self._auto_accent[0]) if self._auto_accent else None
        self.accent_note = QLabel(self)
        self.accent_note.setObjectName("label_agent_accent_note")
        self.accent_note.setWordWrap(True)
        self.accent_note.setTextFormat(Qt.TextFormat.PlainText)
        if shown:
            origin = _tr("from the theme of QGIS") if self._auto_accent[1] == accent_color.QGIS else _tr("from your system")
            self.accent_note.setText(_tr("The color followed now: {} ({})").format(shown, origin))
        else:
            self.accent_note.setText(_tr("No color of QGIS or of your system is available here: the color of "
                                         "FilterMate is used."))
        self.accent_note.setStyleSheet(f"font-size: 11px; color: {tokens(plugin_is_dark(self))['fm_text_muted']};")
        layout.addWidget(self.accent_note)
        self.accent_choice.currentIndexChanged.connect(lambda *_: self._on_accent_mode())
        self._show_accent_mode()

    def _on_accent_mode(self) -> None:
        """Custom chosen with no color yet: the swatch starts from the color followed now, and the picker opens."""
        self._show_accent_mode()
        if self.chosen_accent() == accent_color.CUSTOM and not self._custom_accent:
            self._pick_accent()

    def _build_sources(self, values) -> QWidget:
        """Platforms and connectors, each one the user's choice: nothing is on by default."""
        self._custom = custom_from_json(values.custom_sources)
        page = QWidget(self)
        hint = QLabel(_tr("The agent can search the sources ticked here. Your searches, and what the agent passes to a "
                          "connector, are sent to them; a layer added from them is read from their servers."), page)
        hint.setWordWrap(True)
        self.sources_search = QLineEdit(page)
        self.sources_search.setObjectName("lineEdit_agent_sources_search")
        self.sources_search.setPlaceholderText(_tr("Search the sources"))
        self.sources_search.setClearButtonEnabled(True)
        self.sources_search.setAccessibleName(_tr("Search the sources"))
        self.sources_search.textChanged.connect(self._search_sources)
        self.sources_tree = QTreeWidget(page)
        self.sources_tree.setObjectName("treeWidget_agent_sources")
        self.sources_tree.setHeaderHidden(True)
        self.sources_tree.setRootIsDecorated(False)
        self.sources_tree.setColumnCount(2)  # the name, and where it comes from on the right (mockup: Sources board)
        self.sources_tree.header().setStretchLastSection(False)
        self.sources_tree.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.sources_tree.header().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.sources_tree.currentItemChanged.connect(lambda *_: self._on_source_selected())
        self.sources_tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.sources_tree.customContextMenuRequested.connect(self._show_sources_menu)
        self.test_button = QPushButton(_tr("Test"), page)
        self.test_button.clicked.connect(self._on_test_source)
        self.remove_button = QPushButton(_tr("Remove"), page)
        self.remove_button.clicked.connect(self._on_remove_source)
        self.source_result = QLabel(page)
        self.source_result.setTextFormat(Qt.TextFormat.PlainText)
        self.source_result.setWordWrap(True)
        row = QHBoxLayout()
        row.addWidget(self.source_result, 1)
        row.addWidget(self.test_button)
        row.addWidget(self.remove_button)
        self.new_address = QLineEdit(page)
        self.new_address.setPlaceholderText(_tr("https://... or a portal address"))
        self.new_kind = QComboBox(page)
        self.new_kind.addItem(_tr('Detect service type'), '')
        for kind, label in ((KIND_MCP, _tr("MCP connector")), (KIND_OPENDATASOFT, "Opendatasoft"), (KIND_CKAN, "CKAN"),
                            (KIND_WFS, "WFS"), (KIND_WMS, "WMS"), (KIND_WMTS, "WMTS"), (KIND_STAC, "STAC"), (KIND_XYZ, _tr("Basemap (XYZ)")),
                            (KIND_GEOCODER, _tr("Place search")), (KIND_OVERPASS, "OpenStreetMap (Overpass)")):
            self.new_kind.addItem(label, kind)
        self.add_button = QPushButton(_tr("Add"), page)
        self.add_button.setObjectName("pushButton_agent_add_source")
        self.add_button.clicked.connect(self._on_add_source)
        self._source_kind_manual = False
        self.new_kind.activated.connect(lambda *_: setattr(self, '_source_kind_manual', True))
        self.new_address.textChanged.connect(self._detect_source_kind)
        self.new_name = QLineEdit(page)
        self.new_name.setPlaceholderText(_tr('Source name (optional)'))
        self.new_name.setMaxLength(100)
        self.new_enabled = QCheckBox(_tr('Enable after adding'), page)
        self.new_enabled.setChecked(True)
        add_row = QHBoxLayout()
        add_row.addWidget(self.new_address, 1)
        add_row.addWidget(self.new_kind)
        add_row.addWidget(self.add_button)
        layout = QVBoxLayout(page)
        layout.addWidget(hint)
        layout.addWidget(self.sources_search)
        layout.addWidget(self.sources_tree, 1)
        layout.addLayout(row)
        layout.addLayout(add_row)
        details = QHBoxLayout()
        details.addWidget(self.new_name, 1)
        details.addWidget(self.new_enabled)
        layout.addLayout(details)
        self._fill_sources(set(values.enabled_sources))
        return page

    def _source_item(self, parent, source, checked: bool) -> None:
        origin = {ORIGIN_OFFICIAL: _tr("official"), ORIGIN_COMMUNITY: _tr("community"), ORIGIN_LOCAL: _tr("this computer"),
                  ORIGIN_USER: _tr("added by you")}.get(source.origin, "")
        item = QTreeWidgetItem(parent, [source.title, origin])
        dark = self.palette().window().color().lightness() < 128
        palette = tokens(dark)
        color = {ORIGIN_OFFICIAL: DONE_COLOR["dark" if dark else "light"], ORIGIN_LOCAL: palette["fm_accent"]}.get(
            source.origin, palette["fm_text_muted"])
        item.setForeground(1, QColor(color))
        item.setTextAlignment(1, int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter))
        small = item.font(1)
        small.setPointSizeF(max(small.pointSizeF() - 1, 7))
        item.setFont(1, small)
        item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
        item.setCheckState(0, Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked)
        item.setData(0, _TURN_ROLE, source.id)
        item.setToolTip(0, plain_tooltip(f"{source.note}\n{source.address}".strip()))
        return item

    def _fill_sources(self, enabled_ids, selected_id=None) -> None:
        self.sources_tree.clear()
        groups = [(title, lambda source, key=key: source_group(source) == key) for key, title in source_group_titles()]
        for title, belongs in groups:
            group = QTreeWidgetItem(self.sources_tree, [title.upper()])
            group.setFlags(Qt.ItemFlag.ItemIsEnabled)
            font = group.font(0)
            font.setBold(True)
            font.setPointSizeF(max(font.pointSizeF() - 1, 7))
            group.setFont(0, font)
            group.setForeground(0, QColor(tokens(self.palette().window().color().lightness() < 128)["fm_text_muted"]))
            members = [source for source in self._listed() if belongs(source)]
            if not members and title == _tr("Databases of QGIS"):
                self.sources_tree.takeTopLevelItem(self.sources_tree.indexOfTopLevelItem(group))
                continue  # QGIS keeps no PostgreSQL connection: no empty group
            for source in members:
                if belongs(source):
                    item = self._source_item(group, source, source.id in enabled_ids)
                    if source.id == selected_id:
                        self.sources_tree.setCurrentItem(item)
        self.sources_tree.expandAll()
        self._search_sources(self.sources_search.text())
        self._on_source_selected()

    def _search_sources(self, text: str = "") -> None:
        """Only the sources whose name, origin, note or address holds what was typed; a group with none is hidden."""
        needle = " ".join(str(text).lower().split())
        root = self.sources_tree.invisibleRootItem()
        for row in range(root.childCount()):
            group = root.child(row)
            shown = 0
            for index in range(group.childCount()):
                item = group.child(index)
                source = next((each for each in self._listed() if each.id == item.data(0, _TURN_ROLE)), None)
                haystack = " ".join((item.text(0), item.text(1), source.note if source else "",
                                     source.address if source else "")).lower()
                hidden = bool(needle) and needle not in haystack
                item.setHidden(hidden)
                shown += 0 if hidden else 1
            group.setHidden(bool(needle) and not shown)

    def _checked_ids(self) -> Tuple[str, ...]:
        ids = []
        root = self.sources_tree.invisibleRootItem()
        for row in range(root.childCount()):
            group = root.child(row)
            for index in range(group.childCount()):
                if group.child(index).checkState(0) == Qt.CheckState.Checked:
                    ids.append(str(group.child(index).data(0, _TURN_ROLE)))
        return tuple(ids)

    def _sources_context_menu(self, item=None) -> QMenu:
        """Bulk checking of the clicked category or service type, limited to visible search results.

        As with individual checkboxes, this only edits the form: Save commits the selection.
        """
        menu = QMenu(self.sources_tree)
        menu.setObjectName("menu_agent_sources")
        root = self.sources_tree.invisibleRootItem()
        groups = [root.child(row) for row in range(root.childCount())]
        visible = [group.child(index) for group in groups if not group.isHidden()
                   for index in range(group.childCount()) if not group.child(index).isHidden()]

        def add_actions(title, items):
            heading = menu.addAction(title.replace("&", "&&"))
            heading.setEnabled(False)
            font = heading.font()
            font.setBold(True)
            heading.setFont(font)
            filtered = bool(self.sources_search.text().strip())
            for checked, label in ((True, _tr("Select all visible") if filtered else _tr("Select all")),
                                   (False, _tr("Deselect all visible") if filtered else _tr("Deselect all"))):
                action = menu.addAction(label)
                state = Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked
                action.setEnabled(self.sources_tree.isEnabled() and any(row.checkState(0) != state for row in items))
                action.triggered.connect(lambda _checked=False, rows=tuple(items), value=state:
                                         self._check_source_items(rows, value))

        if item is not None:
            group = item.parent() or item
            members = [row for row in visible if row.parent() is group]
            add_actions(group.text(0), members)
            # A category such as Open data holds several protocols. A click on a source also offers its exact type.
            by_id = {source.id: source for source in self._listed()}
            source = by_id.get(item.data(0, _TURN_ROLE))
            if source is not None and any(by_id[row.data(0, _TURN_ROLE)].kind != source.kind for row in members):
                menu.addSeparator()
                add_actions(source.kind.upper(), [row for row in visible
                            if by_id[row.data(0, _TURN_ROLE)].kind == source.kind])
        else:
            add_actions(_tr("Sources"), visible)
        return menu

    def _check_source_items(self, items, state) -> None:
        if not self.sources_tree.isEnabled():
            return
        for item in items:
            if item.flags() & Qt.ItemFlag.ItemIsEnabled and item.flags() & Qt.ItemFlag.ItemIsUserCheckable:
                item.setCheckState(0, state)

    def _show_sources_menu(self, position) -> None:
        menu = self._sources_context_menu(self.sources_tree.itemAt(position))
        try:
            bubble(menu, CURSOR)
            menu.exec(self.sources_tree.viewport().mapToGlobal(position))
        finally:
            menu.deleteLater()

    def _selected_source(self):
        item = self.sources_tree.currentItem()
        identifier = item.data(0, _TURN_ROLE) if item is not None else None
        return next((source for source in self._listed() if source.id == identifier), None)

    def _listed(self):
        """Every source of the tab: those of the plugin, those the user added, the databases of QGIS."""
        return all_sources(self._custom) + self._databases

    def _on_source_selected(self) -> None:
        source = self._selected_source()
        self.test_button.setEnabled(source is not None and self._tester is not None)
        self.remove_button.setEnabled(source is not None and source in self._custom)
        self.source_result.setText(source.note if source is not None else "")

    def _on_test_source(self) -> None:
        source = self._selected_source()
        if source is not None and self._tester is not None:
            self.source_result.setText(_tr("Testing…"))
            QCoreApplication.processEvents()
            self.source_result.setText(self._tester(source))

    def _on_add_source(self) -> None:
        if not self.new_kind.currentData():
            self.source_result.setText(_tr('Choose the service type if it cannot be detected from the address.'))
            self.new_kind.setFocus()
            return
        try:
            source = make_source(**source_draft(self.new_address.text(), self.new_kind.currentData(), self.new_name.text()))
        except ValueError as exc:
            self.source_result.setText(str(exc))
            return
        if source.id not in [other.id for other in all_sources(self._custom)]:
            if len(self._custom) >= MAX_CUSTOM:
                self.source_result.setText(_tr("Too many sources added: remove one first."))
                return
            self._custom.append(source)
        checked = set(self._checked_ids())
        if self.new_enabled.isChecked():
            checked.add(source.id)
        self._source_kind_manual = False
        self.new_address.clear()
        self.new_name.clear()
        self.new_kind.setCurrentIndex(0)
        self._fill_sources(checked, selected_id=source.id)
        self.source_result.setText(_tr('Source added to this form. Save these settings to keep it.'))

    def _detect_source_kind(self, address):
        if not self._source_kind_manual:
            kind = guess_source_kind(address)
            self.new_kind.setCurrentIndex(max(self.new_kind.findData(kind), 0))

    def prefill_source(self, draft):
        """Review an agent proposal without adding, enabling, testing or saving anything."""
        self.select_tab('sources')
        self._source_kind_manual = False
        self.new_address.setText(draft['address'])
        self.new_name.setText(draft.get('title', ''))
        if draft.get('kind'):
            self.new_kind.setCurrentIndex(max(self.new_kind.findData(draft['kind']), 0))
            self._source_kind_manual = True
        self.new_enabled.setChecked(False)
        self.source_result.setText(_tr('Unverified suggestion. Review the address and type, then test or add it yourself.'))
        self.new_address.setFocus()

    def _on_remove_source(self) -> None:
        source = self._selected_source()
        if source is not None and source in self._custom:
            self._custom.remove(source)
            self._fill_sources(set(self._checked_ids()) - {source.id})

    def chosen_sources(self) -> Tuple[str, ...]:
        return self._checked_ids()

    def chosen_custom_sources(self) -> str:
        return custom_to_json(self._custom)

    def _on_preset(self, _index: int = 0) -> None:
        """What depends on the provider: its models, its address, whether it needs a key."""
        name = self.preset.currentData()
        typed = self.model.currentText()
        listed = {self.model.itemText(index) for index in range(self.model.count())}  # the former provider's list
        self.key.clear()  # typed for the former provider: it must not be sent to this one, nor stored for it
        self.model.clear()
        self.model.addItems(MODEL_SUGGESTIONS.get(name, ()))
        # The name of a model of another provider is not one of this one: Ollama would offer to download it.
        other = _belongs_to_another(typed.strip(), name) or (typed in listed and typed not in MODEL_SUGGESTIONS.get(name, ()))
        model = "" if other else typed
        self.model.setEditText(model or ('claude-haiku-5-5' if name == 'filtermate_cloud' else ''))
        self.base_url.setPlaceholderText(PRESETS[name][1])
        no_key = name in ("ollama", "filtermate_cloud")
        self.cloud_link.setVisible(name == 'filtermate_cloud')
        self.provider_test_button.setVisible(name != 'filtermate_cloud')
        self.local_filtering_only.setVisible(name == "ollama")
        self.key_label.setVisible(not no_key)
        self.key.setVisible(not no_key)
        self.key_note.setVisible(not no_key)
        link = _key_page(name)
        self.key_link.setVisible(link is not None)
        if link is not None:
            # The text is translated, so it is escaped; the address is ours (KEY_PAGES).
            self.key_link.setText(f'<a href="{link}">{html.escape(_tr("Create a key"))}</a>')
        self._show_provider_result("")  # what the test said was about the former provider
        self._ollama_up, self._ollama_installed = None, ()  # what was known of Ollama was about another address
        self._update_ollama_widgets()
        self._on_destination()
        self._fetch_ollama_models()

    def _cloud_origin(self) -> str:
        return self.chosen_target() if self.chosen_preset() == 'filtermate_cloud' else PRESETS['filtermate_cloud'][1]

    def _update_haiku_optimization(self, _text: str = "") -> None:
        from ...core.agent.haiku_optimization import supported
        self.haiku_optimized.setEnabled(supported(self.chosen_preset(), self.chosen_model()))

    def _fetch_ollama_models(self) -> None:
        """List the models Ollama has installed, without waiting for it: the typed name stays, a missing server is
        said in the tooltip of the field."""
        if self._models_reply is not None:
            # Forgotten first: abort() says "finished" at once, and the reply must not be taken for the current one.
            reply, self._models_reply = self._models_reply, None
            reply.abort()
        if self._closing:
            return
        if self.preset.currentData() != "ollama":
            self.model.setToolTip("")
            return
        from qgis.core import QgsNetworkAccessManager
        from qgis.PyQt.QtNetwork import QNetworkRequest
        from ...core.agent.providers.ollama_chat import tags_url
        url = tags_url(self._ollama_address())
        try:
            check_base_url(url, None)  # http(s) only: a file:// address typed here was read as it was
        except ValueError:
            self._forget_listed_models()
            self.model.setToolTip(_tr("Ollama did not list any model at {}: type the name of one.").format(
                without_credentials(self._ollama_address())))
            self._set_ollama_state(False, (), self._ollama_address())
            return
        request = QNetworkRequest(QUrl(url))
        if hasattr(request, "setTransferTimeout"):
            request.setTransferTimeout(OLLAMA_TAGS_TIMEOUT_MS)
        reply = QgsNetworkAccessManager.instance().get(request)
        self._models_reply = reply
        # Qt keeps all of a reply until it is finished, and the timeout is one of silence: a server that never
        # stops sending is cut at the limit, not read for a minute.
        reply.downloadProgress.connect(
            lambda received, _total, answered=reply: answered.abort() if received > OLLAMA_TAGS_MAX_BYTES else None)
        reply.finished.connect(
            lambda answered=reply, address=self._ollama_address(): self._on_ollama_models(answered, address))

    def _ollama_address(self) -> str:
        """The address of Ollama as typed in the dialog (its default when empty), not the URL of one of its routes."""
        return self.base_url.text().strip().rstrip("/") or ALL_PRESETS["ollama"][1]

    def _show_provider_result(self, text: str) -> None:
        self.provider_result.setText(text)
        self.provider_result.setVisible(bool(text))

    def _on_test_provider(self) -> None:
        """Test: does this provider answer with this key and this model, and which chat models does it list?

        The tester waits for the provider, so the event loop runs: nothing else is started, and what comes back is
        dropped if the user chose another provider meanwhile. The key is typed here, and never shown."""
        if self._provider_tester is None or self._testing or self._closing or self._pull_reply is not None:
            return
        preset, model = self.preset.currentData(), self.model.currentText().strip()
        base_url, key = self.base_url.text().strip(), self.key.text().strip()
        if self.forget_key and not key and preset != "ollama":
            # The stored key was removed here: the tester would still read it, and say it answers.
            self._show_provider_result(_tr("Enter your API key first."))
            return
        self._testing = True
        self.provider_test_button.setEnabled(False)
        self._show_provider_result(_tr("Testing…"))
        QCoreApplication.processEvents()
        message, models = "", ()
        try:
            if self._close_asked is None:  # a close that came with that click: nothing is sent
                try:
                    _answers, message, models = self._provider_tester(preset, model, base_url, key)
                except Exception:  # a tester that fails is said, not raised from a slot
                    message, models = _tr("The test could not be made."), ()
        finally:
            self._testing = False
            self.provider_test_button.setEnabled(True)
        asked, self._close_asked = self._close_asked, None
        if asked is not None:  # Save, Cancel or Esc came meanwhile: it closes now
            self.done(asked)
            return
        if (self.preset.currentData(), self.base_url.text().strip(), self.key.text().strip()) != (preset, base_url, key):
            self._show_provider_result("")  # the answer is about another provider, address or key than the fields now
            return
        # A provider may echo what it was sent in its errors.
        self._show_provider_result(without_key(str(message), key))
        if models:
            typed = self.model.currentText()
            self.model.clear()
            self.model.addItems(models)
            self.model.setEditText(typed)

    def _forget_listed_models(self) -> None:
        """The models of a server listed before are not offered for one that lists none; the typed name stays."""
        typed = self.model.currentText()
        self.model.clear()
        self.model.setEditText(typed)

    def done(self, result) -> None:  # noqa: D401 - Qt name
        """Closed: a list of models still on its way must not reach a dialog that is gone.

        2026-11-13: the address loses the focus while super().done() hides the dialog, and editingFinished then
        sent a new request, answered once the dialog was deleted. None is sent once done() has begun.

        During a Test (the wait spins the event loop) it closes when the test ends: closed at once, the dialog would
        hide while the controller stays blocked in its event loop, a second dialog could be opened, and this one would save
        last. A Save during a download is refused: it would abort it and keep a model that is not there."""
        if self._testing:
            self._close_asked = result
            return
        if self._pull_reply is not None and result == QDialog.DialogCode.Accepted:
            return
        self._closing = True
        if self._models_reply is not None:
            reply, self._models_reply = self._models_reply, None
            reply.abort()
        self._end_pull("closing")  # Ollama keeps the part it got, and resumes it at the next download
        super().done(result)

    def _on_ollama_models(self, reply, address: str) -> None:
        if reply is not self._models_reply:  # replaced by a newer request, or the dialog moved on
            reply.deleteLater()
            return
        self._models_reply = None
        names, every_name, answers = [], [], False
        try:
            import json
            from ...core.agent.providers.ollama_chat import installed_models
            payload = json.loads(bytes(reply.read(OLLAMA_TAGS_MAX_BYTES) or b"").decode("utf-8", "replace") or "{}")
            names = installed_models(payload)
            every_name = installed_models(payload, limit=None)  # the list shown is cut; "is it installed?" is not
            answers = isinstance(payload, dict) and isinstance(payload.get("models"), list)  # Ollama says its models
        except Exception:  # whatever a server answers (read() gives None without a body): this is a slot
            names, every_name, answers = [], [], False
        finally:
            reply.deleteLater()
        if self.preset.currentData() != "ollama":
            return
        self._set_ollama_state(answers, every_name, address)
        if not names:
            self._forget_listed_models()
            if answers:  # Ollama is there and has no chat model: the one that fits a small GPU is proposed
                from ...core.agent.providers.ollama_chat import RECOMMENDED_LOCAL_MODEL
                self.model.setToolTip(_tr("Ollama has no chat model yet: download one."))
                if not self.model.currentText().strip():
                    self.model.setEditText(RECOMMENDED_LOCAL_MODEL)
            else:
                self.model.setToolTip(_tr("Ollama did not list any model at {}: type the name of one.").format(
                    without_credentials(address)))
            return
        typed = self.model.currentText().strip()
        self.model.clear()
        self.model.addItems(names)
        self.model.setEditText(typed or names[0])
        self.model.setToolTip(_tr("Models installed in Ollama ({}).").format(len(names)))

    def _set_ollama_state(self, answers: bool, names, address: str) -> None:
        """What the last list said: Ollama answers or not, and which models it has. The note shows the address."""
        from ...core.agent.providers.ollama_chat import OLLAMA_DOWNLOAD_PAGE
        self._ollama_up, self._ollama_installed = bool(answers), tuple(names)
        text = html.escape(_tr("Ollama does not answer at {}: install it, start it, then Refresh.").format(
            without_credentials(address)))
        self.ollama_install_note.setText(
            f'{text} <a href="{OLLAMA_DOWNLOAD_PAGE}">{html.escape(_tr("Get Ollama"))}</a>')
        self._update_ollama_widgets()

    def _update_ollama_widgets(self, _text: str = "") -> None:
        """The install note and Refresh, the Download button, and the progress of a download: shown by what is known."""
        ollama = self.preset.currentData() == "ollama"
        pulling = self._pull_reply is not None
        wanted = self.model.currentText().strip()
        offer = False
        if ollama and self._ollama_up is True and wanted and not pulling:
            from ...core.agent.providers.ollama_chat import canonical_model
            installed = {canonical_model(name) for name in self._ollama_installed}  # "llama3" is "llama3:latest"
            offer = canonical_model(wanted) not in installed
        self.ollama_install_row.setVisible(ollama and self._ollama_up is False and not pulling)
        self.ollama_download_button.setVisible(offer)
        self.ollama_progress.setVisible(ollama and pulling)
        self.ollama_cancel_button.setVisible(ollama and pulling)
        self.ollama_download_row.setVisible(offer or (ollama and pulling))

    # -- the download of a model into Ollama ---------------------------------------------------------------------

    def _on_download_model(self) -> None:
        """Download: ask first (several GB), then post to the Ollama of this dialog and follow the lines it streams."""
        from ...core.agent.providers.ollama_chat import pull_body, pull_url
        model = self.model.currentText().strip()
        if (self._pull_reply is not None or self._testing or self._closing or self.preset.currentData() != "ollama"
                or not model):
            return  # a Test spins the event loop: a click let through must not start a download beside it
        url = pull_url(self._ollama_address())
        try:
            check_base_url(url, None)  # the same address as the list, http(s) only
        except ValueError:
            self._show_provider_result(_tr("This address is not a web address."))
            return
        if not ask_plain(self, _tr("Download a model"), _tr(
                "Download {} into Ollama? A model weighs several GB: it takes a while, and the space on the disk of "
                "the computer that runs Ollama.").format(model)):
            return
        from qgis.core import QgsNetworkAccessManager
        from qgis.PyQt.QtNetwork import QNetworkRequest
        request = QNetworkRequest(QUrl(url))
        request.setHeader(QNetworkRequest.KnownHeaders.ContentTypeHeader, "application/json")
        # Only to the address typed here: a redirection is not followed.
        request.setAttribute(QNetworkRequest.Attribute.RedirectPolicyAttribute,
                             QNetworkRequest.RedirectPolicy.ManualRedirectPolicy)
        if hasattr(request, "setTransferTimeout"):
            request.setTransferTimeout(OLLAMA_PULL_IDLE_MS)  # the silence limit, not a default that cuts a long download
        self._pull_model, self._pull_address, self._pull_end = model, self._ollama_address(), None
        self._pull_buffer = bytearray()
        reply = QgsNetworkAccessManager.instance().post(request, QByteArray(pull_body(model)))
        self._pull_reply = reply
        reply.readyRead.connect(self._on_pull_data)
        reply.finished.connect(lambda answered=reply: self._on_pull_finished(answered))
        self._pull_idle.start()
        self.ollama_progress.setRange(0, 0)  # busy until a size is known
        for widget in (self.preset, self.model, self.base_url, self.provider_test_button, self.save_button):
            widget.setEnabled(False)  # Save too: it would abort the download and keep a model that is not there
        self._show_provider_result(_tr("Downloading {}…").format(model))
        self._update_ollama_widgets()

    def _on_cancel_download(self) -> None:
        self._end_pull("cancelled", _tr("Download cancelled."))

    def _on_pull_idle(self) -> None:
        self._end_pull("silent", _tr("Ollama sent nothing for {} seconds: the download was stopped.").format(
            OLLAMA_PULL_IDLE_MS // 1000))

    def _end_pull(self, why: str, message: str = "") -> None:
        """Stop the download for ``why``; its reply finishes, and ``_on_pull_finished`` puts the dialog back."""
        reply = self._pull_reply
        if reply is None or self._pull_end is not None:
            return
        self._pull_end = why
        self._pull_idle.stop()
        if message:
            self._show_provider_result(message)
        reply.abort()

    def _on_pull_data(self) -> None:
        reply = self._pull_reply
        if reply is None or self._pull_end is not None:
            return
        self._pull_idle.start()
        self._feed_pull(bytes(reply.readAll()))

    def _feed_pull(self, data: bytes, last: bool = False) -> None:
        """Take what came of the stream: every complete line says where the download is."""
        self._pull_buffer.extend(data)
        *lines, rest = bytes(self._pull_buffer).split(b"\n")
        self._pull_buffer = bytearray(rest)
        if last and rest.strip():
            lines.append(rest)
            self._pull_buffer = bytearray()
        from ...core.agent.providers.ollama_chat import PullError, pull_progress
        for line in lines:
            if self._pull_end is not None:
                return
            if not line.strip():
                continue
            try:
                progress = pull_progress(line)
            except PullError as exc:
                self._end_pull("failed", _tr("Ollama could not download {}: {}").format(
                    self._pull_model, exc.error.message))
                return
            if progress is not None:
                self._show_pull_progress(*progress)
        if len(self._pull_buffer) > OLLAMA_PULL_MAX_LINE:  # no end of line in a megabyte: not a stream of Ollama
            self._end_pull("failed", _tr("The answer of Ollama could not be read."))

    def _show_pull_progress(self, status: str, received: int, total: int) -> None:
        if status == "success":
            self._end_pull("success", _tr("{} is downloaded.").format(self._pull_model))
            return
        if total > 0:
            self.ollama_progress.setRange(0, PULL_PERMILLE)
            self.ollama_progress.setValue(received * PULL_PERMILLE // total)
            detail = _tr("{} of {}").format(_size_text(received), _size_text(total))
        else:
            self.ollama_progress.setRange(0, 0)
            detail = status
        self._show_provider_result(_tr("Downloading {}: {}").format(self._pull_model, detail))

    def _on_pull_finished(self, reply) -> None:
        if reply is not self._pull_reply:  # not the current download: forgotten
            reply.deleteLater()
            return
        from qgis.PyQt.QtNetwork import QNetworkReply, QNetworkRequest
        if self._pull_end is None:  # it ended by itself: what is left of the stream may say why
            try:
                self._feed_pull(bytes(reply.readAll()), last=True)
            except Exception:  # whatever came: this is a slot
                self._pull_end = "failed"
                self._show_provider_result(_tr("The answer of Ollama could not be read."))
            if self._pull_end is None:
                self._pull_end = "failed"
                status = reply.attribute(QNetworkRequest.Attribute.HttpStatusCodeAttribute)
                if reply.error() == QNetworkReply.NetworkError.NoError:
                    self._show_provider_result(_tr("The download ended before its end."))
                elif isinstance(status, int) and status >= 400:
                    self._show_provider_result(_tr("Ollama refused the download of {}.").format(self._pull_model))
                elif isinstance(status, int) and status >= 300:  # a redirection is not followed: not a download
                    self._show_provider_result(_tr("The download of {} failed.").format(self._pull_model))
                elif isinstance(status, int) and status > 0:  # answered, then the stream was cut
                    self._show_provider_result(_tr("The connection to Ollama was lost during the download of {}.")
                                               .format(self._pull_model))
                else:
                    self._show_provider_result(_tr("Ollama could not be reached at {}.").format(
                        without_credentials(self._pull_address)))
        self._pull_idle.stop()
        self._pull_reply = None
        self._pull_buffer = bytearray()
        reply.deleteLater()
        for widget in (self.preset, self.model, self.base_url, self.save_button):
            widget.setEnabled(True)
        self.provider_test_button.setEnabled(self._provider_tester is not None)
        if self._pull_end == "success" and not self._closing:
            self._ollama_installed += (self._pull_model,)  # installed, whatever the next list says
            self.model.setEditText(self._pull_model)
            self._fetch_ollama_models()  # the list now has it
        self._update_ollama_widgets()

    def _on_destination(self, _text: str = "") -> None:
        """A key and a consent are for one server: another one starts without them."""
        self.cloud_account.destination_changed()
        target = self.chosen_target()
        if self._key_target is not None and target != self._key_target:
            self.key.clear()  # typed for another server: it must not be sent to this one, nor stored for it
        self._key_target = target
        stored = (self._values.preset != 'filtermate_cloud' and bool(self._values.authcfg)
                  and self._values.key_target == target and not self.forget_key)
        self.key.setPlaceholderText(_tr("Stored: leave empty to keep it") if stored else "")
        self.forget_button.setVisible(stored and self.key.isVisibleTo(self))
        stored_target = self._values.consent_target
        if self.preset.currentData() == "ollama":  # an Ollama address saved with /v1, up to 5.1, is the same server
            stored_target = self._target_of("ollama", stored_target) if stored_target else ""
        same_provider = (self.chosen_preset() == self._values.preset or
                         'filtermate_cloud' not in (self.chosen_preset(), self._values.preset))
        self.consent.setChecked(self._values.consent and stored_target == target and same_provider)
        name = preset_label(self.preset.currentData()) if self.preset.currentData() else self.preset.currentText()
        self.consent.setText(_tr("I agree to send this data to {}").format(name))

    def _on_forget(self) -> None:
        self.forget_key = True
        self._on_destination()

    def chosen_target(self) -> str:
        return self._target_of(self.preset.currentData(), self.base_url.text())

    def chosen_preset(self) -> str:
        return self.preset.currentData()

    def chosen_model(self) -> str:
        return self.model.currentText().strip()

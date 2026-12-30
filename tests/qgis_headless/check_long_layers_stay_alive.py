"""The panels on a long layer, in the complete plugin, run by QGIS with --code: QGIS answers while they read it.

Same harness as check_pick_several.py: a disposable --profiles-path, --profile and --noplugins; FM_LAYOUT_GUI_WORK and
FM_LAYOUT_GUI_SOURCE (parent of a source-only filter_mate copy). Results go to FM_LAYOUT_GUI_WORK/results.json and
checks.log, with the times measured (METRIC).

    docker run --rm --init -m 4g --network none -v "$PWD:/src:ro" qgis/qgis:ltr bash -c "mkdir -p /tmp/s/filter_mate \\
        /tmp/work && cp -r /src/. /tmp/s/filter_mate && FM_LAYOUT_GUI_WORK=/tmp/work FM_LAYOUT_GUI_SOURCE=/tmp/s \\
        dbus-run-session -- xvfb-run -a -s '-screen 0 1600x1000x24' qgis --nologo --noversioncheck --noplugins \\
        --lang en --profiles-path /tmp/work/profiles --profile bench \\
        --code /tmp/s/filter_mate/tests/qgis_headless/check_long_layers_stay_alive.py; cat /tmp/work/checks.log"

What it holds, on a GeoPackage of 480 000 places (FM_LONG) and a GeoJSON of as many opened with a filter: a panel opened,
then a filter set under it, and another one before the first is read; a click in its chart while it is read; a panel
closed, and in the end a project cleared, while a task reads. Between them, « Several » with every one of 30 000 places
ticked (FM_MANY), and Filter from them: of a GeoPackage, then of a Shapefile and of a layer in memory, which refuse so many.
No figure of a filter that is gone is shown, and what is shown in the end is right.

What the panels read holds the event loop of QGIS for less than ``MOST_HELD`` seconds: before 2026-12-28 a panel opened
there held it 0.9 s, two filters 0.7 to 1.2 s. « Several » and its rows, read and drawn on this thread: ``MOST_HELD_TICKS``;
so is what the filter leaves of the long layer it lists, under ``long_reads.MOST_AT_ONCE`` places (« a panel removed while it is
read that EXPLORING lists »: 48 000). How many rows it holds is told beside these.

As a panel is opened or removed the dock is laid out again, 0.3 to 0.4 s whatever is in it: the same is done three times with
a panel on a short layer, then three times on the long one, and the turn in the middle holds QGIS ``MOST_LONGER`` more at most.
None of the three as long as ``MOST_EVER`` (seen once in 60 of them, 0.53 s, where nothing was read: 2026-12-30), and nothing is
read on this thread in one longer than ``MOST_HELD_REST``.

Before that, on 300 000 places (FM_REST) in a GeoPackage, then in memory, what the panels still read on the thread of the
interface before 2026-12-28, for less than ``MOST_HELD_REST`` seconds in a row: a joined field, a virtual field, a variable
of the project, an aggregate, a label; the figures of the selection; those of the part the map shows; a layer edited sooner
than it is read, whose figures follow; the map that follows a table; a GeoJSON opened with a filter; and « Several » of
EXPLORING on the very layer of the panel, whose rows are ticked as a chart is clicked. FM_ONLY plays these scenes alone, or
one of them, by its first letters (``rest``, ``rest_listed``).

The same step holds QGIS 0.1 s more or less from one time to the next. Over ``MOST_HELD_REST`` and under ``MOST_EVER``, one
that can be done again in the same state is, three times, and the turn in the middle counts (``played``); ``MOST_AGAIN`` of
them in a run, the last lines say which. The others fail the first time: the GeoJSON of ``rest_served``, of which QGIS and
the panels keep the counts and the copy without a filter; ``rest_edited``, whose edits stay; the steps on ``FM_LONG`` places,
that have more room. ``MOST_EVER`` fails whatever is done again.

These seconds are those of QGIS 3.44 and 4.4 as they are distributed. A debug build, as the nightly image of 4.5, reads three
times as slowly, without FilterMate too: ``slowness`` has QGIS go through a layer in memory first, and all these bounds,
nothing else, are as many times longer (``METRIC speed``, and a NOTE when they are).

And what a task does twice, or once too often (review of 2026-12-28), where QGIS 4.3 and 4.4 crash or QGIS before 4.3 reads a
project being cleared; FM_TIMES says how many times each race is run. A virtual field read over a part of the map without a
place (``rest_nowhere``), as another layer of its GeoPackage is given its first filter (``rest_together``), in « Several »
as Filter is clicked (``rest_meanwhile``), and as the project is cleared (``rest_cleared``); clicks one after the other on
the panel of a long GeoJSON (in ``rest_served``); more places selected than ``ROWS_AT_ONCE``, hidden by a filter
(``rest_hidden``); an edit saved in a layer as another one of its database is read (``rest_saved``); two places of a long
GeoJSON that « Exclude » hid, ticked and selected on the map again once its filter shows them (``rest_excluded``).

Told alone (METRIC), without a bound. The dock laid out again, whatever is in it: a panel opened on a short layer or removed
from it, a project cleared. And what QGIS reads of a GeoJSON from end to end, on this thread, before this lot too: its extent
once, as it is opened with a filter (``capture_processing_settings`` asks it, for the variables of Processing); the list of
« Several » in ``rest_excluded``, 10 to 13 s as « Exclude » then Filter are clicked, 4 to 6 s as that filter goes (14 s and
6 s before 2026-12-28).

``rest_joined`` and ``rest_expressions`` played alone fail on a click in a chart: EXPLORING is on « One » there, and
« Several » reads the places it ticks as its group opens, 0.65 s for 75 000, 0.83 s in memory (2 s and 2.7 s before
2026-12-28). In a complete run ``rest_listed`` left it on « Several ».
"""
import faulthandler
import gc
import hashlib
import json
import os
from pathlib import Path
import sys
import threading
import time
import traceback
from collections import Counter

from qgis.core import (
    Qgis, QgsApplication, QgsCoordinateReferenceSystem, QgsDataSourceUri, QgsExpressionContextUtils, QgsFeature, QgsField,
    QgsGeometry, QgsPointXY, QgsProject, QgsRectangle, QgsRelation, QgsVectorFileWriter, QgsVectorLayer, QgsVectorLayerJoinInfo,
)
from qgis.PyQt.QtCore import QCoreApplication, QEvent, QSettings, Qt, QTimer, QVariant
from qgis.PyQt.QtTest import QTest
import qgis.utils

faulthandler.enable()
sys.dont_write_bytecode = True
WORK = Path(os.environ["FM_LAYOUT_GUI_WORK"])
SOURCE = Path(os.environ["FM_LAYOUT_GUI_SOURCE"])
RESULTS, ERRORS, AGAIN = [], [], []  # AGAIN: the steps done again
START = time.monotonic()
LONG = int(os.environ.get("FM_LONG", 480_000))
TYPES = ("cafe", "bar", "museum", "atm")
MANY = int(os.environ.get("FM_MANY", 30_000))
REST = int(os.environ.get("FM_REST", 300_000))
TIMES = int(os.environ.get("FM_TIMES", 10))
ONLY = os.environ.get("FM_ONLY", "").replace("_", " ")  # the scenes to play, by their first letters: "long", "rest_led"…
# The most seconds QGIS is held in a row: without what Python takes to free its memory, and with it (``Held``)
MOST_HELD = (0.4, 0.6)
MOST_HELD_REST = (0.25, 0.4)
MOST_EVER = (0.5, 0.6)  # whatever is done again
MOST_HELD_TICKS = (5.0, 6.0)  # the rows themselves are read and drawn on this thread
MOST_LONGER = 0.15  # a panel opened on a long layer, or removed from it, than on a short one
MOST_AGAIN = 2  # steps done again in a run
SEEN = int(os.environ.get("FM_SEEN", 2))  # places told of what holds QGIS (``Held.blame``), 12 at least over ``MOST_EVER``
# Seconds to go through 300 000 places in memory (``slowness``): what the bounds are said for, and under what a QGIS is an
# ordinary one. Read on 2026-12-30, on a machine shared with other benches: 0.102 to 0.153 s in 66 runs of 3.44 and 4.4, 0.238
# to 0.308 s in 6 of the debug build of 4.5, nothing between the two
SPEED, SPEED_ORDINARY = 0.10, 0.20
SPEED_MOST = 4.0  # times longer, at most
SLOWER = 1.0  # how many times slower than that this QGIS reads (``slowness``): so many times longer it may be held
READS = {"facets.gather", "custom_widgets.rows_of", "__init__.safe_iterate_features", "async_query.read_now"}


def note(line):
    """And where Python is, once nothing more is told for 5 minutes. Not every 2 minutes: those stacks, read while it runs,
    crashed it (« exit 139 » without « Fatal Python error », 2026-12-29)."""
    with (WORK / "checks.log").open("a", encoding="utf-8") as stream:
        stream.write(line + "\n")
    faulthandler.dump_traceback_later(300)


def save_report():
    report = {"qgis": Qgis.QGIS_VERSION, "scope": "the panels on a long layer", "results": RESULTS, "played_again": AGAIN,
              "slower": SLOWER, "exceptions": ERRORS, "elapsed_seconds": round(time.monotonic() - START, 2)}
    (WORK / "results.json").write_text(json.dumps(report, indent=2), encoding="utf-8")


def check(label, condition, detail=""):
    RESULTS.append({"label": label, "passed": bool(condition), "detail": str(detail)[:800]})
    note(f"{'PASS' if condition else 'FAIL'} {label}" + (f": {str(detail)[:800]}" if not condition else ""))
    save_report()
    return bool(condition)


def require(label, condition, detail=""):
    if not check(label, condition, detail):
        raise RuntimeError(label)


def exception(kind, value, tb, *_args, **_kwargs):
    ERRORS.append("".join(traceback.format_exception(kind, value, tb)))
    save_report()


def until(condition, seconds=60):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        QCoreApplication.processEvents()
        if condition():
            return True
        QTest.qWait(20)
    return False


def idle():
    return not [task for task in QgsApplication.taskManager().activeTasks()
                if task.description().startswith("FilterMate")]


def settle(wait=150):
    QTest.qWait(wait)
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    QCoreApplication.processEvents()


def picked(dock, layer, wait=1500):
    """The dock on ``layer``, as when it is picked by hand in the list of FILTERING. Set there by the program alone, some
    seconds after the project is opened, the dock went back to the layer of before, or did not hear of it (2026-12-30)."""
    from filter_mate.ui.widgets.layer_chooser_mirror import record_user_pick
    dock.comboBox_filtering_current_layer.setLayer(layer)
    record_user_pick(dock, layer)
    settle(wait)


class Held:
    """How long the event loop of QGIS was held at most, between two beats of a timer, and by what. Told apart: what Python
    takes to look for what nothing holds any more, 0.05 s, up to 0.3 s after all these layers, in any turn of anything
    (2026-12-29).

    Args:
        most: The most seconds, without that and with it (``MOST_HELD``); None when it is told alone.
        listed: « Several », whose rows are counted beside: the more it has, the longer they take.
    """

    def __init__(self, label, most=MOST_HELD, listed=None):
        self.label, self.most, self.listed = label, most, listed
        self.longest, self.whole, self.by, self.reads = 0.0, 0.0, Counter(), set()
        self.collecting = 0.0

    def beat(self):
        now = time.monotonic()
        whole, held = now - self.last, now - self.last - self.collecting
        self.whole = max(self.whole, whole)
        if held > self.longest:
            self.longest, self.by = held, self.seen
        if held > MOST_HELD_REST[0] * SLOWER:
            self.reads.update(name for _line, names in self.seen for name in names if name in READS)
        self.last, self.seen, self.collecting = now, Counter(), 0.0

    def collect(self, phase, _told):
        if phase == "stop" and threading.current_thread() is threading.main_thread():
            self.collecting += time.monotonic() - self.collects
        self.collects = time.monotonic()

    def look(self):
        """In a thread of its own: where the thread of the interface is, while it is held."""
        while not self.over.wait(.01):
            if time.monotonic() - self.last > .04:
                frame, names = sys._current_frames()[threading.main_thread().ident], []
                line = frame.f_lineno
                while frame is not None and len(names) < 30:
                    names.append(f"{Path(frame.f_code.co_filename).stem}.{frame.f_code.co_name}")
                    frame = frame.f_back
                self.seen[line, tuple(names)] += 1

    def over_most(self, most):
        return self.longest >= most[0] * SLOWER or self.whole >= most[1] * SLOWER

    @property
    def blame(self):
        """Where it was seen the most often. More of it, and from further, of what should never last that long."""
        long = self.longest >= MOST_EVER[0] * SLOWER and self.most is not MOST_HELD_TICKS
        seen = Counter()
        for (line, names), count in self.by.items():
            seen[f"{line} {' < '.join(names[:30 if long else 9])}"] += count
        return " | ".join(f"{count} x {names}" for names, count in seen.most_common(max(SEEN, 12) if long else SEEN))

    def __enter__(self):
        QCoreApplication.processEvents()  # what was due before: it came before the first beat, in the same turn
        self.seen, self.over = Counter(), threading.Event()
        self.began = self.last = time.monotonic()
        self.timer = QTimer()
        self.timer.timeout.connect(self.beat)
        self.timer.start(5)
        gc.callbacks.append(self.collect)
        threading.Thread(target=self.look, daemon=True).start()
        return self

    def __exit__(self, kind, *_raised):
        self.beat()
        self.timer.stop()
        gc.callbacks.remove(self.collect)
        self.over.set()
        note(f"METRIC {self.label}: held {self.longest:.2f} s at most, {self.last - self.began:.2f} s in all"
             + (f", {self.whole:.2f} s with the garbage collected" if self.whole > self.longest + .02 else "")
             + (f", {self.listed.list_widgets[self.listed.layer.id()].count()} rows in « Several »" if self.listed else "")
             + (f"; by {self.blame}" if self.by else ""))
        if kind is None and self.most is not None:
            answers(self.label, not self.over_most(self.most), self)


def answers(label, right, *turns):
    check(f"{label}: QGIS answers meanwhile", right, " / ".join(
        [f"{held.longest:.2f} s, {held.whole:.2f} s with the garbage collected" for held in turns] + [turns[0].blame]))


def middle(turns):
    """``(without the garbage collected, with it)``: the turn in the middle of three."""
    return tuple(sorted(getattr(held, of) for held in turns)[1] for of in ("longest", "whole"))


def played(label, step, back):
    """What ``step`` says, done while QGIS is held ``MOST_HELD_REST`` at most. When it was longer, and never as long as
    ``MOST_EVER``, it is done again three times, after ``back``, which puts everything as it was before: the turn in the middle
    counts."""
    with Held(label, None) as first:
        right = step()
    if not first.over_most(MOST_HELD_REST) or first.over_most(MOST_EVER) or len(AGAIN) == MOST_AGAIN:
        answers(label, not first.over_most(MOST_HELD_REST), first)
        return right
    AGAIN.append(label)
    turns = []
    for turn in range(1, 4):
        back()
        with Held(f"{label}, again {turn}", None) as held:
            right = step() and right
        turns.append(held)
    longest, whole = middle(turns)
    answers(label, longest < MOST_HELD_REST[0] * SLOWER and whole < MOST_HELD_REST[1] * SLOWER
            and not any(held.over_most(MOST_EVER) for held in turns), first, *turns)
    return right


def laid_out(label, step, back, short=None, listed=None):
    """A panel opened or removed, three times: the dock is laid out again. ``short``: how long the same held QGIS with a
    panel on a short layer; None when this is it. Returns what ``step`` says, and how long it held QGIS."""
    turns, right = [], True
    for turn in range(1, 4):
        if turns:
            back()
        with Held(f"{label}, {turn}", None, listed) as held:
            right = step() and right
        turns.append(held)
    longest = middle(turns)[0]
    if short is not None:
        answers(label, longest < short + MOST_LONGER * SLOWER and not any(held.over_most(MOST_EVER) for held in turns), *turns)
        reads = set().union(*(held.reads for held in turns))
        check(f"{label}: nothing is read on this thread in a turn that long", not reads, sorted(reads))
    return right, longest


def slowness():
    """How many times slower than QGIS as it is distributed this one goes through a layer in memory, that nobody else reads:
    the shortest of five times, which a busy machine changes the least. 1 for an ordinary one, whatever it says."""
    layer, times = places("speed", None, count=300_000), []
    for _turn in range(5):
        began = time.monotonic()
        count = sum(1 for _ in layer.getFeatures())
        times.append(time.monotonic() - began)
        assert count == 300_000
    slower = 1.0 if min(times) < SPEED_ORDINARY else min(min(times) / SPEED, SPEED_MOST)
    note(f"METRIC speed: {min(times):.3f} s to go through 300 000 places in memory ({', '.join(f'{one:.3f}' for one in times)}),"
         f" bounds x {slower:.2f}")
    if slower != 1:
        note(f"NOTE QGIS may be held {slower:.2f} times longer than the ordinary here, because this QGIS reads"
             f" {min(times) / SPEED:.2f} times more slowly"
             + (f"; {SPEED_MOST:g} times is the most that is allowed" if slower == SPEED_MOST else ""))
    return slower


def written(memory, driver="GPKG", suffix=".gpkg"):
    """The layer in memory ``memory``, in a file."""
    options = QgsVectorFileWriter.SaveVectorOptions()
    options.driverName, options.fileEncoding = driver, "UTF-8"
    path = str(WORK / (memory.name() + suffix))
    result = QgsVectorFileWriter.writeAsVectorFormatV3(memory, path, QgsProject.instance().transformContext(), options)
    assert result[0] == QgsVectorFileWriter.WriterError.NoError, result
    layer = QgsVectorLayer(path, memory.name(), "ogr")
    assert layer.isValid(), layer.error().message()
    return layer


def table(name, fields, rows):
    """A table without geometry, in memory."""
    memory = QgsVectorLayer("None?" + "&".join(f"field={field}" for field in fields), name, "memory")
    features = []
    for row in rows:
        item = QgsFeature(memory.fields())
        item.setAttributes(list(row))
        features.append(item)
    memory.dataProvider().addFeatures(features)
    return memory


def places(name, driver, suffix="", count=LONG):
    """``count`` places, a type each in turn, as many stars as their number modulo 100. No driver: in memory."""
    memory = QgsVectorLayer("Point?crs=EPSG:2154&field=id:integer&field=type:string(20)&field=stars:integer"
                            "&field=name:string(40)", name, "memory")
    fields, features = memory.fields(), []
    for number in range(1, count + 1):
        item = QgsFeature(fields)
        item.setAttributes([number, TYPES[number % 4], number % 100, f"Place {number}"])
        item.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(650000 + number % 1000, 6860000 + number // 1000)))
        features.append(item)
    memory.dataProvider().addFeatures(features)
    return memory if driver is None else written(memory, driver, suffix)


def digits(text):
    return "".join(letter for letter in text.split("/")[0] if letter.isdigit())


def steps(dock, layer, explored, short=None):
    """The panels on ``layer``, while EXPLORING is on ``explored``: a short layer, or that one, in « Several ». ``short``: how
    long a panel opened on the short one held QGIS."""
    beside = explored is not layer
    where, most = ("", MOST_HELD) if beside else (" that EXPLORING lists", MOST_EVER)
    listed = dock.checkableComboBoxFeaturesListPickerWidget_exploring_multiple_selection
    from filter_mate.core.modules import model
    modules, sections = dock._fm_modules, dock._fm_sections
    seen = []  # every number the count said

    def control(module_id, title):
        tab = modules.tab(module_id)
        return tab.control(next(row["id"] for row in tab.widgets() if row["title"] == title))

    def figure(module_id):
        found = digits(control(module_id, "Count").value.text())
        if not seen or seen[-1] != found:
            seen.append(found)
        return found

    def bars(module_id):
        return {bar.get("value"): bar.get("count") for bar in control(module_id, "Types").chart.bars or ()}

    def panel(title, about):
        made = modules.create(title, widget=dict(kind="stat", layer=about.id(), aggregate="count", title="Count"))
        modules.save_widget(made, dict(kind="chart", layer=about.id(), field="type", mode="categories", title="Types"))
        return made

    def show(module_id):
        key = model.section_key(module_id)
        sections.open_section(key)
        modules.section_opened(key)

    def says(module_id):
        modules.refresh_status()  # as twice a second: a layer read sooner says nothing
        return modules.tab(module_id)._status.text()

    def queried(text):
        assert layer.setSubsetString(text), text

    canvas = qgis.utils.iface.mapCanvas()
    canvas.freeze(True)  # the map drawn again is none of the panels
    picked(dock, explored)
    if not beside:
        choice = dock._fm_native.choice
        if "exploring" in sections._pages:
            sections.open_section("exploring")
            settle(900)
        QTest.mouseClick(choice.segments(choice.current()).button("multiple_selection"), Qt.MouseButton.LeftButton)
        settle(2500)
    pid = None

    def opened(about, every):
        nonlocal pid
        pid = panel("Places", about)
        show(pid)
        return until(lambda: figure(pid) == str(every) and sum(bars(pid).values()) == every)

    def closed():
        modules.delete(pid)
        settle(900)
        modules._facets.forget()  # else what was read of the layer serves again

    def removed(about, every, part, others):
        """A panel removed while a task reads: ``others``, the filters it is given, which leave one place out of ``part``."""
        other = panel("Others", about)
        show(other)
        assert about.setSubsetString(next(others))
        until(lambda: False, .4)
        modules.delete(other)
        show(pid)
        return until(lambda: figure(pid) == str(every // part))

    def unfiltered(about):
        about.setSubsetString("")
        settle(1500)

    def leaving(part):
        """Three filters that leave one place out of ``part``: none of them is read twice."""
        return iter([f'"stars" < {100 // part}' + f" AND {turn} = {turn}" * bool(turn) for turn in range(3)])
    if beside:
        _right, short = laid_out("a panel opened on a short layer", lambda: opened(explored, MANY), closed)
        others = leaving(5)
        _right, short_removed = laid_out("a panel removed, on a short layer", lambda: removed(explored, MANY, 5, others),
                                         lambda: unfiltered(explored))
        unfiltered(explored)
        closed()
    right, _longest = laid_out(f"a panel opened on a long layer{where}", lambda: opened(layer, LONG), closed, short)
    check(f"it shows every place{where}", right, (figure(pid), bars(pid)))

    said = []
    with Held(f"a filter set under it{where}", most):
        queried("\"type\" = 'cafe'")
        right = until(lambda: said.append(says(pid)) or figure(pid) == str(LONG // 4) and bars(pid).get("bar", 0) == 0)
    check(f"it shows what the filter leaves{where}", right, (figure(pid), bars(pid)))
    check("it says that it reads", "Loading values…" in said, set(said))
    check("and no longer does", until(lambda: "Loading" not in says(pid), 5), says(pid))

    with Held(f"a filter set while the one before is read{where}", most):
        queried("")
        until(lambda: figure(pid) is None, .3)
        queried("\"stars\" < 50")
        until(lambda: figure(pid) is None, .3)
        seen.clear()
        figure(pid)  # shown until the last one is read
        queried("\"type\" <> 'cafe'")
        right = until(lambda: figure(pid) == str(LONG * 3 // 4))
    settle(1500)
    check("the last one is what it shows", right and figure(pid) == str(LONG * 3 // 4), figure(pid))
    check("and no figure of one that is gone", seen[1:] == [str(LONG * 3 // 4)], seen)

    # A click in the chart while the layer is read: its places are selected once it is
    chart = control(pid, "Types").chart

    def click(kind):
        at = [bar.get("value") for bar in chart.bars].index(kind)
        QTest.mouseClick(chart, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                         chart.bar_rects()[at].center().toPoint())
    with Held(f"a click in the chart while the layer is read{where}", most):
        queried("")
        until(lambda: False, .4)
        click("museum")
        right = until(lambda: layer.selectedFeatureCount() == LONG // 4)
    check("the places it chooses are selected", right and all(
        layer.getFeature(key)["type"] == "museum" for key in layer.selectedFeatureIds()[:50]),
        (layer.selectedFeatureCount(), figure(pid)))
    click("museum")
    check("clicked again, every place is counted", until(lambda: figure(pid) == str(LONG)
                                                        and not layer.selectedFeatureCount()), figure(pid))

    if beside:
        # The first time EXPLORING, in view as that panel goes, takes the layer of that choice and reads its rows. 0.3 s as a
        # rule; 1.27 s once out of ten runs, not explained (2026-12-29)
        until(lambda: not modules._follower._timer.isActive(), 20)  # the choice is followed once its layer is read
        with Held("a panel removed as EXPLORING takes the layer of a choice", MOST_EVER, listed):
            first = removed(layer, LONG, 10, leaving(10))
            until(lambda: dock.current_layer is layer, 10)
        check("EXPLORING is on the layer of that choice", dock.current_layer is layer, dock.current_layer)
        unfiltered(layer)
        picked(dock, explored)
        show(pid)
        settle(900)
        others = leaving(5)  # 96 000 places: a task reads them, not this thread as it does under ``long_reads.MOST_AT_ONCE``
        right, _longest = laid_out("a panel removed while it is read", lambda: removed(layer, LONG, 5, others),
                                   lambda: unfiltered(layer), short_removed, listed)
        right = right and first
    else:  # « Several » reads what the filter leaves on this thread: 48 000 rows, under ``long_reads.MOST_AT_ONCE``
        with Held(f"a panel removed while it is read{where}", MOST_HELD_TICKS, listed):
            right = removed(layer, LONG, 10, leaving(10))
    check("the other one shows what the filter leaves", right, figure(pid))

    unfiltered(layer)
    return modules, pid, show, short


class Panels:
    """The panels of the dock, by the titles of their widgets. ``short``: a layer read at once; ``few``: a handful of
    places, that count for nothing in what a panel crosses (``facets.MOST_TOGETHER``)."""

    def __init__(self, dock, short, few):
        self.dock, self.modules, self.sections, self.short, self.few = dock, dock._fm_modules, dock._fm_sections, short, few

    def made(self, title, *widgets):
        from filter_mate.core.modules import model
        made = self.modules.create(title, widget=widgets[0])
        for widget in widgets[1:]:
            self.modules.save_widget(made, widget)
        self.sections.open_section(model.section_key(made))
        self.modules.section_opened(model.section_key(made))
        return made

    def open(self, title):
        """A panel opened on ``few``, for widgets on a long layer to come in: the dock laid out again, 0.4 s as any
        panel is opened, is none of the reading."""
        made = self.made(title, dict(kind="stat", layer=self.few.id(), aggregate="count", title="Few"))
        settle(900)
        return made

    def add(self, module_id, *widgets):
        for widget in widgets:
            self.modules.save_widget(module_id, widget)

    def again(self, module_id, title):
        """That panel removed, and another one opened for the same widgets to come in: nothing that was read is kept."""
        self.modules.delete(module_id)
        settle(900)
        self.forget()
        return self.open(title)

    def forget(self):
        """What the panels read, and whether the numbers of FILTERING are said of what « Several » holds, is not known any
        more: a step done again reads it as the first time."""
        self.modules._facets.forget()
        self.dock._fm_native.counts._many = None

    def control(self, module_id, title):
        tab = self.modules.tab(module_id)
        return tab.control(next(row["id"] for row in tab.widgets() if row["title"] == title))

    def value(self, module_id, title):
        """The numbers a figure says: « 12 / 48 » is [12, 48]."""
        return [digits(part) for part in self.control(module_id, title).value.text().split("/")]

    def bars(self, module_id, title):
        return {bar.get("value"): bar.get("count") for bar in self.control(module_id, title).chart.bars or ()}

    def says(self, module_id):
        self.modules.refresh_status()
        return self.modules.tab(module_id)._status.text()

    def click(self, module_id, title, kind):
        chart = self.control(module_id, title).chart
        at = [bar.get("value") for bar in chart.bars].index(kind)
        QTest.mouseClick(chart, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                         chart.bar_rects()[at].center().toPoint())


def tally(key, keep=lambda number: True):
    """``{key(number): how many of the places keep(number)}``."""
    return dict(Counter(key(number) for number in range(1, REST + 1) if keep(number)))


def columns(panels, layer, what, key, **chart):
    """A chart of values the layer does not hold as they are, ``key(number)`` for a place: opened, filtered, clicked."""
    every, left, first = tally(key), tally(key, lambda number: number % 100 < 50), key(1)

    def shown():
        return {value: count for value, count in panels.bars(pid, "Values").items() if count}

    def opened():
        panels.add(pid, dict(kind="chart", layer=layer.id(), mode="categories", title="Values", **chart))
        return until(lambda: shown() == every, 20)

    def not_yet():
        nonlocal pid
        pid = panels.again(pid, what)

    def filtered():
        assert layer.setSubsetString('"stars" < 50')
        return until(lambda: shown() == left, 20)

    def whole():
        layer.setSubsetString("")
        until(lambda: shown() == every, 20)
        settle(900)
        panels.forget()

    def clicked():
        panels.click(pid, "Values", first)
        right = until(lambda: layer.selectedFeatureCount() == left[first], 20)
        settle(1000)
        return right

    def unselected():
        layer.removeSelection()
        settle(1500)
    pid = panels.open(what)
    right = played(f"{what}: a panel opened", opened, not_yet)
    check(f"{what}: it shows every place", right, shown())
    right = played(f"{what}: a filter set under it", filtered, whole)
    check(f"{what}: it shows what the filter leaves", right, shown())
    right = played(f"{what}: a click in its chart", clicked, unselected)
    check(f"{what}: its places are selected", right and all(
        key(layer.getFeature(place)["id"]) == first for place in layer.selectedFeatureIds()[:50]),
        (layer.selectedFeatureCount(), left[first]))
    return pid


def dropped(panels, layer, pid):
    """Neither the panel nor a filter, a selection is left for the scene that follows."""
    panels.modules.delete(pid)
    layer.removeSelection()
    layer.setSubsetString("")
    settle(1200)


def joined(panels, layer, what):
    for title, field, key in (("a joined field", "names_label", lambda number: TYPES[number % 4].upper()),
                              ("a field joined place by place", "grades_grade", lambda number: f"grade {number % 7}")):
        pid = columns(panels, layer, f"{title}{what}", key, field=field)
        dropped(panels, layer, pid)


def virtual(panels, layer, what):
    pid = columns(panels, layer, f"a virtual field{what}", lambda number: f"ends by {number % 5}", field="last")
    dropped(panels, layer, pid)


def expressions(panels, layer, what):
    project = QgsProject.instance()
    QgsExpressionContextUtils.setProjectVariable(project, "zone", "north")
    pid = columns(panels, layer, f"a variable of the project{what}", lambda number: f"{TYPES[number % 4]} north",
                  data_expression="\"type\" || ' ' || @zone")
    wanted = tally(lambda number: f"{TYPES[number % 4]} south")

    def changed():
        layer.removeSelection()
        QgsExpressionContextUtils.setProjectVariable(project, "zone", "south")

    def shown():
        layer.setSubsetString("")
        return until(lambda: panels.bars(pid, "Values") == wanted)

    def before():
        QgsExpressionContextUtils.setProjectVariable(project, "zone", "north")
        layer.setSubsetString('"stars" < 50')
        settle(2500)
        panels.click(pid, "Values", f"{TYPES[1]} north")
        until(layer.selectedFeatureCount, 20)
        settle(1000)
        panels.forget()
        changed()
    changed()
    right = played(f"a variable of the project{what}: it changed", shown, before)
    check(f"a variable of the project{what}: its new value is read", right, panels.bars(pid, "Values"))
    dropped(panels, layer, pid)
    pid = columns(panels, layer, f"an aggregate of the layer{what}", lambda number: f"{TYPES[number % 4]} 0",
                  data_expression="\"type\" || ' ' || to_string(minimum(\"stars\"))")
    dropped(panels, layer, pid)
    pid = columns(panels, layer, f"a label of the layer{what}", lambda number: TYPES[number % 4], field="type",
                  label_expression="represent_value(\"type\", 'type')")
    dropped(panels, layer, pid)


def chosen(panels, layer, what):
    """Two places out of three selected on the map: the figures of the selection."""
    pid = panels.made("Chosen", *(
        dict(layer=layer.id(), **widget) for widget in (
            dict(kind="stat", aggregate="sum", field="stars", title="Stars"),
            dict(kind="chart", field="type", mode="categories", title="Types"),
            dict(kind="stat", aggregate="mean", data_expression="\"stars\" * 2", title="Twice"),
            dict(kind="summary", field="stars", title="Summary"))))
    whole = sum(number % 100 for number in range(1, REST + 1))
    check(f"the selection{what}: its layer is read", until(lambda: panels.value(pid, "Stars") == [str(whole)]
                                                          and panels.control(pid, "Summary").reading),
          panels.value(pid, "Stars"))
    ids = [feature.id() for feature in layer.getFeatures() if feature["id"] % 3]
    stars = sum(number % 100 for number in range(1, REST + 1) if number % 3)
    types = tally(lambda number: TYPES[number % 4], lambda number: number % 3)

    def told():
        chart, summary = panels.control(pid, "Types").chart, panels.control(pid, "Summary")
        kinds = {bar["value"]: count for bar, count in zip(chart.bars or (), chart.selected or ())}
        return (panels.value(pid, "Stars") == [str(stars), str(whole)] and kinds == types
                and (summary.reading or {}).get("features") == len(ids)
                and summary.reading["statistics"]["sum"] == stars
                and len(panels.value(pid, "Twice")) == 2)

    def selected():
        layer.selectByIds(ids)
        found = until(told)
        settle(500)
        return found

    def unselected():
        layer.removeSelection()
        settle(2500)
    found = played(f"the selection{what}: two places out of three", selected, unselected)
    check(f"the selection{what}: its figures", found, (panels.value(pid, "Stars"), panels.value(pid, "Twice"),
                                                       panels.control(pid, "Types").chart.selected))
    dropped(panels, layer, pid)


def inside(panels, layer, what):
    """The features the map shows, counted and summed."""
    from filter_mate.adapters.agent.agent_widgets import canvas_extent
    canvas = qgis.utils.iface.mapCanvas()
    canvas.setExtent(QgsRectangle(649000, 6859000, 652000, 6862000))
    settle(300)
    pid = panels.made("Map", *(dict(layer=layer.id(), scope="extent", **widget) for widget in (
        dict(kind="stat", aggregate="count", title="Count"),
        dict(kind="stat", aggregate="sum", field="stars", title="Stars"))))
    check(f"the map{what}: every place is counted", until(lambda: panels.value(pid, "Count") == [str(REST)]),
          panels.value(pid, "Count"))
    part = QgsRectangle(650000.5, 6860000, 650400.5, 6860400)
    canvas.setExtent(part)
    box = canvas_extent(layer, canvas)
    kept = [number for number in range(1, REST + 1) if box.contains(QgsPointXY(650000 + number % 1000,
                                                                                6860000 + number // 1000))]
    wanted = [str(len(kept))], [str(sum(number % 100 for number in kept))]

    def moved():
        canvas.setExtent(part)
        right = until(lambda: (panels.value(pid, "Count"), panels.value(pid, "Stars")) == wanted)
        settle(500)
        return right

    def back():
        canvas.setExtent(QgsRectangle(649000, 6859000, 652000, 6862000))
        until(lambda: panels.value(pid, "Count") == [str(REST)])
        settle(1500)
    back()
    right = played(f"the map{what}: it moves", moved, back)
    check(f"the map{what}: the places it shows are counted", right and 0 < len(kept) < REST,
          (panels.value(pid, "Count"), panels.value(pid, "Stars"), wanted))
    dropped(panels, layer, pid)


def led(panels, explored):
    """A panel on a table, above FILTERING: the layer of the map linked to it is the one FILTERING filters. Together they
    are about as many as the panels cross (``facets.MOST_TOGETHER``)."""
    from filter_mate.core.modules import model
    dock, iface, project = panels.dock, qgis.utils.iface, QgsProject.instance()
    many, each = REST * 11 // 60, 4  # places, and visits of each
    layer = places("visited", "GPKG", ".gpkg", many)
    visits = written(table("visits", ("id:integer", "place:integer", "status:string(20)"),
                           ((number, (number - 1) // each + 1, "open" if number % each else "shut")
                            for number in range(1, many * each + 1))))
    project.addMapLayers([layer, visits])
    relation = QgsRelation()
    relation.setId("visits_of_places")
    relation.setName("visits of places")
    relation.setReferencedLayer(layer.id())
    relation.setReferencingLayer(visits.id())
    relation.addFieldPair("place", "id")
    assert relation.isValid(), relation.validationError()
    project.relationManager().addRelation(relation)
    settle(1500)
    picked(dock, explored, 900)
    iface.setActiveLayer(layer)

    def opened():
        panels.add(pid, dict(kind="chart", layer=visits.id(), field="status", mode="categories", title="Status"),
                   dict(kind="stat", layer=layer.id(), aggregate="count", title="Places"))
        dock._fm_modules._follower.leads(model.section_key(pid), visits.id())
        right = until(lambda: panels.bars(pid, "Status") == {"open": many * (each - 1), "shut": many}
                      and panels.value(pid, "Places") == [str(many)])
        settle(600)
        return right

    def not_yet():
        nonlocal pid
        pid = panels.again(pid, "Visits")

    def clicked():
        panels.click(pid, "Status", "open")
        right = until(lambda: layer.selectedFeatureCount() == many, 20)
        until(lambda: iface.activeLayer() is layer, 20)
        settle(1000)
        return right

    def unselected():
        visits.removeSelection()  # else its bar is still chosen: a click lets it go
        layer.removeSelection()
        settle(1500)
        iface.setActiveLayer(project.mapLayersByName("ticked_gpkg")[0])

    def chosen_as_it_is_read():
        until(lambda: False, .4)
        panels.click(pid, "Status", "shut")
        right = until(lambda: layer.selectedFeatureCount() == many - 60 and iface.activeLayer() is layer, 20)
        settle(1000)
        return right

    def read_again():
        iface.setActiveLayer(project.mapLayersByName("ticked_gpkg")[0])
        assert visits.setSubsetString('"place" > 60')

    def before():
        visits.setSubsetString("")
        unselected()
        clicked()
        panels.forget()
        read_again()
    pid = panels.open("Visits")
    right = played("a table: its panel opened", opened, not_yet)
    check("a table: its panel shows it", right, (panels.bars(pid, "Status"), panels.value(pid, "Places")))
    iface.setActiveLayer(project.mapLayersByName("ticked_gpkg")[0])
    right = played("a table: a click in its chart", clicked, unselected)
    check("a table: the places of its choice are selected", right, layer.selectedFeatureCount())
    check("a table: their layer is the active one", iface.activeLayer() is layer, iface.activeLayer())
    read_again()
    right = played("a table: a choice made while it is read", chosen_as_it_is_read, before)
    check("a table: the map follows that one", right, (layer.selectedFeatureCount(), iface.activeLayer()))
    panels.modules.delete(pid)
    project.removeMapLayers([layer.id(), visits.id()])
    settle(1200)


def beside(dock, layer, explored):
    """``layer`` came in the project: the dock registers it, takes it for its own and lists it, which is no reading of a
    panel. Then EXPLORING is back on ``explored``."""
    require(f"{layer.name()} is registered", until(lambda: layer.id() in dock.PROJECT_LAYERS and idle()))
    settle(2500)
    picked(dock, explored)
    require(f"EXPLORING is on another layer than {layer.name()}", dock.current_layer is explored, dock.current_layer)


def served(panels, explored):
    """A GeoJSON filtered as the project opens: QGIS goes through all of it to count what its filter keeps. Then a panel that
    filters it by itself, while EXPLORING is on it: « Several » holds what its chart chooses, « One » offers these."""
    project, name = QgsProject.instance(), "a GeoJSON opened with a filter"
    # Else the dock takes the layer that comes for its own. The layers to filter are listed by then: later, that list would
    # count the one that comes, on this thread
    picked(panels.dock, explored, 2500)
    layer = places("carried", "GeoJSON", ".geojson", REST)
    assert layer.setSubsetString("\"type\" = 'bar'")
    layer = QgsVectorLayer(layer.source(), "carried", "ogr")  # not counted yet
    assert layer.isValid() and layer.subsetString()
    began = time.monotonic()
    layer.extent()  # read once from end to end by QGIS too, for Processing: the settings of a task of FilterMate ask it
    note(f"METRIC {name}: its extent read by QGIS in {time.monotonic() - began:.2f} s")
    with Held(f"{name}: it comes in the project", MOST_HELD_REST):
        project.addMapLayer(layer)
        until(lambda: layer.id() in panels.dock.PROJECT_LAYERS, 1.5)  # then the dock lists it (``beside``)
    beside(panels.dock, layer, explored)
    pid = panels.open("Carried")
    with Held(f"{name}: a panel opened", MOST_HELD_REST):
        panels.add(pid, dict(kind="stat", layer=layer.id(), aggregate="count", title="Count"),
                   dict(kind="chart", layer=layer.id(), field="stars", mode="histogram", title="Stars"))
        right = until(lambda: panels.value(pid, "Count") == [str(REST // 4)])
        settle(2500)
    check(f"{name}: it shows what the filter keeps", right, panels.value(pid, "Count"))
    criteria, counted = panels.modules._view.criteria, []
    with Held(f"{name}: the band says it", MOST_HELD_REST):
        right = until(lambda: counted.append([
            tuple(map(digits, said[2:4])) for said in criteria.counted([layer])]) or counted[-1] == [
                (str(REST // 4), str(REST))])
    check(f"{name}: as many as the file", right, counted[-1])
    assert layer.setSubsetString("\"type\" <> 'bar'")
    with Held(f"{name}: another filter", MOST_HELD_REST):
        right = until(lambda: panels.value(pid, "Count") == [str(REST * 3 // 4)])
        settle(2500)
    check(f"{name}: it shows what that one keeps", right, panels.value(pid, "Count"))
    panels.modules.delete(pid)
    # Its own panel filters it: what that panel shows is read without this filter, in the file opened a second time
    assert layer.setSubsetString("")
    names = project.mapLayersByName("names")[0]
    joined_to(layer, names, "type", "type")
    picked(panels.dock, layer, 2500)
    require(f"{name}: EXPLORING is on it", panels.dock.current_layer is layer, panels.dock.current_layer)
    pid = panels.open("Labels")

    def labels():
        return {value: count for value, count in panels.bars(pid, "Labels").items() if count}
    with Held(f"{name}: a panel opened on a joined field", MOST_HELD_REST):
        panels.add(pid, dict(kind="chart", layer=layer.id(), field="type", mode="categories", title="Types"),
                   dict(kind="chart", layer=layer.id(), field="names_label", mode="categories", title="Labels"))
        right = until(lambda: labels() == {kind.upper(): REST // 4 for kind in TYPES})
        settle(2500)
    check(f"{name}: a joined field is shown", right, labels())
    panels.click(pid, "Types", "cafe")
    until(lambda: labels() == {"CAFE": REST // 4})
    settle(1500)
    from filter_mate.adapters.backends import source_refusal
    opens, opened = source_refusal.unfiltered_copy, []
    source_refusal.unfiltered_copy = lambda *given: opened.append(1) or opens(*given)
    panels.modules.act(pid, "filter")
    check(f"{name}: its panel filters it", until(lambda: idle() and layer.featureCount() == REST // 4),
          (layer.subsetString(), layer.featureCount()))
    settle(2500)
    with Held(f"{name}: another choice in the panel that filters it, with a joined field", MOST_HELD_REST):
        panels.click(pid, "Types", "museum")
        right = until(lambda: labels() == {"MUSEUM": REST // 4})
        settle(2500)
    check(f"{name}: it shows what that choice leaves", right, labels())
    before = len(opened)
    check(f"{name}: the file is opened a second time for it", before)
    with Held(f"{name}: clicks one after the other", MOST_HELD_REST):
        began = time.monotonic()
        for kind in ("bar", "atm", "cafe", "museum", "bar"):
            panels.click(pid, "Types", kind)
            until(lambda: False, .15)
        right = until(lambda: labels() == {"BAR": REST // 4}, 30)
        took = time.monotonic() - began
        settle(2500)
    source_refusal.unfiltered_copy = opens
    note(f"METRIC {name}: clicks one after the other: the last one shown after {took:.2f} s, {len(opened) - before} openings"
         f" after the {before} of before")
    # None when what the choice before had opened serves again
    check(f"{name}: clicks one after the other: it is opened once more at most, for the last of them",
          len(opened) - before <= 1, len(opened) - before)
    check(f"{name}: it shows what the last click leaves", right, labels())
    check(f"{name}: and nothing is read any more", until(idle, 5), [
        task.description() for task in QgsApplication.taskManager().activeTasks()])
    panels.modules.delete(pid)
    project.removeMapLayer(layer)
    settle(1200)


def listed(panels, layer, what):
    """EXPLORING in « Several » on the layer of the panel: the places chosen in a chart are ticked there."""
    dock, name = panels.dock, f"a layer that EXPLORING lists{what}"
    choice, listed = dock._fm_native.choice, dock.checkableComboBoxFeaturesListPickerWidget_exploring_multiple_selection
    if "exploring" in dock._fm_sections._pages:
        dock._fm_sections.open_section("exploring")
        settle(900)

    def several(source):
        picked(dock, source)
        QTest.mouseClick(choice.segments(choice.current()).button("multiple_selection"), Qt.MouseButton.LeftButton)
        settle(1200)
        require(f"{name}: in « Several »", dock.current_layer is source
                and dock.current_exploring_groupbox == "multiple_selection", dock.current_exploring_groupbox)

    def widgets(source):
        return (dict(kind="stat", layer=source.id(), aggregate="count", title="Count"),
                dict(kind="chart", layer=source.id(), field="type", mode="categories", title="Types"))

    def removed():
        panels.modules.delete(pid)
        settle(2500)
        return True

    def plain():
        nonlocal pid
        pid = panels.made("Plain", *widgets(panels.short))
        settle(900)
        panels.click(pid, "Types", "cafe")
        settle(1500)
    several(panels.short)
    plain()
    _right, short = laid_out(f"{name}: a panel removed, a short layer in its place", removed, plain)
    panels.short.removeSelection()
    several(layer)

    def opened():
        panels.add(pid, *widgets(layer))
        right = until(lambda: panels.value(pid, "Count") == [str(REST)] and sum(panels.bars(pid, "Types").values()) == REST)
        settle(600)
        return right

    def not_yet():
        nonlocal pid
        pid = panels.again(pid, "Listed")
    pid = panels.open("Listed")
    right = played(f"{name}: a panel opened", opened, not_yet)
    check(f"{name}: it shows every place", right, (panels.value(pid, "Count"), panels.bars(pid, "Types")))
    each, rows = REST // 4, listed.list_widgets[layer.id()]

    def ticks(kind):
        """The places of ``kind``, and no other, are selected on the map and ticked in the list. Not asked of it while it
        reads them: it would read them at once."""
        if layer.selectedFeatureCount() != each or listed.awaitsRows() or getattr(rows, "_following", None):
            return False
        chosen, at = listed.getCheckedFeatureIds(), TYPES.index(kind)
        return len(chosen) == each and all(number % 4 == at for number in chosen)

    def told(step):
        """What the list shows and says, to compare it with what it did before 2026-12-28."""
        shown = [(item.text(), item.data(3), item.checkState() == Qt.CheckState.Checked, item.data(9).color().name())
                 for item in map(rows.item, range(rows.count()))]
        ticked = [row for row in shown if row[2]]
        parts = dict(rows=len(shown), first=[row[0] for row in shown[:3]], last=shown[-1][0], ticked=len(ticked),
                     said=listed.items_le.text(), one=dock.mFeaturePickerWidget_exploring_single_selection.filterExpression())
        note(f"METRIC {name}: {step}: {parts}"[:700] + "; " + " ".join(hashlib.sha1(repr(of).encode()).hexdigest()[:10] for of in (
            shown, sorted(ticked), [tuple(row[:2]) for row in listed.checkedItems()],
            sorted(map(tuple, listed.currentSelectedFeatures())), dict(parts, one=len(parts["one"])))))

    def clicked(kind):
        panels.click(pid, "Types", kind)
        right = until(lambda: ticks(kind), 30)
        settle(1500)
        return right

    def unselected():
        layer.removeSelection()
        settle(2500)
    for step, kind, before in (("a click in its chart", "cafe", unselected),
                               ("a click on another bar", "museum", lambda: clicked("cafe"))):
        right = played(f"{name}: {step}", lambda: clicked(kind), before)
        check(f"{name}: {step}: its places are ticked", right and ticks(kind),
              (layer.selectedFeatureCount(), listed.awaitsRows(), len(listed.getCheckedFeatureIds())))
        told(step)
        features, _expression = dock.get_current_features()
        check(f"{name}: {step}: and what Filter starts from",
              {feature.id() for feature in features} == set(layer.selectedFeatureIds()), len(features))

    def none():
        panels.click(pid, "Types", "museum")
        right = until(lambda: not layer.selectedFeatureCount(), 30)
        settle(1500)
        return right
    right = played(f"{name}: clicked again", none, lambda: clicked("museum"))
    check(f"{name}: clicked again: none is selected", right, layer.selectedFeatureCount())
    told("clicked again")
    clicked("cafe")

    def filtered(subset, left):
        assert layer.setSubsetString(subset)
        right = until(lambda: panels.value(pid, "Count")[-1].endswith(str(left)), 20)  # « 39,000 of 150,000 »
        settle(2500)
        return right

    def before(subset=""):
        layer.setSubsetString("")
        unselected()
        clicked("cafe")
        if subset:
            filtered(subset, REST // 2)
        panels.forget()
    kept = '"stars" < 50'
    for step, subset, left, back in (
            ("a filter set while its places are ticked", kept, REST // 2, before),
            ("that filter taken away", "", REST, lambda: before(kept))):
        right = played(f"{name}: {step}", lambda: filtered(subset, left), back)
        check(f"{name}: {step}: it shows what is left", right, panels.value(pid, "Count"))
        note(f"METRIC {name}: {step}: {len(listed.getCheckedFeatureIds())} ticked, {listed.items_le.text()[:80]}")
    clicked("bar")

    def there():
        nonlocal pid
        layer.removeSelection()
        pid = panels.open("Listed")
        opened()
        clicked("bar")
    laid_out(f"{name}: its panel removed", removed, there, short)
    layer.removeSelection()
    picked(dock, panels.short, 1200)


def nowhere(panels, layer, what):
    """A virtual field summed over the part of the map: where no place is, the task reads that part twice."""
    canvas, name = qgis.utils.iface.mapCanvas(), f"a virtual field over the map{what}"
    here, elsewhere = QgsRectangle(649000, 6859000, 652000, 6862000), QgsRectangle(100000, 6100000, 101000, 6101000)
    layer.addExpressionField('"stars" * 2', QgsField("twice", QVariant.Int))
    canvas.setExtent(here)
    settle(300)
    pid = panels.made("Nowhere", *(dict(layer=layer.id(), scope="extent", kind="stat", **widget) for widget in (
        dict(aggregate="count", title="Count"), dict(aggregate="sum", field="twice", title="Twice"))))
    whole = [str(2 * sum(number % 100 for number in range(1, REST + 1)))]
    check(f"{name}: it is read", until(lambda: panels.value(pid, "Twice") == whole), panels.value(pid, "Twice"))

    def moved():
        canvas.setExtent(elsewhere)
        right = until(lambda: panels.value(pid, "Count") == ["0"], 20)
        settle(800)
        return right

    def back():
        canvas.setExtent(here)
        return until(lambda: panels.value(pid, "Twice") == whole)
    for turn in range(3):
        right = played(f"{name}: it moves where no place is, {turn}", moved, back)
        check(f"{name}: none is counted, {turn}", right and panels.value(pid, "Twice") != whole,
              (panels.value(pid, "Count"), panels.value(pid, "Twice")))
        check(f"{name}: and back, {turn}", back(), panels.value(pid, "Twice"))
    dropped(panels, layer, pid)
    layer.removeExpressionField(layer.fields().lookupField("twice"))
    settle(600)


def together(panels):
    """Two layers of one GeoPackage. A task opens the file for the virtual field of the one as the other is given its first
    filter: QGIS may give it nothing, and the task reads again."""
    from filter_mate.adapters.modules import facets, long_reads
    from filter_mate.ui.controllers import widgets_driver
    project, path, wrong, again = QgsProject.instance(), WORK / "together.gpkg", [], []
    opens, read_in = threading.Event(), long_reads.read_in

    def read(task, request, gather, file=None, *more, **options):
        if file is not None:
            long_reads._let_go(file)  # QGIS kept nothing of it open, as a minute after it last read it
        opens.set()
        return read_in(task, request, gather, file, *more, **options)

    class Asked(tuple):
        """The seconds a task waits before each time it reads the file: told from the second on."""

        def __iter__(self):
            for turn, seconds in enumerate(super().__iter__()):
                if turn:
                    again.append(turn)
                yield seconds
    waited, long_reads.ASKED_AGAIN = long_reads.ASKED_AGAIN, Asked(long_reads.ASKED_AGAIN)
    facets.read_in = widgets_driver.read_in = read
    for name in ("read", "beside"):
        options = QgsVectorFileWriter.SaveVectorOptions()
        options.driverName, options.layerName, options.fileEncoding = "GPKG", name, "UTF-8"
        action = QgsVectorFileWriter.ActionOnExistingFile
        options.actionOnExistingFile = action.CreateOrOverwriteLayer if path.exists() else action.CreateOrOverwriteFile
        result = QgsVectorFileWriter.writeAsVectorFormatV3(places(name, None, count=REST), str(path),
                                                           project.transformContext(), options)
        assert result[0] == QgsVectorFileWriter.WriterError.NoError, result
    every, turn = tally(lambda number: f"ends by {number % 5}"), 0
    while turn < TIMES or not again and turn < 5 * TIMES:  # one time out of five
        layer, beside = (QgsVectorLayer(f"{path}|layername={name}", name, "ogr") for name in ("read", "beside"))
        layer.addExpressionField("'ends by ' || (\"id\" % 5)", QgsField("last", QVariant.String))
        project.addMapLayers([layer, beside])
        settle(900)
        pid = panels.open("Together")
        opens.clear()
        panels.add(pid, dict(kind="chart", layer=layer.id(), field="last", mode="categories", title="Values"))
        asked = time.monotonic()
        while not opens.is_set() and time.monotonic() - asked < 20:
            QCoreApplication.processEvents()
        time.sleep(.001 * (turn % 10))  # the task opens the file meanwhile
        assert beside.setSubsetString('"stars" < 50')
        if not until(lambda: panels.bars(pid, "Values") == every, 20):
            wrong.append((turn, panels.bars(pid, "Values")))
        panels.modules.delete(pid)
        project.removeMapLayers([layer.id(), beside.id()])
        del layer, beside
        settle(900)
        turn += 1
    long_reads.ASKED_AGAIN, facets.read_in, widgets_driver.read_in = waited, read_in, read_in
    note(f"METRIC a virtual field, as another layer of its file is given its first filter: read again {len(again)} times"
         f" out of {turn}")
    check(f"a virtual field, as another layer of its file is given its first filter, {turn} times", not wrong, wrong[:3])
    check("the file gave a task nothing, and was read again", again)


def saved(panels, explored, driver, provider):
    """Two layers of one database. The one is read a part at a time, for a joined field, as an edit of the other is saved:
    the reading lets go of the file, the edit is saved, and the reading starts again. QGIS writes in a GeoPackage beside
    whoever reads it (WAL); not in a SpatiaLite one."""
    from filter_mate.adapters.qgis.async_query import SlicedRead
    project, path, name = QgsProject.instance(), WORK / f"saved.{driver.lower()}", f"an edit saved beside, {driver}"
    options = QgsVectorFileWriter.SaveVectorOptions()
    options.driverName, options.fileEncoding = driver, "UTF-8"
    options.datasourceOptions = ["SPATIALITE=YES"] if provider == "spatialite" else []
    for layer_name, count in (("read", REST), ("beside", 100)):
        options.layerName = layer_name
        result = QgsVectorFileWriter.writeAsVectorFormatV3(places(layer_name, None, count=count), str(path),
                                                           project.transformContext(), options)
        assert result[0] == QgsVectorFileWriter.WriterError.NoError, result
        options.actionOnExistingFile = QgsVectorFileWriter.ActionOnExistingFile.CreateOrOverwriteLayer

    def opened(layer_name):  # once both are written: QGIS loses the fields of a layer whose file it adds a table to
        uri = QgsDataSourceUri()
        uri.setDatabase(str(path))
        uri.setDataSource("", layer_name, "geometry", "", "ogc_fid")
        return QgsVectorLayer(uri.uri() if provider == "spatialite" else f"{path}|layername={layer_name}", layer_name, provider)
    read, other = opened("read"), opened("beside")
    require(f"{name}: two layers of it", read.isValid() and other.isValid() and other.featureCount() == 100)
    project.addMapLayers([read, other])
    joined_to(read, project.mapLayersByName("names")[0], "type", "type")
    beside(panels.dock, read, explored)
    began, start = [], SlicedRead.start
    SlicedRead.start = lambda self: began.append(self) or start(self)
    pid, stars = panels.open("Saved"), other.fields().lookupField("stars")
    panels.add(pid, dict(kind="chart", layer=read.id(), field="names_label", mode="categories", title="Labels"))

    def labels():
        return {value: count for value, count in panels.bars(pid, "Labels").items() if count}

    def under_way():
        return bool(began) and began[-1]._steps is not None
    wrong, longest, again = [], 0.0, 0
    for turn in range(TIMES):
        kept = 50 + turn  # another filter: it is read again, too long to be at once
        wanted = {kind.upper(): count for kind, count in tally(
            lambda number: TYPES[number % 4], lambda number: number % 100 < kept).items()}
        for saves in (False, True):  # the edits begun as it is read, then saved as it is
            del began[:]
            assert read.setSubsetString(f'"stars" < {kept}' + " AND 1 = 1" * saves)
            if not until(under_way, 20):
                wrong.append((turn, saves, "not read a part at a time"))
            until(lambda: False, .01 * turn)
            reading, before = under_way(), time.monotonic()
            if saves:
                done = other.commitChanges()
            else:
                done = other.startEditing() and other.changeAttributeValue(turn + 1, stars, 500 + turn)
            longest = max(longest, time.monotonic() - before)
            if not done:
                wrong.append((turn, saves, other.commitErrors()))
                other.rollBack()
            if not until(lambda: labels() == wanted, 20):
                wrong.append((turn, saves, labels()))
            again += reading and len(began) > 1
    SlicedRead.start = start
    note(f"METRIC {name}: {longest:.2f} s at most, a reading under way started again {again} times out of {2 * TIMES}")
    check(f"{name}: it is saved, and what is read is right, {TIMES} times", not wrong, wrong[:3])
    there = QgsVectorLayer(other.source(), "", provider)
    kept = {feature["stars"] for feature in there.getFeatures('"stars" >= 500')}
    check(f"{name}: the file holds them all", kept == set(range(500, 500 + TIMES)), sorted(kept))
    check(f"{name}: without waiting", longest < 1, longest)
    check(f"{name}: the reading started again", again > 0, again)
    panels.modules.delete(pid)
    del began[:]
    project.removeMapLayers([read.id(), other.id()])
    settle(900)


def meanwhile(panels, layer):
    """« Several » shows a virtual field; Filter is clicked as a task reads the places selected: this thread reads them."""
    dock, name = panels.dock, "« Several » on a virtual field"
    listed = dock.checkableComboBoxFeaturesListPickerWidget_exploring_multiple_selection
    choice, awaited, total = dock._fm_native.choice, 0, layer.featureCount()
    layer.addExpressionField("'Place no ' || \"id\"", QgsField("said", QVariant.String))
    if "exploring" in dock._fm_sections._pages:
        dock._fm_sections.open_section("exploring")
        settle(900)
    picked(dock, layer)
    QTest.mouseClick(choice.segments(choice.current()).button("multiple_selection"), Qt.MouseButton.LeftButton)
    settle(1200)
    dock.mFieldExpressionWidget_exploring_multiple_selection.setField("said")
    settle(2500)
    dock._fm_native.filtering.choose_way("replace")
    for turn in range(TIMES):
        kind = TYPES[turn % 4]
        wanted = {feature.id() for feature in layer.getFeatures(f"\"type\" = '{kind}'")}
        layer.selectByIds(list(wanted))
        until(lambda: False, .01 * turn)
        awaited += listed.awaitsTicks()
        QTest.mouseClick(dock.pushButton_action_filter, Qt.MouseButton.LeftButton)
        settle(500)
        until(idle, 60)
        settle(900)
        left = {feature.id() for feature in layer.getFeatures()}
        check(f"{name}: Filter clicked as they are read leaves the {kind}, {turn}", left == wanted, (len(left), len(wanted)))
        layer.setSubsetString("")
        layer.removeSelection()
        settle(1200)
    note(f"METRIC {name}: Filter was clicked as they were awaited {awaited} times out of {TIMES}")
    check(f"{name}: Filter was clicked as a task read them", awaited > 0, awaited)
    layer.removeExpressionField(layer.fields().lookupField("said"))
    check(f"{name}: every place is back", layer.featureCount() == total, layer.featureCount())
    settle(900)


def hidden(panels, layer, what):
    """More places selected on the map than the list reads at once, and a filter that hides them: EXPLORING goes by those
    QGIS still gives, as it does of a few. None of them in memory; every one of a file, that OGR finds by its id whatever
    the filter (``whole_layer.among``). Those the filter shows are ticked in « Several », and they alone: Filter starts from
    the ticked rows."""
    dock, name = panels.dock, f"a large selection that the filter hides{what}"
    choice, picker = dock._fm_native.choice, dock.mFeaturePickerWidget_exploring_single_selection
    listed = dock.checkableComboBoxFeaturesListPickerWidget_exploring_multiple_selection
    if "exploring" in dock._fm_sections._pages:
        dock._fm_sections.open_section("exploring")
        settle(900)
    picked(dock, layer)
    require(f"{name}: EXPLORING is on its layer", dock.current_layer is layer, dock.current_layer)
    cafes = [feature.id() for feature in layer.getFeatures("\"type\" = 'cafe'")][:6000]
    bars, last = [feature.id() for feature in layer.getFeatures("\"type\" = 'bar'")][5:7], []
    for step, ids, group in (("all of it", cafes, "single_selection"), ("all but one", cafes + bars[:1], "single_selection"),
                             ("all but two", cafes + bars, "multiple_selection")):
        def one():
            layer.setSubsetString("")
            layer.removeSelection()
            QTest.mouseClick(choice.segments(choice.current()).button("single_selection"), Qt.MouseButton.LeftButton)
            settle(900)
            assert layer.setSubsetString("\"type\" = 'bar'")
            settle(900)
            until(lambda: picker.feature().isValid(), 5)  # else « One » has not read its list: it shows nothing yet

        def selected():
            layer.selectByIds(ids)
            settle(2500)

        def back():  # after the step before this one: the cards are laid out again, 0.1 s, or not, by what they last showed
            one()
            layer.selectByIds(last)
            settle(2500)
            one()
        one()
        before = picker.feature().id()
        if layer.providerType() == "ogr":
            played(f"{name}: {step}", selected, back)
        else:  # the long list of « Several », filtered anew, is read there on this thread
            with Held(f"{name}: {step}", MOST_HELD_TICKS, listed):
                selected()
        given = len(layer.selectedFeatures())
        if layer.providerType() == "ogr":
            check(f"{name}: {step}: OGR gives them all the same", given == len(ids), (given, len(ids)))
            group = "multiple_selection"
        else:
            check(f"{name}: {step}: none of them is given", given == len(ids) - len(cafes), (given, len(ids)))
        check(f"{name}: {step}: « One » or « Several »", dock.current_exploring_groupbox == group,
              dock.current_exploring_groupbox)
        if group == "single_selection":
            wanted = before if ids is cafes else bars[0]
            check(f"{name}: {step}: what « One » shows", picker.feature().id() == wanted, (picker.feature().id(), wanted))
        else:
            until(lambda: not listed.awaitsRows(), 20)
            rows = [row[1] for row in listed.checkedItems()]
            check(f"{name}: {step}: those it shows are ticked, no other", sorted(rows) == sorted(ids[len(cafes):]),
                  (len(rows), rows[:5]))
        last = ids
    layer.setSubsetString("")
    layer.removeSelection()
    settle(1200)


def excluded(panels):
    """Two places of a long GeoJSON, chosen on the map in « Several »: « Exclude » hides them, and they stay the choice, no
    longer ticked. Then the filter goes, or another one shows them: a task reads whether it does, and they are ticked and
    selected on the map again after it. The map was looked at before, and stayed bare (2026-12-30)."""
    dock, name, project = panels.dock, "two places « Exclude » hid", QgsProject.instance()
    listed, choice = dock.checkableComboBoxFeaturesListPickerWidget_exploring_multiple_selection, dock._fm_native.choice
    layer = places("excluded", "GeoJSON", ".geojson", REST)
    project.addMapLayer(layer)
    beside(dock, layer, panels.short)
    if "exploring" in dock._fm_sections._pages:
        dock._fm_sections.open_section("exploring")
        settle(900)
    picked(dock, layer, 2500)
    QTest.mouseClick(choice.segments(choice.current()).button("multiple_selection"), Qt.MouseButton.LeftButton)
    settle(2500)
    dock._fm_native.choose_here()  # a panel had the map since
    require(f"{name}: in « Several »", dock.current_layer is layer
            and dock.current_exploring_groupbox == "multiple_selection", dock.current_exploring_groupbox)
    ids = sorted(feature.id() for feature in layer.getFeatures('"id" IN (7, 11)'))
    for step, subset in (("the filter goes", ""), ("another filter shows them", '"id" < 200000')):
        layer.selectByIds(ids)
        check(f"{name}: {step}: they are ticked", until(lambda: len(listed.getCheckedFeatureIds()) == 2, 20),
              listed.getCheckedFeatureIds())
        settle(2500)
        dock._fm_native.filtering.choose_way("exclude")
        with Held(f"{name}: {step}: « Exclude », then Filter", None, listed):
            QTest.mouseClick(dock.pushButton_action_filter, Qt.MouseButton.LeftButton)
            settle(500)
            until(idle, 100)
            until(lambda: listed.hidesChoice(), 30)
            settle(4000)
        check(f"{name}: {step}: they are hidden, and still the choice", layer.featureCount() == REST - 2
              and listed.hidesChoice() and not listed.checkedItems(), (layer.featureCount(), layer.subsetString()))
        with Held(f"{name}: {step}", None, listed):
            assert layer.setSubsetString(subset)
            right = until(lambda: idle() and len(listed.checkedItems()) == 2 and layer.selectedFeatureCount(), 20)
            settle(2500)
        check(f"{name}: {step}: they are ticked again", len(listed.checkedItems()) == 2, listed.checkedItems())
        check(f"{name}: {step}: and selected on the map again", right and sorted(layer.selectedFeatureIds()) == ids,
              layer.selectedFeatureIds())
        layer.setSubsetString("")
        layer.removeSelection()
        settle(2500)
    dock._fm_native.filtering.choose_way("replace")
    picked(dock, panels.short, 900)
    project.removeMapLayer(layer)
    settle(1200)


def cleared_as_it_is_read(dock):
    """The project cleared at another moment of the reading each time. Before QGIS 4.3 it is read in the thread of a task,
    as the task begins to read a virtual field; a joined field is read on this thread, a part at a time."""
    project, longest = QgsProject.instance(), Counter()
    path = places("emptied", "GPKG", ".gpkg", REST).source()
    for what, field in (("a virtual field, in a task", "last"), ("a joined field, a part at a time", "names_label")):
        for turn in range(TIMES):
            project.clear()
            project.setCrs(QgsCoordinateReferenceSystem("EPSG:2154"))
            layer, few = QgsVectorLayer(path, "emptied", "ogr"), places("few", None, count=4)
            names = table("names", ("type:string(20)", "label:string(20)"), [(kind, kind.upper()) for kind in TYPES])
            project.addMapLayers([few, layer, names])
            joined_to(layer, names, "type", "type")
            layer.addExpressionField("'ends by ' || (\"id\" % 5)", QgsField("last", QVariant.String))
            settle(1500)
            panels = Panels(dock, few, few)
            pid = panels.open("Cleared")
            panels.add(pid, dict(kind="chart", layer=layer.id(), field=field, mode="categories", title="Values"))
            until(lambda: False, .02 * turn)
            assert layer.setSubsetString('"stars" < 50')
            until(lambda: False, .02 * turn)
            began = time.monotonic()
            project.clear()
            longest[what] = max(longest[what], time.monotonic() - began)
            del layer, names, few, panels
            settle(900)
        note(f"METRIC {what}: a project cleared in {longest[what]:.2f} s at most, {TIMES} times")
        check(f"{what}: the project is not waited for", longest[what] < 3.5, longest[what])
        check(f"{what}: no task reads what is gone", until(idle, 10), [
            task.description() for task in QgsApplication.taskManager().activeTasks()])


def edited(panels, layer, what):
    """A layer edited every half second, sooner than it is read: the panel shows a figure of a moment ago, and says
    that it reads; once nothing is edited any more, that of now."""
    pid = panels.made("Edited", dict(kind="stat", layer=layer.id(), aggregate="sum", field="stars", title="Stars"),
                      dict(kind="chart", layer=layer.id(), field="stars", mode="histogram", title="Classes"))
    whole = sum(number % 100 for number in range(1, REST + 1))
    until(lambda: panels.value(pid, "Stars") == [str(whole)])
    assert layer.startEditing()
    settle(900)
    index, seen, made, said = layer.fields().lookupField("stars"), [], [0], []
    ids = [feature.id() for feature in layer.getFeatures('"id" <= 400 and "stars" < 90')]
    timer = QTimer()

    def edit():
        made[0] += 1
        layer.changeAttributeValue(ids[made[0]], index, layer.getFeature(ids[made[0]])["stars"] + 1)
    timer.timeout.connect(edit)
    timer.start(500)
    with Held(f"a layer edited{what}: read meanwhile", MOST_HELD_REST):
        def look():
            now = panels.value(pid, "Stars")[0]
            if not seen or seen[-1] != now:
                seen.append(now)
            said.append(panels.says(pid))
        until(look, 9)
        timer.stop()
        right = until(lambda: panels.value(pid, "Stars") == [str(whole + made[0])], 20)
    figures = [int(value) for value in seen]
    check(f"a layer edited{what}: its figure follows, a little late", len(set(figures)) > 2
          and figures == sorted(figures) and whole <= figures[0] and figures[-1] <= whole + made[0], (whole, seen))
    check(f"a layer edited{what}: the panel says that it reads", "Loading values…" in said, set(said))
    check(f"a layer edited{what}: the figure of now in the end", right and made[0] > 10,
          (panels.value(pid, "Stars"), whole + made[0], made[0]))
    check(f"a layer edited{what}: and nothing is said any more", until(lambda: "Loading" not in panels.says(pid), 5),
          panels.says(pid))
    layer.rollBack()
    settle(600)
    dropped(panels, layer, pid)


def filtered_file(dock, modules, explored):
    """A GeoJSON filtered as the project opens: counted without its filter for the band, not on this thread."""
    from filter_mate.ui.controllers.panel_criteria import PanelCriteria
    project, read_on, copied = QgsProject.instance(), [], PanelCriteria._copied
    PanelCriteria._copied = staticmethod(lambda file: (read_on.append(threading.current_thread()), copied(file))[1])
    served = places("served", "GeoJSON", ".geojson")
    assert served.setSubsetString("\"type\" = 'bar'")
    project.addMapLayer(served)
    beside(dock, served, explored)
    criteria, counted = PanelCriteria(modules), []

    def said(kept):
        """The band has its numbers: none until a task counted what its filter keeps."""
        counted.append([tuple(map(digits, told[2:4])) for told in criteria.counted([served])])
        return counted[-1] == [(str(kept), str(LONG))]
    with Held("a GeoJSON filtered when the project opens, counted without its filter"):
        right = until(lambda: said(LONG // 4))
    check("the total of the file is said", right, counted[-1])
    check("the file is read without its filter in a task", read_on and threading.main_thread() not in read_on, read_on)
    opened = len(read_on)
    assert served.setSubsetString("\"stars\" < 10")
    check("and once, whatever filters its layer", until(lambda: said(LONG // 10)) and len(read_on) == opened,
          (counted[-1], opened, len(read_on)))
    project.removeMapLayer(served)
    settle(1500)


def cleared(layer, pid, show):
    with Held("a project cleared while a layer is read", None):  # the dock is laid out again
        show(pid)
        assert layer.setSubsetString("\"stars\" < 20")
        until(lambda: False, .4)
        QgsProject.instance().clear()
        settle(1500)
    check("no task reads a layer that is gone", not [
        task for task in QgsApplication.taskManager().tasks()
        if task.description() == "Loading values…" and task.isActive()])


def several(dock, layer, kept):
    """Every place of ``layer``, of ``MANY``, ticked in « Several », then one of them no longer; Filter, which leaves
    those (``kept``) or refuses so many; many of them selected on the map."""
    choice, name = dock._fm_native.choice, layer.name()
    listed = dock.checkableComboBoxFeaturesListPickerWidget_exploring_multiple_selection
    if "exploring" in dock._fm_sections._pages:
        dock._fm_sections.open_section("exploring")
        settle(900)
    picked(dock, layer)
    require(f"{name} is the source", dock.current_layer is layer, dock.current_layer)
    QTest.mouseClick(choice.segments(choice.current()).button("multiple_selection"), Qt.MouseButton.LeftButton)
    settle(1200)
    dock._fm_native.choose_here()  # as a click in its list, not by ``select_all``: a panel had the map since ``rest``
    layer.removeSelection()
    settle(600)
    with Held(f"{name}: every place ticked", MOST_HELD_TICKS, listed):
        listed.select_all("Select All")
        settle(1500)
    check(f"{name}: all of them are chosen", len(listed.getCheckedFeatureIds()) == layer.featureCount() == MANY,
          (len(listed.getCheckedFeatureIds()), layer.featureCount()))
    check(f"{name}: and selected on the map", layer.selectedFeatureCount() == MANY, layer.selectedFeatureCount())
    first = listed.getCheckedFeatureIds()[0]
    with Held(f"{name}: one of them no longer", MOST_HELD_TICKS, listed):
        check(f"{name}: its row is there", listed.uncheck_feature(first))
        settle(1500)
    check(f"{name}: the others are selected on the map", layer.selectedFeatureCount() == MANY - 1
          and first not in {feature["id"] for feature in layer.selectedFeatures()},
          (first, layer.selectedFeatureCount()))
    dock._fm_native.filtering.choose_way("replace")
    with Held(f"{name}: Filter from them", MOST_HELD_TICKS, listed):
        QTest.mouseClick(dock.pushButton_action_filter, Qt.MouseButton.LeftButton)
        settle(500)
        until(idle, 200)
        settle(1500)
    said = " / ".join(item.text() for item in qgis.utils.iface.messageBar().items())
    note(f"METRIC {name}: Filter left {layer.featureCount()} places, by {len(layer.subsetString())} characters"
         f" ({layer.subsetString()[:80]}); said: {said}")
    if kept:
        check(f"{name}: Filter leaves the places ticked", layer.featureCount() == MANY - 1
              and first not in {feature["id"] for feature in layer.getFeatures()}, layer.featureCount())
        check(f"{name}: which stay ticked", len(listed.getCheckedFeatureIds()) == MANY - 1,
              len(listed.getCheckedFeatureIds()))
    else:
        check(f"{name}: Filter says that they are too many", "more than the 5,000" in said
              and not layer.subsetString(), said)
    qgis.utils.iface.messageBar().clearWidgets()
    layer.setSubsetString("")
    settle(1500)
    with Held(f"{name}: no place ticked", MOST_HELD_TICKS, listed):
        listed.deselect_all("De-select All")
        settle(1500)
    check(f"{name}: nothing is selected on the map", not layer.selectedFeatureCount(), layer.selectedFeatureCount())
    some = [feature.id() for feature in layer.getFeatures() if feature["id"] % 3]
    with Held(f"{name}: two thirds of them selected on the map", MOST_HELD_TICKS, listed):
        layer.selectByIds(some)
        settle(2500)
    check(f"{name}: they are ticked in the list", len(listed.getCheckedFeatureIds()) == len(some),
          (len(listed.getCheckedFeatureIds()), len(some)))
    layer.removeSelection()
    settle(900)


def joined_to(layer, other, mine, theirs):
    join = QgsVectorLayerJoinInfo()
    join.setJoinLayer(other)
    join.setJoinFieldName(theirs)
    join.setTargetFieldName(mine)
    join.setPrefix(f"{other.name()}_")
    join.setUsingMemoryCache(True)
    assert layer.addJoin(join)


def linked(layer, names, grades):
    """``layer`` with fields joined from a short table and from one as long as it, and a virtual field."""
    joined_to(layer, names, "type", "type")
    joined_to(layer, grades, "id", "place")
    layer.addExpressionField("'ends by ' || (\"id\" % 5)", QgsField("last", QVariant.String))


def rest_layers(project):
    """The layers of ``rest``: the same places in a GeoPackage and in memory, the tables joined to them."""
    filed, memory = places("filed", "GPKG", ".gpkg", REST), places("held", None, count=REST)
    names = table("names", ("type:string(20)", "label:string(20)"), [(kind, kind.upper()) for kind in TYPES])
    grades = written(table("grades", ("place:integer", "grade:string(20)"),
                           ((number, f"grade {number % 7}") for number in range(1, REST + 1))))
    few = places("few", None, count=4)
    project.addMapLayers([filed, memory, names, grades, few])
    return filed, memory, names, grades, few


def rest(dock, explored, layers):
    """What the panels still read on the thread of the interface before 2026-12-28, a scene each."""
    filed, memory, names, grades, few = layers
    panels = Panels(dock, explored, few)
    qgis.utils.iface.mapCanvas().freeze(True)
    picked(dock, explored)

    def plays(name):
        return f"rest {name}".startswith(ONLY)
    for layer, what in ((filed, ""), (memory, ", in memory")):
        if plays("chosen"):
            chosen(panels, layer, what)
        if plays("inside"):
            inside(panels, layer, what)
        if plays("edited"):
            edited(panels, layer, what)
        if plays("listed"):
            listed(panels, layer, what)
        if any(map(plays, ("joined", "virtual", "expressions", "listed", "nowhere"))):
            linked(layer, names, grades)
            list(layer.getFeatures("\"id\" = 1"))  # as the map is drawn: QGIS reads the tables joined, once
            settle(900)
        for name, scene in (("joined", joined), ("virtual", virtual), ("expressions", expressions)):
            if plays(name):
                scene(panels, layer, what)
        if plays("listed"):
            listed(panels, layer, f"{what}, with joined fields")
        if plays("nowhere"):
            nowhere(panels, layer, what)
    if plays("hidden"):
        for layer, what in ((filed, ""), (memory, ", in memory")):
            hidden(panels, layer, what)
    if plays("meanwhile"):
        meanwhile(panels, explored)
    if plays("together"):
        together(panels)
    if plays("saved"):
        for driver, provider in (("GPKG", "ogr"), ("SQLite", "spatialite")):
            saved(panels, explored, driver, provider)
    if plays("led"):
        led(panels, explored)
    if plays("served"):
        served(panels, explored)
    if plays("excluded"):
        excluded(panels)
    if ONLY and plays("cleared"):  # last: nothing is left of the project
        cleared_as_it_is_read(dock)


def main():
    global SLOWER
    require("disposable QGIS profile", Path(QgsApplication.qgisSettingsDirPath()).is_relative_to(WORK))
    SLOWER = slowness()
    settings = QSettings()
    settings.setValue("FilterMate/discord_welcome_dismissed", True)
    settings.setValue("FilterMate/whats_new_seen", 99)
    settings.setValue("FilterMate/agent/starter_sources_offered", "1")
    profile_config = Path(QgsApplication.qgisSettingsDirPath()) / "FilterMate" / "config.json"
    profile_config.parent.mkdir(parents=True, exist_ok=True)
    config = json.loads((SOURCE / "filter_mate/config/config.default.json").read_text(encoding="utf-8"))
    config["APP"]["OPTIONS"]["AGENT"]["enabled"]["value"] = False
    profile_config.write_text(json.dumps(config), encoding="utf-8")
    sys.path.insert(0, str(SOURCE))
    qgis.utils.plugin_paths.insert(0, str(SOURCE))
    qgis.utils.showException = exception
    sys.excepthook = exception
    project = QgsProject.instance()
    project.setCrs(QgsCoordinateReferenceSystem("EPSG:2154"))
    layer = places("places", "GPKG", ".gpkg", 1000 if ONLY.startswith("rest") else LONG)
    ticked = [places("ticked_gpkg", "GPKG", ".gpkg", MANY), places("ticked_shp", "ESRI Shapefile", ".shp", MANY),
              places("ticked_memory", None, count=MANY)]
    project.addMapLayers([layer, *ticked])
    others = rest_layers(project) if "rest".startswith(ONLY[:4]) else ()
    qgis.utils.updateAvailablePlugins()
    require("complete plugin loads", qgis.utils.loadPlugin("filter_mate") and qgis.utils.startPlugin("filter_mate"))
    plugin = qgis.utils.plugins["filter_mate"]
    plugin.run()
    require("complete dock initializes", until(lambda: plugin.app is not None and plugin.app.dockwidget is not None
                                                 and plugin.app.dockwidget.widgets_initialized and idle()))
    settle(2500)
    dock = plugin.app.dockwidget
    if others:
        rest(dock, ticked[0], others)
        if ONLY:
            ended()
            return
    modules, pid, _show, short = steps(dock, layer, ticked[0])
    filtered_file(dock, modules, ticked[0])
    modules.delete(pid)
    for one in ticked:
        several(dock, one, kept=one is ticked[0])
    modules, pid, show, _short = steps(dock, layer, layer, short)
    cleared(layer, pid, show)
    cleared_as_it_is_read(dock)
    ended()


def ended():
    note(f"METRIC {len(AGAIN)} steps done again, of {MOST_AGAIN} at most: {'; '.join(AGAIN) or 'none'}")
    check("no exception", not ERRORS, ERRORS[:2])


def run():
    try:
        main()
    except Exception:
        exception(*sys.exc_info())
        check("recipe completed", False, ERRORS[-1])
    save_report()
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(0 if RESULTS and all(item["passed"] for item in RESULTS) and not ERRORS else 1)


def watchdog():
    check("watchdog", False, "The recipe exceeded twenty-five minutes")
    os._exit(2)


QTimer.singleShot(25 * 60 * 1000, watchdog)
QTimer.singleShot(0, run)

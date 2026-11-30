"""The agent's persistent network mark, static at rest and animated for visible work or dictation."""
from qgis.PyQt.QtCore import QByteArray, QCoreApplication, QEvent, Qt
from qgis.PyQt.QtGui import QPainter
from qgis.PyQt.QtWidgets import QStyle, QStyleOptionFocusRect, QToolButton

from ..styles.mockup_design import AGENT_ACTIVITY_STYLES, STATIC_AGENT_PHASES, agent_activity_svg, tokens

PHASE_LABELS = {
    'idle': 'Ready for a message', 'complete': 'Finished — ready for a message',
    'thinking': 'Thinking', 'reading': 'Reading data', 'working': 'Working',
    'fetching': 'Fetching data', 'responding': 'Writing the response',
    'waiting': 'Waiting', 'retry': 'Retrying', 'stopping': 'Stopped or stopping',
    'drafting': 'You are writing a message', 'queued': 'Messages are queued',
    'error': 'The request needs your attention', 'searching': 'Searching for data',
    'processing': 'Processing data', 'editing': 'Editing a layer', 'exporting': 'Exporting files',
    'designing': 'Designing the map', 'navigating': 'Navigating in QGIS',
    'confirming': 'Waiting for your confirmation', 'listening': 'Recording your voice',
    'transcribing': 'Transcribing your recording',
}


class AgentActivityIcon(QToolButton):
    """Own a renderer per indicator; replacing its document stops animation on Qt 5 as well as Qt 6."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName('widget_agent_activity')
        self.setFixedSize(32, 32)
        # The mark of what the agent does, and a click on it proposes actions (5.1.4: a menu of its own, which the panel
        # fills when it opens). The menu of the agent is the button "\u22ef" under the line, not this one.
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)  # by the keyboard; a click does not take the focus from the line
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAutoRaise(True)
        # What a click says it costs, asked when the tooltip shows or the mark takes the focus (the panel reads the project
        # for it): empty when a click only opens its menu.
        self.hint_provider = lambda: ""
        self.setAccessibleName(QCoreApplication.translate('AgentPanel', 'Agent activity: suggested actions'))
        self._working = False
        self._phase = 'idle'
        self._interaction = ''
        self._speed = 1.0  # the pace of the animation: the reasoning effort of the request under way
        self._dark = False
        self._hovered = False
        self._document_state = None
        try:
            from qgis.PyQt.QtSvg import QSvgRenderer
        except ImportError:
            self._renderer = None  # QtSvg is optional, as for the other icons of the panel.
            self.setIcon(self.style().standardIcon(QStyle.StandardPixmap.SP_TitleBarMenuButton))
        else:
            self._renderer = QSvgRenderer(self)
            self._renderer.setFramesPerSecond(20)
            self._renderer.repaintNeeded.connect(self.update)
        self._sync_animation()

    def set_working(self, working):
        if working and not self._working:
            self._phase = 'thinking'
        elif not working and self._working:
            self._phase = 'complete'
        self._working = bool(working)
        self._sync_animation()

    @property
    def phase(self):
        return self._phase

    @property
    def speed(self):
        return self._speed

    def set_speed(self, speed, sync=True):
        """The animation runs ``speed`` times as fast (1.0: as always). Only the durations change, never the repaints.
        ``sync`` False: the caller draws next (a change of state of its own), no second reload."""
        speed = float(speed) if speed and speed > 0 else 1.0
        if speed != self._speed:
            self._speed = speed
            if sync:
                self._sync_animation()

    def set_phase(self, phase):
        self._phase = phase if phase in AGENT_ACTIVITY_STYLES else 'thinking'
        self._sync_animation()

    @property
    def display_phase(self):
        return self._phase if self._working else self._interaction or self._phase

    def set_interaction(self, interaction):
        self._interaction = interaction if interaction in ('drafting', 'queued', 'confirming', 'listening', 'transcribing') else ''
        self._sync_animation()

    def refresh_look(self, dark):
        self._dark = bool(dark)
        self._sync_animation()

    def _sync_animation(self):
        phase = self.display_phase
        label = QCoreApplication.translate('AgentActivity', PHASE_LABELS[phase])
        self.setToolTip(label + '\n' + self.accessibleName())
        self.setAccessibleDescription(label)
        if self._renderer is None:
            return
        active = self._working or self._interaction in ('listening', 'transcribing')
        animated = active and self.isVisible() and phase not in STATIC_AGENT_PHASES
        state = (self._dark, animated, phase, self._hovered, self._speed if animated else 1.0)  # static: no pace
        if state == self._document_state:
            return
        self._document_state = state
        self._renderer.load(QByteArray(agent_activity_svg(tokens(self._dark)['fm_icon'], state[1], phase,
                                                        hovered=self._hovered, speed=state[4]).encode('utf-8')))
        self.update()

    def _hint(self):
        try:
            return str(self.hint_provider() or "")
        except Exception:  # a hint is never worth a failed tooltip
            return ""

    def event(self, event):
        if event.type() == QEvent.Type.ToolTip:
            hint = self._hint()
            label = QCoreApplication.translate('AgentActivity', PHASE_LABELS[self.display_phase])
            self.setToolTip(label + '\n' + self.accessibleName() + (('\n' + hint) if hint else ''))
        return super().event(event)

    def focusInEvent(self, event):  # noqa: N802 - Qt virtual
        super().focusInEvent(event)
        hint = self._hint()
        if hint:  # a screen reader hears what a click does and costs
            self.setAccessibleDescription(QCoreApplication.translate('AgentActivity', PHASE_LABELS[self.display_phase])
                                          + '. ' + hint)

    def enterEvent(self, event):  # noqa: N802 - Qt virtual
        super().enterEvent(event)
        self._hovered = True
        self._sync_animation()

    def leaveEvent(self, event):  # noqa: N802 - Qt virtual
        super().leaveEvent(event)
        self._hovered = False
        self._sync_animation()

    def showEvent(self, event):  # noqa: N802 - Qt virtual
        super().showEvent(event)
        self._sync_animation()

    def hideEvent(self, event):  # noqa: N802 - Qt virtual
        super().hideEvent(event)
        self._hovered = False
        self._sync_animation()

    def paintEvent(self, event):  # noqa: N802 - Qt virtual
        if self._renderer is None:
            super().paintEvent(event)
            return
        painter = QPainter(self)
        self._renderer.render(painter)
        if self.hasFocus():
            focus = QStyleOptionFocusRect()
            focus.initFrom(self)
            focus.rect = self.rect().adjusted(1, 1, -1, -1)
            self.style().drawPrimitive(QStyle.PrimitiveElement.PE_FrameFocusRect, focus, painter, self)
        painter.end()

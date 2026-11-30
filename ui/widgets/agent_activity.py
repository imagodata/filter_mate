"""The agent's persistent network mark, static at rest and animated for visible work or dictation.

The network, the center disk and its phase mark come from a static SVG document. The moving parts (the points in
orbit and the breathing ring) are painted over it from a motion that never restarts: a change of phase, of pace, of
theme or of hover carries on from the current angle and breath, and every speed, color and size eases toward the
new one, so the mark speeds up, slows down and changes smoothly.
"""
import math

from qgis.PyQt.QtCore import QByteArray, QCoreApplication, QElapsedTimer, QEvent, QPointF, QRectF, Qt, QTimer
from qgis.PyQt.QtGui import QColor, QImage, QPainter, QPen
from qgis.PyQt.QtWidgets import QStyle, QStyleOptionFocusRect, QToolButton

from ..styles.mockup_design import (
    AGENT_ACTIVITY_STYLES, AGENT_ORBIT_RADIUS, AGENT_ORBIT_SLOTS, AGENT_PULSE_RADIUS, AGENT_PULSE_SCALES,
    STATIC_AGENT_PHASES, agent_activity_center_svg, agent_activity_motion, agent_activity_svg, tokens,
)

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


def phase_label(phase):
    """What the mark says the agent does in ``phase``, translated."""
    return QCoreApplication.translate('AgentActivity', PHASE_LABELS.get(phase, PHASE_LABELS['thinking']))


FRAME_MS = 16  # about 60 frames a second while something moves; no timer at all once the mark is still
SPIN_EASE = 0.4  # seconds: the time constant of a change of pace (start, stop, effort, direction)
LOOK_EASE = 0.18  # seconds: the time constant of the colors, sizes and appearances of the moving parts
CROSSFADE = 0.22  # seconds: the static picture of the old phase fades into the new one
HOVER_SCALE = 1.6  # the center disk and its phase mark grow this much under the pointer
HOVER_EASE = 0.07  # seconds: the time constant of that growth, quick but never a jump


def _ease(value, target, dt, constant):
    """Exponential approach of ``target``: smooth, never overshoots, and independent of the frame rate."""
    return target + (value - target) * math.exp(-dt / constant)


def _rgb(color):
    color = QColor(color)
    return [color.redF(), color.greenF(), color.blueF()]


class ActivityMotion:
    """The state of the moving parts, advanced by elapsed time, so it is tested without painting.

    ``angle`` (degrees) and ``breath`` (fraction of the ring's cycle) only ever advance: they are what makes a change
    seamless. Every other value eases toward the target of the current phase.
    """

    EPSILON = 0.002

    def __init__(self):
        self.angle = 0.0
        self.breath = 0.0
        self.spin = 0.0  # degrees per second, now
        self.pulse = 0.0  # breaths per second, now
        self.ring = 0.0  # opacity factor of the ring, 0..1
        self.radius = 0.0  # of the points
        self.slots = [{'alpha': 0.0, 'rgb': _rgb(color)} for _angle, color in AGENT_ORBIT_SLOTS]
        self.accent = None
        self._target = {'spin': 0.0, 'pulse': 0.0, 'ring': 0.0, 'radius': 0.0,
                        'slots': [(0.0, None)] * len(AGENT_ORBIT_SLOTS), 'accent': None}

    def aim(self, phase, animated, speed, theme_color):
        """Set where the motion goes: the pace of ``phase`` if ``animated``, a smooth stop otherwise."""
        motion = agent_activity_motion(phase, speed)
        accent = _rgb(motion['accent'] or theme_color)
        if self.accent is None:
            self.accent = list(accent)
        breathing = animated and motion['pulse'] > 0
        self._target = {
            'spin': motion['spin'] if animated else 0.0,
            # A ring that goes away keeps breathing while it fades: the breath does not freeze half way.
            'pulse': motion['pulse'] if breathing else self.pulse,
            'ring': 1.0 if breathing else 0.0,
            'radius': motion['radius'] or self.radius,
            'slots': [(1.0, _rgb(color)) if color else (0.0, None) for color in motion['points']],
            'accent': accent,
        }
        if self.radius == 0.0:
            self.radius = self._target['radius']

    def step(self, dt):
        """Advance by ``dt`` seconds; the angle and the breath move at the mean of the old and new speeds."""
        target = self._target
        spin = _ease(self.spin, target['spin'], dt, SPIN_EASE)
        pulse = _ease(self.pulse, target['pulse'], dt, SPIN_EASE)
        self.angle = (self.angle + (self.spin + spin) / 2.0 * dt) % 360.0
        self.breath = (self.breath + (self.pulse + pulse) / 2.0 * dt) % 1.0
        self.spin, self.pulse = spin, pulse
        self.ring = _ease(self.ring, target['ring'], dt, LOOK_EASE)
        self.radius = _ease(self.radius, target['radius'], dt, LOOK_EASE)
        self.accent = [_ease(a, b, dt, LOOK_EASE) for a, b in zip(self.accent, target['accent'])]
        for slot, (alpha, rgb) in zip(self.slots, target['slots']):
            slot['alpha'] = _ease(slot['alpha'], alpha, dt, LOOK_EASE)
            if rgb is not None:  # a point that leaves keeps its color while it fades
                slot['rgb'] = [_ease(a, b, dt, LOOK_EASE) for a, b in zip(slot['rgb'], rgb)]

    @property
    def settled(self):
        """Nothing visible moves or changes any more: the frames may stop."""
        target = self._target
        if target['spin'] or target['ring'] or self.ring > self.EPSILON:
            return False
        if any(abs(slot['alpha'] - alpha) > self.EPSILON for slot, (alpha, _rgb) in zip(self.slots, target['slots'])):
            return False
        points = any(alpha for alpha, _rgb in target['slots'])
        if points and (abs(self.spin) > 1.0 or abs(self.radius - target['radius']) > self.EPSILON):
            return False  # still points still slowing down; hidden ones may stop at once
        return all(abs(a - b) < self.EPSILON for a, b in zip(self.accent, target['accent']))

    def settle(self):
        """Snap to the target once it is reached, so a still picture is the same every time."""
        target = self._target
        self.spin = self.pulse = self.ring = 0.0
        self.radius = target['radius']
        if target['accent'] is not None:
            self.accent = list(target['accent'])
        for slot, (alpha, rgb) in zip(self.slots, target['slots']):
            slot['alpha'] = alpha
            if rgb is not None:
                slot['rgb'] = list(rgb)

    def ring_scale(self):
        low, high = AGENT_PULSE_SCALES
        return low + (high - low) * (1.0 - math.cos(2.0 * math.pi * self.breath)) / 2.0

    def points(self):
        """(x, y, radius, rgb, alpha) of each visible point, on the 24-unit grid."""
        for (start, _color), slot in zip(AGENT_ORBIT_SLOTS, self.slots):
            if slot['alpha'] <= self.EPSILON:
                continue
            theta = math.radians(self.angle + start)
            yield (12.0 + AGENT_ORBIT_RADIUS * math.cos(theta), 12.0 + AGENT_ORBIT_RADIUS * math.sin(theta),
                   self.radius * (0.6 + 0.4 * slot['alpha']), slot['rgb'], slot['alpha'])


class AgentActivityIcon(QToolButton):
    """Own a renderer per indicator for the still mark, and paint the motion over it."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName('widget_agent_activity')
        self.setFixedSize(32, 32)
        # The mark of what the agent does, and a click on it proposes actions (5.1.4: a menu of its own, which the panel
        # fills when it opens). The menu of the agent is the button "⋯" under the line, not this one.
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
        self._document_state = None  # (theme, phase) of the center drawn by ``_renderer``
        self._document_bytes = b''
        self._network_state = None  # the theme of the network drawn by ``_network``
        self._hover = 0.0  # 0 at rest, 1 under the pointer: eased, it scales the center
        self._animated = False
        self._paused = False  # the frames stopped in a minimised window; the next paint starts them again
        self.motion = ActivityMotion()
        self._previous = None  # the renderer of the picture fading out while ``_fade`` goes from 0 to 1
        self._fade = 1.0
        self._clock = QElapsedTimer()
        self._timer = QTimer(self)
        self._timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._timer.setInterval(FRAME_MS)
        self._timer.timeout.connect(self._tick)
        try:
            from qgis.PyQt.QtSvg import QSvgRenderer
        except ImportError:
            self._renderer = None  # QtSvg is optional, as for the other icons of the panel.
            self.setIcon(self.style().standardIcon(QStyle.StandardPixmap.SP_TitleBarMenuButton))
        else:
            self._renderer = QSvgRenderer(self)  # the center disk and its phase mark, which grow under the pointer
            self._network = QSvgRenderer(self)  # the network around it, the same in every phase
        self._sync_animation()
        self.motion.settle()  # the first picture is still: nothing to ease from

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

    @property
    def animated(self):
        """The mark is meant to move: visible work or dictation, in a phase that moves."""
        return self._animated

    @property
    def moving(self):
        """Frames are being painted: the mark moves, or it is still easing into its new state."""
        return self._timer.isActive()

    def phase_color(self):
        """The color of the phase shown, '' for a phase drawn in the color of the theme."""
        return agent_activity_motion(self.display_phase)['accent'] or ''

    def set_speed(self, speed, sync=True):
        """The animation runs ``speed`` times as fast (1.0: as always), reached by a smooth speed-up or slow-down.
        ``sync`` False: the caller changes its state next, which aims the motion."""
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
        self._animated = active and self._on_screen() and phase not in STATIC_AGENT_PHASES
        color = tokens(self._dark)['fm_icon']
        self.motion.aim(phase, self._animated, self._speed, color)
        if self._network_state != self._dark:
            self._network_state = self._dark
            self._network.load(QByteArray(agent_activity_svg(color, False, phase, orbit_points=False,
                                                             center=False).encode('utf-8')))
        state = (self._dark, phase)
        if state != self._document_state:
            if self._document_state is not None and self.isVisible():
                # The old picture fades out under the new one instead of a cut.
                previous = type(self._renderer)(self)
                previous.load(QByteArray(self._document_bytes))
                if self._previous is not None:
                    self._previous.deleteLater()
                self._previous, self._fade = previous, 0.0
            self._document_state = state
            self._document_bytes = agent_activity_center_svg(color, phase).encode('utf-8')
            self._renderer.load(QByteArray(self._document_bytes))
        self._run()
        self.update()

    def _on_screen(self) -> bool:
        """Shown, in a window that is not minimised: ``isVisible`` stays true there, and the mark painted its sixty
        frames a second for nobody (audit of 2026-11-30)."""
        try:
            return self.isVisible() and not self.window().isMinimized()
        except RuntimeError:  # the window is going away
            return False

    def _run(self):
        """Paint frames while something moves; none while hidden (the motion waits where it was)."""
        if not self.isVisible():
            self._timer.stop()
            self._end_fade()
            self._hover = 1.0 if self._hovered else 0.0
            return
        if not self._timer.isActive():
            self._clock.start()
            self._timer.start()

    def _end_fade(self):
        if self._previous is not None:
            self._previous.deleteLater()
            self._previous = None
        self._fade = 1.0

    def _tick(self):
        if not self._on_screen():  # minimised meanwhile: wait for the paint that follows the window coming back
            self._timer.stop()
            self._paused = True
            return
        dt = min(self._clock.restart() / 1000.0, 0.1)  # a stalled event loop does not make the points jump
        self.motion.step(dt)
        hover = 1.0 if self._hovered else 0.0
        self._hover = hover if abs(self._hover - hover) < 0.002 else _ease(self._hover, hover, dt, HOVER_EASE)
        if self._previous is not None:
            self._fade = min(1.0, self._fade + dt / CROSSFADE)
            if self._fade >= 1.0:
                self._end_fade()
        if not self._animated and self._previous is None and self._hover == hover and self.motion.settled:
            self.motion.settle()
            self._timer.stop()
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
        if self._paused:  # the window is back: go on from where the motion waited
            self._paused = False
            self._sync_animation()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        self._network.render(painter)
        self._paint_ring(painter)
        painter.save()
        scale = 1.0 + (HOVER_SCALE - 1.0) * self._hover
        painter.translate(self.width() / 2.0, self.height() / 2.0)
        painter.scale(scale, scale)
        painter.translate(-self.width() / 2.0, -self.height() / 2.0)
        if self._previous is not None:
            painter.drawImage(0, 0, self._crossfade())
        else:
            self._renderer.render(painter)
        painter.restore()
        self._paint_points(painter)
        if self.hasFocus():
            focus = QStyleOptionFocusRect()
            focus.initFrom(self)
            focus.rect = self.rect().adjusted(1, 1, -1, -1)
            self.style().drawPrimitive(QStyle.PrimitiveElement.PE_FrameFocusRect, focus, painter, self)
        painter.end()

    def _crossfade(self):
        """The old and new still pictures mixed pixel by pixel: two half-transparent layers would let the network
        show through the center disk half way."""
        ratio = self.devicePixelRatioF()
        image = QImage(round(self.width() * ratio), round(self.height() * ratio),
                       QImage.Format.Format_ARGB32_Premultiplied)
        image.setDevicePixelRatio(ratio)
        image.fill(Qt.GlobalColor.transparent)
        painter = QPainter(image)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setOpacity(1.0 - self._fade)
        self._previous.render(painter, QRectF(0, 0, self.width(), self.height()))
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Plus)
        painter.setOpacity(self._fade)
        self._renderer.render(painter, QRectF(0, 0, self.width(), self.height()))
        painter.end()
        return image

    def _paint_ring(self, painter):
        """The breathing ring, under the center that may grow over it, on the 24-unit grid of the document."""
        motion = self.motion
        if motion.ring <= ActivityMotion.EPSILON:
            return
        painter.save()
        painter.scale(self.width() / 24.0, self.height() / 24.0)
        pen = QPen(QColor.fromRgbF(*motion.accent, 0.5 * motion.ring))
        pen.setWidthF(0.7)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        radius = AGENT_PULSE_RADIUS * motion.ring_scale()
        painter.drawEllipse(QPointF(12.0, 12.0), radius, radius)
        painter.restore()

    def _paint_points(self, painter):
        """The points in orbit, over everything else."""
        motion = self.motion
        painter.save()
        painter.scale(self.width() / 24.0, self.height() / 24.0)
        painter.setPen(Qt.PenStyle.NoPen)
        for x, y, radius, rgb, alpha in motion.points():
            painter.setBrush(QColor.fromRgbF(*rgb, alpha))
            painter.drawEllipse(QPointF(x, y), radius, radius)
        painter.restore()

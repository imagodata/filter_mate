# The grammar of the AGENT thread

For whoever writes the next card. A tool panel in QGIS, not a web page: quiet, dense, readable at 380 px, in both
themes. The code is `ui/widgets/thread_style.py` (pure functions on the theme tokens; tested for contrast); a card asks
it for its look and writes no color, size or gap of its own.

## 1. Anatomy of a card

Top to bottom, each part optional except the title:

1. **Kind**: a small bold label that says what the card is (*Permission*, *Suggestions*). 11 px, muted (accent on a card that holds the turn).
2. **Title**: what the card is about, in a sentence. 12 px, bold.
3. **Body**: the details, the layers it touches, the choices. 12 px, text color.
4. **Consequence**: what happens next or how far it goes (*Undoable*, *Nothing changes until you click one.*, the scope of "for this conversation"). 11 px, muted. Never inside the body.
5. **Actions**: one row of buttons, left aligned, in the order refuse, neutral, primary only where the card already reads so (permission); otherwise primary first.

## 2. Three levels, one error

| Level | Means | Frame | Example |
| --- | --- | --- | --- |
| `HOLD` | the turn waits for an answer | accent border, raised (list color) | permission, question |
| `DONE` | a change was made, it can be undone | quiet grey frame | change card, chart |
| `OFFER` | optional, not yet part of the conversation | dashed border, no fill | suggestions, starter sources, a note to keep |
| `ERROR` | a request failed | danger color blended into the list color | provider error |

A user must tell the level at a glance without reading: accent solid = answer me; grey solid = it happened; dashed = if you want. Do not give an offer the accent border.

Which level a card takes is the card's *role*, not its class: `SettingsCard` is `HOLD` when the agent asks for a change of the settings (the turn waits) and `OFFER` when the panel offers sources to start with (`offer=True`); `MemoryCard` is an offer; `QuestionCard` holds; `ChartCard` is `DONE`.

## 3. Roles of a button

| Role | Looks | Use |
| --- | --- | --- |
| `PRIMARY` | accent fill, `fm_accent_text` text | the one action the card is about (Yes, Apply). One per card. |
| `NEUTRAL` | outline, text color | another action (a suggestion, Send it again) |
| `REFUSE` | outline, muted text | no, not now, cancel |
| `LINK` | flat, accent text, underline on hover | a small action on a line (Undo, Compare, Open the settings, PNG) |

A role keeps its look in every card. Never put white on `fm_accent`: it is light blue in the dark theme (use `fm_accent_text`).
Keep objectNames (`pushButton_agent_…`) and accessible names: a button that says only "Undo" says which card (`Undo: <title>`).

The text of the conversation itself (the bubble of the user, the answer) is 13 px (`FONT_CONVERSATION`); everything a card or a line says is 12 px (title, body, button) or 11 px (kind, consequence, hint, foot line). The line at the foot of the thread says only what serves (how long the request took, what Enter does), the detail goes in its tooltip.

## 4. Spacing

Only the scale of the dock (`SPACING` of `ui/styles/mockup_design.py`, via `thread_style.GAP / INSET / BLOCK`):
frame to content `INSET` (8), between widgets of a card `GAP` (6), between two lines of the thread `BLOCK` (8), the lines of one text block 2 px. Frames and buttons have a radius of 6. A hidden button leaves no gap: put actions in a layout of their own.

## 5. Colors

Only the tokens of the theme (and `thread_style.edge` for a line that must keep 3:1) (`palette[...]`, passed to `restyle(palette, dark)`); derived colors by `thread_style.mix`. No hex in a card. Every item restyles on a theme change (`_Item.look`): a color set once at construction goes stale when the user switches theme. `tests/unit/ui/widgets/test_agent_widgets_qt.py::TestGrammar` checks the contrast (4.5:1 for small text) of every pair, both themes.

The accent may be the system's (setting *Accent color of the conversation*): `AgentPanel._tokens()` gives the thread the
tokens with `fm_accent`, `fm_accent_text`, `fm_active` and `fm_active_border` derived from any color so that the contrasts
above hold (`ui/styles/accent_color.py`). So a card never assumes the accent is blue or light/dark: text on an accent
fill is `fm_accent_text`, never white.

## 6. Behaviour of the thread

- A card that holds the turn is brought into view (`_append(reveal=True)`) until the user scrolls.
- What arrives does not move a reader who went up. A strip of proposals arrives folded when the thread is too short (`PROPOSALS_MIN_VIEW`) to hold it beside the end of the answer.
- An offer folds when the next request starts; the user can hide it with one click (✕). It is never re-offered in the conversation.
- Everything is keyboard reachable (Tab / Space); the kind and the dismiss button carry accessible names; a mark (✓ ✗ ↶) is not the only carrier of the state (color is never alone); a button whose text may be elided (`ElidedButton`) carries its whole text as its accessible name.
- Text from the model or the data is escaped (`_plain_label`); long words get `breakable`.

## 7. Checklist for a new card

Level? Kind label? One primary at most? Consequence line? Colors from `thread_style`? `restyle` on theme change? Accessible names? Does it fit 380 px in French? Pictures: `tests/qgis_headless/capture_agent_thread.py` (add a scene).

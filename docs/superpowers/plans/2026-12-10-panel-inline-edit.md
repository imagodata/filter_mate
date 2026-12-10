# Panel editing in place (PR 4)

Binding design: `docs/superpowers/specs/2026-12-07-panel-spatial-filtering-design.md`, sections 4, 5 and delivery 4.
Base: main `f2a8ea7f5` (PR 3 complete, #846). Worktree: `.claude/worktrees/codex-panel-inline-edit`.

## Constraints

- Reuse `WidgetEditor(embedded=True)` and the existing model, row creation and layout session. No second form or filter engine.
- Settings change only in the session of the host showing the row, including custom rows moved into FILTERING.
- Every known widget shows its form in place during editing. No separate widget window, no Save button per widget.
- Valid changes join the session history. Discard restores its baseline; Done flushes pending valid changes and always ends the session.
- An incomplete form never overwrites a valid widget. Done explains when incomplete settings were not saved; Discard/project changes stop pending callbacks.
- A refused project write keeps valid typed settings in memory for Retry; Retry opens the host's session and refuses to replace newer settings or write into another project.
- Preserve the form and focus across its own saved refreshes. External Undo/Redo rebuilds forms from restored settings.
- Add offers all five existing kinds, uses the dock's current layer by default, and stays in the panel. Incomplete new widgets stay local drafts.
- Row header: existing drag handle, metadata menu (title, show title, icon), remove. At use time: native key/control geometry, locked spatial summary, collapsible named groups.
- Panel options retain title, icon, rows/groups and top/bottom. Automatic application belongs to delivery 5; layer selectors and option widgets belong to PR 4 bis.
- Qt5/Qt6 and QGIS 3.22–4.x; all new visible strings in the 34 catalogs. Never change the shared checkout.

## Implementation and verification

1. Add regression tests for embedded forms, editing host, persistent input/focus, valid saves, Done/Discard, Undo/Redo, project changes and incomplete drafts.
2. Coordinate embedded forms through ModulesController; park/reattach them when ModuleTab replaces a row. Reuse save_widget's domain/choice preservation.
3. Offer the five kinds in place with a current-layer default; wire session boundaries and project writes to pending edits.
4. Put metadata in the row menu, keep remove/drag visible in editing, and align row/group geometry with native constants. Reuse existing panel options.
5. Test targeted UI/session behavior, then core/adapters/UI/remaining unit/top-level suites separately (one pytest at a time).
6. Exercise real editing, Done/Discard, moved rows, narrow docks and groups in a dedicated QGIS bench on 3.22, LTR and latest, one container at a time after checking available memory and running containers.
7. Compile translations, validate the archive including flake8, review the final diff, push/open/merge the PR, and update the project memory. Simon has authorized merging as work is completed.

## Checkpoint — 2026-12-10

The branch includes the clickable charts from main (#845).
The five forms are embedded, valid edits join the layout history, pending settings are flushed before session
boundaries/moves, and refused writes keep valid input for Retry. Missing fields remain invalid until repaired.
The two new messages are translated and compiled in all 34 catalogs.

The latest follow-up commits, `e4549ead2` and `b703b43de`, keep group titles above their controls, reuse the native
disclosure button and restore the saved fold after editing. The dock bench exercises the actual collapse click and
verifies that folded rows hide their controls. All 40 checks passed in QGIS 3.22.16, 3.44.15 and 4.3.0.

The focused suite passed 175 tests on Qt5 and the widget tests passed 163 on Qt6. The adapters suite passed 3,343
tests and skipped 40. The remaining unit suite passed 5,734 and skipped four. The complete UI suite passed 3,734
with the same two failures reproduced on main `b256323d7`. The top-level suite passed 1,499 with the stand-alone
core import check for `adapters/modules/chart_selection.py` failing on main as well. The charts branch fixes that
import. The previous checkpoint records 3,889 passing core tests and nine main failures.

Plugin lint and strict ZIP validation passed. The 40 affected packaged files match the checkout byte for byte.

The spatial parity bench passed 105 checks on LTR across GeoPackage and SpatiaLite. QGIS 4.3.0 passed 103 checks
before a native crash while switching projects during a filter. The same scenario also crashed on an archive of
main `b256323d7`. The branch and main traces both showed a filter worker reading QGIS state during project
clearance. The grouped layout was inspected in a narrow dock with the final stylesheet.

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

Implementation and regression tests committed through `844c29854`. Main's clickable charts (#845) are integrated.
The five forms are embedded, valid edits join the layout history, pending settings are flushed before session
boundaries/moves, and refused writes keep valid input for Retry. Missing fields remain invalid until repaired.
The two new messages are translated and compiled in all 34 catalogs.

Completed verification: 354 focused integration tests; a further 23 lifecycle/i18n checks; core 3,889 passed
with the nine known main failures. A preliminary real-QGIS LTR bench passed 36 checks; the final committed
bench adds pending settings before a move and is running. The plugin ZIP is built.

Before merging: finish adapters/UI, then remaining unit and top-level suites separately; finish the final inline
bench on LTR/latest/3.22 and inspect group screenshots; run spatial parity LTR/latest; finish strict ZIP validation;
fetch/integrate main if needed, review the diff, open/merge the PR and update the panel audit memory.
Run only one pytest and one QGIS container at a time; coordinate the QGIS slot with the charts PR2 session.
The ignored ledger `.superpowers/sdd/2026-12-10-panel-inline-edit/progress.md` holds local log paths and commands.

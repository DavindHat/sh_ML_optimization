# Commit message — GUI phase 2 (uncommitted work)

Suggested title:

```
gui: fix params persistence and R_iso editing, add UX features and browser tests
```

Suggested body:

```
Bug fixes (gui/web/app.js):
- Params persistence: setParam/modeAbs/modePct/resetParams sent {params:{...}}
  while /api/params expects flat keys — slider/mode/reset changes never
  persisted server-side. Now sent flat; values survive refresh/reload.
- R_iso cell: double-click editing also fired the row click, opening the
  sample drawer whose scrim blocked the whole UI. Added stopPropagation.

UX features:
- In-app themed confirm dialog (#confirmModal) replaces native confirm();
  wired into bulk delete, drawer delete, saved-view delete, Esc and scrim.
- Scope view settings (glow, thickness, linthresh, palette, toggles,
  quality) and last selected sample persist in localStorage across reloads.
- Saved table views can be deleted (new ✕ button next to the views dropdown).
- Robustness: corrupted localStorage guarded (loadJSON); init shows
  "нет соединения" when the server is unreachable; clipboard copy fallback.
- Header subtitle updated to match README (core imported as a library).

Tests:
- tests/test_gui_buttons.py: 19 Playwright tests clicking every GUI button
  (run/stop/demo, sound, rail, folder browser, params regression, threshold
  drag + apply-to-DB, scope controls + PNG, table search/filter/sort, R_iso
  edit, bulk delete/confirm/undo, saved views, CSV/Excel export, drawer,
  deps SVG/PNG/bars, log, hotkeys, reload persistence, zero JS errors).
  Uses installed system MS Edge (channel="msedge", no browser download);
  server and demo data fully isolated in temp dirs; system actions
  (Explorer, tkinter dialog) stubbed in-process.
- requirements-dev.txt: playwright (dev-only dependency).
- gui/web/scope.js: one-line yOf() helper used by the threshold-drag test.

Verification status:
- Phase 1 (78 unit/API tests, glued-CSV and load_state fixes) committed
  earlier as 6f3be4a; all 78 tests passed.
- Phase 2 GUI suite: first run exposed 14 issues (test-side and the R_iso
  app bug); all fixed, but the confirming re-run was NOT executed yet.
  Run before/after committing:
    .venv\Scripts\python.exe -m unittest tests.test_gui_buttons -v

Files in this commit:
  gui/web/app.js, gui/web/app.css, gui/web/index.html, gui/web/scope.js,
  requirements-dev.txt, tests/test_gui_buttons.py

Do NOT stage: .qwen/, tests/__pycache__/ (session metadata and bytecode).
```

Quick commands:

```bat
git add gui/web/app.js gui/web/app.css gui/web/index.html gui/web/scope.js requirements-dev.txt tests/test_gui_buttons.py
git commit -F COMMIT_MESSAGE.md
git push
```

Note: `git commit -F COMMIT_MESSAGE.md` uses the whole file including this
header — copy just the title + body blocks above into the message, or use
`git commit -m "gui: fix params persistence and R_iso editing, add UX features and browser tests"`
with the body pasted into the editor.
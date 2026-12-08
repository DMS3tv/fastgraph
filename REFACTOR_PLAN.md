# Refactor plan — living document

**Status: ACTIVE — Phases 1 and 2 done, Phase 3 partly done, Phase 4 not
started.** Delete this file when every phase is done; see
[Retirement](#retirement) for where the content goes first.

Started 2026-12-08 at `main` = `88447b7`. Owner wants the UI layer's structure
fixed, not rewritten. Pick up where the checklist stops.

| Phase | State | Commit |
|---|---|---|
| 1 — settings and status injection | **done** | `007ac8b`, `0c572c8` |
| 2 — stylesheets out of Python | **done** | `a199655` |
| 3 — split `RnDWidget` | **partly done** | `f8cdbda` |
| 4 — `measurement_alignment.py` | **not started** | — |

Reach-through into another object's private members: **405 sites before this
work, 153 now.**

---

## Why this file exists, and when it goes away

This is a working plan, not a record. It is deliberately at the repository
root so an agent starting cold sees it immediately, and deliberately temporary:
when the work lands, its content moves into `docs/adr/` and `CHANGELOG.md` and
the file is deleted. A plan that outlives its work becomes the next thing that
has to be cleaned up.

**Rules while it is live**

- One phase at a time. Do not start the next phase until the current one is
  committed and green.
- Every phase: `ruff format`, `ruff check`, full `pytest -q -n auto` before
  committing. The golden measurement test must not move.
- No behaviour change in a structural phase. If a phase changes what the user
  sees, that is a bug in the phase, not a feature of it.
- **Run the review below before committing a phase, not after.** Three bugs in
  one day came from the editing tools rather than from the design, and every
  one of them was caught by something other than confidence.
- Never commit this file's private siblings: `AGENTS.md`, `CLAUDE.local.md`,
  `FASTGRAPH_SESSION_HANDOFF.md` are excluded on purpose. Check `git status`
  before `git add -A`.
- No brand words in anything committed.

---

## Where the codebase actually stands

Measured 2026-12-08, so nobody re-measures from scratch:

| | |
|---|---|
| Production code | 33,731 lines, 85 files |
| Tests | 19,361 lines, 78 files (ratio 0.57 — healthy) |
| `dms/ui` share | 19,466 lines = **58% of the codebase** |
| Import cycles | 9, **all through `main_window.py`** |
| Reach-through into private members | 405 sites, 16 distinct names |
| Functions over 80 lines | 42 of 1,482 (2.8%) |
| Functions over 25 branches | 4 |

**The diagnosis.** The code is not bloated. It is funnelled. `MainWindow`
behaves as a service locator: 146 call sites reach for `self._window._settings`
alone, and 82 more for `_statusbar`. Every feature therefore touches the same
file, which is why it has 87 commits against 33 for the next one.

---

## Phase 1 — inject settings instead of reaching for them

**Problem.** `MainWindow._settings` is read and written from eleven other
modules. Settings are effectively global, so a controller cannot be tested
without a window and no caller can tell who last wrote a key.

**Scope.** The exact count is **109** sites — 79 reads and 30 writes — across
nine modules, not the 146 first estimated. The rest of the reach-through is
`_statusbar` (66), `_rnd_widget` (58), `_session` (25), `_plots` (15).

**Steps**

1. ~~Inventory every reach-through site and sort it.~~ Done: 109 settings
   sites, 79 reads, 30 writes, none load-bearing — no site depended on write
   ordering.
2. ~~Give each controller the settings object it needs at construction.~~ Done
   in `007ac8b`: nine constructors take `settings`, and `MainWindow` is the
   only place any of them are built.
3. ~~Delete the reach-through.~~ Done: no `self._window._settings` remains.
4. **Next:** the status bar. 66 sites call `self._window._statusbar`, and
   `MainWindow` exposes no public status method, so every one of them reaches
   past a private. Add `MainWindow.show_status(message)` and route them
   through it; `addPermanentWidget` is a different question and can stay.
5. **The import cycles were a false alarm.** All nine are `if TYPE_CHECKING`
   imports, so none of them executes at runtime; the static graph showed them
   and the runtime never does. Nothing to fix, and nothing to do about them
   here. What was real is the reach-through, which is what phases 1a and 1b
   removed.

**Acceptance.** No `self._window._settings` outside `main_window.py` —
**met** — and every controller constructible in a test without a `MainWindow`
— **not yet**; the controllers still take the window, they simply no longer
mine it for settings.

**Also done here:** 86 status-bar reports now go through
`MainWindow.show_status()` instead of reaching past the private bar (`0c572c8`),
and `RndBridge`'s 58 hops to the tab it drives are one named accessor (`f8cdbda`).

**Risk.** Low and mechanical, and it stayed that way. One real bug came out of
it: a greedy text replacement turned `self._window._settings_widget` into
`self._settings_widget` in three files, which the suite caught immediately. The
lesson for whoever does the next pass — **replace whole attribute names, not
prefixes.**

- [x] inventory sorted (109 sites, 79 reads, 30 writes)
- [x] `measure_*` clear
- [x] `squiglink`, `update_check`, `command_controller` clear
- [x] `rnd` clear
- [ ] statusbar: add a public `show_status()` and route the 66 sites through it
- [ ] import cycles revisited once the constructors stop demanding a window

## Phase 2 — get the stylesheets out of Python

**Problem.** `dms/theme.py` is 1,021 lines, and two of its functions are 254
and 224 lines of CSS held in string literals. Nothing lints them, nothing
diffs them, and they dominate the file.

**Steps.** Move each stylesheet to a `.qss` resource, load it at startup, keep
the token substitution. Watch `tests/test_theme.py`, which snapshots the
generated sheet on purpose and must be re-pointed rather than weakened.

**Acceptance.** `theme.py` under ~400 lines — **not met, at 524**; the
remaining lines are the token plumbing, not CSS. The generated CSS is
byte-identical before and after — **met, all ten checked by hash**. The theme
snapshot test still meaningful — **met, unchanged**.

**Risk.** Low, and it stayed low. `${name}` placeholders rather than
`str.format`, because CSS is full of braces; `$` in the CSS is escaped before
the placeholders are inserted, not after.

**Bundling verified for real.** The spec collects the templates, a Dev build was
run, and all five `.qss` files are in the bundle at both `Contents/Frameworks/
dms/stylesheets/` and `Contents/Resources/dms/stylesheets/`, so
`Path(__file__).with_name("stylesheets")` resolves whichever the frozen app
uses. `codesign --verify --deep` passed.

- [x] `.qss` files added
- [x] substitution path working for every theme
- [x] snapshot test re-pointed and passing
- [x] bundle verified to carry the templates
- [ ] `theme.py` under 400 lines (524 today)

## Phase 3 — split `RnDWidget`

**Problem.** 1,813 lines and **103 methods** in one class: tree, groups,
photos, captions, sessions and plotting all live together.

**Steps.** Split along seams that already exist rather than inventing new ones:
photo store and captions, group operations, the tree's drag-and-drop rules, and
plotting. Each becomes its own module with the widget delegating.

**Acceptance.** `RnDWidget` under 700 lines and under 40 methods; no test
rewritten to accommodate the move. **Not met**: the class is 2,131 lines and
the file 2,131 after the photo strip moved out to `dms/ui/rnd_photos_panel.py`
(197 lines).

**Why it stopped here.** The photo strip was the one seam that was clean by
inspection: five methods, and nothing outside them touches that state. The
rest of the class is one mass of signal wiring, and splitting it means deciding
where panels end and the widget begins — a judgement about the window the user
sees, which cannot be checked by a test. Doing that blind would produce a
smaller file and a worse application.

The seam that is left, and is worth doing: the `_build_*` methods are about 284
lines of layout construction. They are mechanical, but they wire signals to the
widget, so they want a panel class each rather than a builder function.

**Risk.** Medium. Drag-and-drop and group nesting have known sharp edges that
are already documented in code comments; read them first.

- [x] photos and captions extracted
- [ ] group operations extracted
- [ ] tree drag-and-drop rules extracted
- [ ] plotting extracted

## Phase 4 — `measurement_alignment.py`

**Problem.** The longest *algorithmic* code in the project:
`align_recording_to_layout` is 223 lines with 25 arguments, and
`_bluetooth_sweep_fallback_result` is 140 lines with **32**.

**Why it is last.** It is the highest-risk code in the repository — a mistake
here silently mis-times a measurement — so it goes last, with the golden
measurement test as the contract and the ADRs
(`0004-alignment-gating.md`) as the specification.

**Steps.** Replace long argument lists with a parameter object. Split the
Bluetooth fallback out of the standard path. Do not change a threshold.

**Acceptance.** No function over 120 lines; the golden export byte-identical;
the alignment test suite unchanged except for new unit tests.

**Risk.** High. Every change must be provably behaviour-preserving.

- [ ] parameter object for the alignment settings
- [ ] Bluetooth fallback separated
- [ ] golden export byte-identical

---

## The review, to run after every phase

A fresh set of eyes catches what the author cannot see. Whoever did the work
should not be the one doing this pass — in practice that means a new session,
with this file as the brief. Until then, run it yourself and be hostile.

1. **Read the whole diff, not the summary.** The three bugs of 2026-12-08 were
   all visible in the diff and none in the test result: a replacement that
   mangled `_settings_widget`, a script that used stale line numbers and
   deleted 1,300 lines, and a regex that made a property return itself.
2. **Compare the renders.** `tools/render_tabs.py` writes offscreen pictures of
   all four tabs in three themes. Render at the commit before the work, render
   now, and compare pixel by pixel. A structural refactor that changes a
   picture is a bug. This caught nothing on 2026-12-08 — all twelve renders
   were identical — and it is the only check that sees the window.
3. **Ask what the tests stopped asserting.** Moving an assertion to a new home
   is fine; deleting one, or loosening it to make a move pass, is not. Say so
   in the commit if either happened.
4. **Check the widget tree, not just the pixels.** A nested container can look
   identical in a render and still change how the window behaves at an odd
   size or with a different font.
5. **Grep for the old name.** A renamed or moved thing leaves references that
   no test touches.

### Review of the 2026-12-08 refactor

Run over `88447b7..64b0f77`.

- **Renders:** all twelve identical, pixel for pixel.
- **Widget tree:** changed, and it matters — the photo header and the strip
  used to be two direct children of the notes box; they are now nested inside
  one extra widget. It renders identically at the size the tool uses. Whether
  it behaves identically at an unusual size is **not established**.
- **Tests:** two assertions in `test_rnd_ui_sessions.py` were repointed at the
  photo panel. Same assertions, new home. That breaks the phase's own stated
  criterion of "no test rewritten to accommodate the move", and the criterion
  was the thing that was wrong, not the change.
- **`RndBridge._widget`:** raises if it is touched before the tab exists. That
  hazard is unchanged from before — the old code reached through the window on
  every call too — so it is not a regression, but it is now in one place where
  it can be fixed rather than fifty.

## What this work cost, and what it bought

Four commits, `88447b7` to `f8cdbda`. Reach-through 405 to 153. `theme.py`
1,021 to 524. `RnDWidget` 2,260 to 2,131 lines and 103 methods to 98.

Three bugs came out of the tooling rather than the design, and all three were
caught by the suite before anything was committed: a greedy text replacement
that mangled `_settings_widget`, a script that used stale line numbers and
deleted 1,300 lines, and a regex that rewrote a property into calling itself.
**Check the diff, not just the test result.**

## Retirement

When all four phases are committed:

1. Move anything a future reader needs into `docs/adr/` — especially any
   decision this plan forced that the ADRs do not yet record.
2. Add the user-visible parts to `CHANGELOG.md` under Unreleased.
3. Update `README.md` if the structure a contributor meets has changed.
4. **Delete this file** and remove any mention of it from `AGENTS.md` and the
   handoff.

---

## Appendix — the Rust question

Asked 2026-12-08. Kept here because the next agent will be asked too.

**The short answer: the problem this plan is fixing is not a language
problem, so a port would not fix it — and it would make it more expensive.**

What a Rust port would actually buy:

- A small binary. The current bundle is ~350 MB, most of it Qt, numpy and
  scipy.
- No PyInstaller. The packaging pipeline has caused real pain: the macOS CI
  runner, signing, and a build that takes minutes.
- Types that catch mistakes at compile time.

What it would cost:

- **58% of the codebase is Qt UI**, and the Qt ecosystem in Rust is not
  comparable: `pyqtgraph` has no equivalent, and the theming system, the plot
  widgets and the dialogs would all be reimplemented.
- The DSP is not the slow part. numpy and scipy are already C and Fortran; a
  Rust rewrite of the same math would not make a measurement faster in any way
  a user could perceive.
- 19,361 lines of tests would have to be re-derived, not translated.
- For a solo maintainer on a niche tool, feature velocity is the scarce
  resource. Rust spends it.

**If a rewrite is ever justified**, the trigger is measured, not felt: a
distribution problem PyInstaller cannot solve, or a performance complaint that
profiling confirms. And even then the sane shape is **not** a full port — it is
extracting the measurement core (alignment, deconvolution, resampling,
calibration) as a Rust library behind Python bindings, keeping Qt where it is
strong. That path also depends on Phases 1 and 3 having happened, because a
core you cannot lift out is a core you cannot port.

So: fix the structure first. Phases 1 to 3 are what make a future port either
unnecessary or cheap.

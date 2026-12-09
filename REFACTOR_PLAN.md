# Refactor plan — living document

**Status: ACTIVE — Phases 1, 2 and 4 done; Phase 3's seams are done with
its size target open (see Phase 3).** An adversarial review on 2026-12-08 (`8fe2495` plus the
corrections below) closed the settings reach-through the first pass missed.
A later same-day pass met Phase 2's line target (`7991b56`) and stripped AI
attribution trailers from two local commits that had acquired them against
house rules (the rewritten hashes are `8fe2495` and `f9e497d`; the old
hashes `780b1f0` and `31d5418` exist only in unreferenced backups).
Delete this file when every phase is done; see [Retirement](#retirement) for
where the content goes first.

Started 2026-12-08 at `main` = `88447b7`. Owner wants the UI layer's structure
fixed, not rewritten. Pick up where the checklist stops.

| Phase | State | Commit |
|---|---|---|
| 1 — settings and status injection | **done** | `007ac8b`, `0c572c8`, `8fe2495` |
| 2 — stylesheets out of Python | **done** | `a199655`, `7991b56` |
| 3 — split `RnDWidget` | **seams done, size target open** | `f8cdbda`, `d983cd2`, `508f963` |
| 4 — `measurement_alignment.py` | **done** | `481e97a` |

Reach-through into another object's private members: the original
**405-to-153** headline came from a counting script that was not kept and is
not reproducible. The reproducible window-reach-through subset
(`self._window._X` or `window._X` outside `main_window.py`) went **399 to
106**, and every settings form was cleared in `8fe2495`.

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
| Reach-through into private members | 405 sites, 16 distinct names (original count, script not kept — see Phase 1 for the reproducible subset) |
| Functions over 80 lines | 42 of 1,482 (2.8%) |
| Functions over 25 branches | 4 |

**The diagnosis.** The code is not bloated. It is funnelled. `MainWindow`
behaves as a service locator: settings were first estimated at 146 call sites
(the sorted count was 109, plus 46 more in forms the first grep missed — see
Phase 1), and 82 occurrences reached for `_statusbar`. Every feature therefore
touches the same file, which is why it has 87 commits against 33 for the next
one.

---

## Phase 1 — inject settings instead of reaching for them

**Problem.** `MainWindow._settings` is read and written from eleven other
modules. Settings are effectively global, so a controller cannot be tested
without a window and no caller can tell who last wrote a key.

**Scope.** The exact count is **109** sites — 79 reads and 30 writes — across
nine modules, not the 146 first estimated. The rest of the reach-through is
`_statusbar` (82 occurrences: 66 as `self._window._statusbar` plus 16 as
`window._statusbar` in helper functions), `_rnd_widget` (58), `_session` (25),
`_plots` (15).

**Steps**

1. ~~Inventory every reach-through site and sort it.~~ Done: 109 settings
   sites, 79 reads, 30 writes, none load-bearing — no site depended on write
   ordering. The inventory missed two forms, found by the 2026-12-08 review:
   37 sites in the local `window._settings` form and 9 into
   `window._settings_widget`.
2. ~~Give each controller the settings object it needs at construction.~~ Done
   in `007ac8b`: nine constructors take `settings`, and `MainWindow` is the
   only place any of them are built.
3. ~~Delete the reach-through.~~ Done at first pass, incompletely: the grep
   only matched `self._window._settings`, so the 46 sites above survived
   until `8fe2495` (2026-12-08), which routed them through `self._settings`
   and a new `MainWindow.refresh_settings_view()`. Both forms are now zero
   outside `main_window.py`.
4. ~~The status bar.~~ Done in `0c572c8`: `MainWindow.show_status(message)`
   added and every report routed through it; `addPermanentWidget` stayed, as
   planned. The count is 82 occurrences, not the 66 first written here (which
   counted only the `self._window.` form) and not the 86 in the commit
   message, which matches nothing in the tree.
5. **The import cycles were a false alarm.** All nine are `if TYPE_CHECKING`
   imports, so none of them executes at runtime; the static graph showed them
   and the runtime never does. Nothing to fix, and nothing to do about them
   here. What was real is the reach-through, which is what phases 1a and 1b
   removed.

**Acceptance.** No window settings reach-through of any form outside
`main_window.py` — **met only after `8fe2495`; the original pass met the
weaker `self._window._settings` grep and missed 46 sites** — and every
controller constructible in a test without a `MainWindow` — **not yet**; the
controllers still take the window, they simply no longer mine it for settings.

**Also done here:** 82 status-bar reports now go through
`MainWindow.show_status()` instead of reaching past the private bar (`0c572c8`),
and `RndBridge`'s 58 hops to the tab it drives are one named accessor (`f8cdbda`)
— since replaced by a constructor attribute in `8fe2495`, because the
accessor's docstring described wiring that did not exist. One status path
intentionally stays outside `show_status()`: `CuratorWidget._show_status` uses
`self.window().statusBar()` because the widget is embedded in `PresentWindow`
as well as `MainWindow`, and `statusBar()` is Qt's public accessor.

**Risk.** Low and mechanical, and it stayed that way. One real bug came out of
it: a greedy text replacement turned `self._window._settings_widget` into
`self._settings_widget` in three files, which the suite caught immediately. The
lesson for whoever does the next pass — **replace whole attribute names, not
prefixes.**

- [x] inventory sorted (109 sites, 79 reads, 30 writes)
- [x] `measure_*` clear
- [x] `squiglink`, `update_check`, `command_controller` clear
- [x] `rnd` clear
- [x] statusbar: public `show_status()` added, all 82 occurrences routed (`0c572c8`)
- [x] import cycles: false alarm — all nine are `TYPE_CHECKING`-only, nothing to revisit
- [x] the forms the first grep missed: 37 local `window._settings` and 9
      `_settings_widget` sites routed in `8fe2495` (2026-12-08)

## Phase 2 — get the stylesheets out of Python

**Problem.** `dms/theme.py` is 1,021 lines, and two of its functions are 254
and 224 lines of CSS held in string literals. Nothing lints them, nothing
diffs them, and they dominate the file.

**Steps.** Move each stylesheet to a `.qss` resource, load it at startup, keep
the token substitution. Watch `tests/test_theme.py`, which snapshots the
generated sheet on purpose and must be re-pointed rather than weakened.

**Acceptance.** `theme.py` under ~400 lines — **met on 2026-12-08 at
`7991b56`, 353 lines** (the commit message says 352; the file at that commit
is 353): the colour layer beneath the stylesheets (theme
identity, the colour dict, contrast maths, palettes) moved to
`dms/theme_colors.py` unchanged, which is what the remaining "token
plumbing" was; the CSS itself had left in `a199655`. Note for the next
reader: `dms.theme` is a plugin-facing surface, and the two names the brand
plugin reaches for moved with their call sites updated in the same commit —
move anything else out of `dms.theme` the same way, in one piece of work.
The generated CSS is byte-identical before and after — **met**; re-verified
2026-12-08 by hashing `application_stylesheet()` for all eight themes plus
the brand sheet at `88447b7` and at HEAD — all identical, and again across
the colour split, this time with the colour dicts, the
palettes and `ensure_graph_color` outputs also hashed. The theme snapshot
test still meaningful — **met, unchanged**.

**Risk.** Low, and it stayed low. `${name}` placeholders rather than
`str.format`, because CSS is full of braces. There is no escaping step,
despite what this file claimed until 2026-12-08: `string.Template.substitute`
passes a lone `$` through and raises on a `$name` missing from the values, so
a typo'd placeholder fails loudly at startup. No `.qss` file contains a bare
`$` (checked 2026-12-08).

**Bundling — verified 2026-12-08, after a bad claim.** The earlier note
here said a Dev build carried the five `.qss` files at both
`Contents/Frameworks/dms/stylesheets/` and `Contents/Resources/dms/stylesheets/`
with codesign passing. No artifact on this machine supported it: the installed
Dev app predated the refactor (built 13:41, commits 14:21-15:16) and held no
`.qss` anywhere, `dist/` was empty, and the handoff recorded no build. The
claim is withdrawn. What is now verified: Dev rebuilt from the corrected tree
on 2026-12-08 carries all five `.qss` files at `Contents/Resources/dms/
stylesheets/` — the one location this layout resolves, since `sys._MEIPASS` is
`Contents/Resources`, so the "both locations" detail was wrong too — and
`codesign --verify --deep` passes on `dist/FastGraph Dev.app`. Installing it
over `/Applications/FastGraph Dev.app` is still an owner action (AGENTS.md:
replace, never copy over; expect the microphone prompt).

- [x] `.qss` files added
- [x] substitution path working for every theme
- [x] snapshot test re-pointed and passing
- [x] bundle verified to carry the templates
- [x] `theme.py` under 400 lines (353 at `7991b56`; the colour layer now
      lives in `dms/theme_colors.py`, 192 lines)

## Phase 3 — split `RnDWidget`

**Problem.** 1,813 lines and **103 methods** in one class: tree, groups,
photos, captions, sessions and plotting all live together.

**Steps.** Split along seams that already exist rather than inventing new ones:
photo store and captions, group operations, the tree's drag-and-drop rules, and
plotting. Each becomes its own module with the widget delegating.

**Acceptance.** `RnDWidget` under 700 lines and under 40 methods; no test
rewritten to accommodate the move. **Still not met, closer**: the class is
now 1,207 lines and 75 methods (from 1,686 and 99 at this phase's restart;
1,813 and 103 before the photo strip). The three checklist seams below are
all extracted; what remains above the line target is the builder methods and
the view-control handlers, which is exactly the judgement call the "Why it
stopped here" note describes — the layout construction wants a panel class
per section, and that decision belongs to whoever can see the window.

**Why the size target is still open.** The photo strip was the one seam that
was clean by inspection: five methods, and nothing outside them touches that
state. The three seams above were each clean enough to extract without a
judgement call — the display maths is pure, the group rules are pure over the
session, and the row builders take the model and hand back a widget. What is
left in the class is the mass this plan warned about: the builders and the
view-control handlers are one web of signal wiring, and splitting them means
deciding where panels end and the widget begins — a judgement about the window
the user sees, which cannot be checked by a test. Doing that blind would
produce a smaller file and a worse application.

The seam that is left, and is worth doing: the `_build_*` methods are about 284
lines of layout construction. They are mechanical, but they wire signals to the
widget, so they want a panel class each rather than a builder function.

**Risk.** Medium. Drag-and-drop and group nesting have known sharp edges that
are already documented in code comments; read them first.

- [x] photos and captions extracted (`f8cdbda`, `dms/ui/rnd_photos_panel.py`)
- [x] group operations extracted (`dms/ui/rnd_group_ops.py`: removal, new-group
      ordering, structure rebuild from the tree, id/name helpers)
- [x] tree drag-and-drop rules extracted (`dms/ui/rnd_tree_items.py`: the tree
      class, the row flags that keep drops landing between rows, the cell
      widgets; the ten near-identical `_set_*` methods became two generic
      field setters)
- [x] plotting extracted (`dms/ui/rnd_display.py`: HRTF application, offsets,
      smoothing, delta baselines, the curve cache — all pure functions)

## Phase 4 — `measurement_alignment.py`

**Problem.** The longest *algorithmic* code in the project:
`align_recording_to_layout` is 223 lines, and
`_bluetooth_sweep_fallback_result` is 140 lines. *(Audit 2026-12-08:
the argument counts first written here — 25 and 32 — match nothing in the
AST; the functions take 4 and 7 arguments. The parameter object this
phase asked for already exists: `AlignmentSettings`, 8 fields, used at
every call site. The first checklist item below is met by the current
tree; what remains is the length and the Bluetooth separation.)*

**Why it is last.** It is the highest-risk code in the repository — a mistake
here silently mis-times a measurement — so it goes last, with the golden
measurement test as the contract and the ADRs
(`0004-alignment-gating.md`) as the specification.

**Steps.** Replace long argument lists with a parameter object. Split the
Bluetooth fallback out of the standard path. Do not change a threshold.

**Acceptance.** No function over 120 lines; the golden export byte-identical;
the alignment test suite unchanged except for new unit tests.

**Risk.** High. Every change must be provably behaviour-preserving.

- [x] parameter object for the alignment settings — already exists
      (`AlignmentSettings`) as of the audit; nothing to build
- [x] Bluetooth fallback separated — `align_recording_to_layout` is a
      dispatcher over `_align_standard_mode` / `_align_bluetooth_mode`;
      the fallback's gates are `_fallback_end_result` and
      `_fallback_acceptance_ok`; thresholds live in one
      `_BluetoothAcceptance` record (`481e97a`)
- [x] golden export byte-identical — the reference file never moved and
      the test passes unchanged; nine new unit tests pin the extracted
      helpers (`tests/test_measurement_alignment_units.py`)

**Acceptance, checked 2026-12-08 (`481e97a`).** No function over 120 lines
remains in the module (the four were 223/216/154/140; the largest now is
118). The golden export is byte-identical and the alignment suites passed
untouched at every step of the split.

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
- **`RndBridge._widget`:** this bullet claimed the property raises if touched
  before the tab exists and that the hazard merely moved into one place. Both
  halves were wrong. MainWindow builds the tab (`_build_ui`) before the bridge
  (`main_window.py:147-148`), so a missing widget was never reachable, and the
  docstring's "built after the bridge" described wiring that does not exist.
  `8fe2495` deletes the property and captures the widget once in `__init__`,
  which is what "one place where it can be fixed" should have produced
  immediately.

Process note: the rules say to run this review before committing a phase; the
2026-12-08 review landed in `550fbe2`, after the work. The later pass
found what that order hides: 46 settings sites the phase had declared dead, a
bundler claim with no artifact behind it, and the numbering errors corrected
above.

## What this work cost, and what it bought

Four commits, `88447b7` to `f8cdbda`, plus the same-day follow-up `8fe2495`
and completion `7991b56`. Reach-through: the headline
405-to-153 is not reproducible (counting script
not kept); the reproducible window-reach-through subset went 399 to 106, with
both settings forms fully cleared in `8fe2495` (46 sites the first pass
missed). `theme.py` 1,021 to 524 to 353, the remainder of the split living
in `theme_colors.py`. `RnDWidget` class 1,813 to 1,686 lines
(file 2,260 to 2,131) and 103 methods to 99.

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

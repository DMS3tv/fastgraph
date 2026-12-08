# Refactor plan — living document

**Status: ACTIVE.** Delete this file when every phase is done; see
[Retirement](#retirement) for where the content goes first.

Started 2026-12-08 at `main` = `88447b7`. Owner wants the UI layer's structure
fixed, not rewritten. Pick up where the checklist stops.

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

**Scope.** The 146 `self._window._settings` sites, plus `_statusbar` (82) where
a phase-1b turns out to be needed.

**Steps**

1. Inventory every reach-through site and sort it: *trivial read*, *write*, or
   *load-bearing* (something depends on the ordering). Record the counts here.
2. Give each controller the settings object it needs at construction.
3. Delete the reach-through, one module at a time, keeping each module's
   commits green.
4. Only then consider the import cycles: they are a symptom, and most should
   disappear once the constructors stop demanding a window.

**Acceptance.** No `self._window._settings` outside `main_window.py`; every
controller constructible in a test without a `MainWindow`.

**Risk.** Low and mechanical. The danger is a silent behaviour change in a
write path — the settings migration and coercion logic in `settings_manager.py`
is where that would hide.

- [ ] inventory sorted
- [ ] `curator` / `rnd` clear
- [ ] `measure_*` clear
- [ ] `squiglink`, `update_check`, `command_controller` clear
- [ ] statusbar decided (inject, or leave and say why in an ADR)

## Phase 2 — get the stylesheets out of Python

**Problem.** `dms/theme.py` is 1,021 lines, and two of its functions are 254
and 224 lines of CSS held in string literals. Nothing lints them, nothing
diffs them, and they dominate the file.

**Steps.** Move each stylesheet to a `.qss` resource, load it at startup, keep
the token substitution. Watch `tests/test_theme.py`, which snapshots the
generated sheet on purpose and must be re-pointed rather than weakened.

**Acceptance.** `theme.py` under ~400 lines; the generated CSS byte-identical
before and after; the theme snapshot test still meaningful.

**Risk.** Low. Purely mechanical, and the snapshot test catches a mistake.

- [ ] `.qss` files added
- [ ] substitution path working for every theme
- [ ] snapshot test re-pointed and passing
- [ ] `theme.py` under 400 lines

## Phase 3 — split `RnDWidget`

**Problem.** 1,813 lines and **103 methods** in one class: tree, groups,
photos, captions, sessions and plotting all live together.

**Steps.** Split along seams that already exist rather than inventing new ones:
photo store and captions, group operations, the tree's drag-and-drop rules, and
plotting. Each becomes its own module with the widget delegating.

**Acceptance.** `RnDWidget` under 700 lines and under 40 methods; no test
rewritten to accommodate the move.

**Risk.** Medium. Drag-and-drop and group nesting have known sharp edges that
are already documented in code comments; read them first.

- [ ] photos and captions extracted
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

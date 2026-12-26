# Changelog

## Unreleased

- **RTA and RT60 review fixes.**
  - RTA capture and the noise generator now stop when you leave the RTA tab and
    before every Frequency Response, R&D or Polar sweep, so noise can no longer
    play into a measurement.
  - Spectrum mode reads the true level of tones with every window (a full-scale
    sine reads -3.0 dBFS; it read -5.4 dBFS with Hann and -8.8 dBFS with
    Flat-Top).
  - RT60 uses Lundeby noise-floor detection with Schroeder tail compensation.
    T20/T30 are only reported when the band has 35/45 dB of decay above the
    noise (ISO 3382-2), instead of reading short in noisy rooms. About 8x faster.
  - `Topt` is renamed `Best` (T30, else T20, else EDT) and the midband value is
    now `T_mid` (500 Hz and 1 kHz octaves). The CSV column `SNR_dB` is now
    `DecayRange_dB`.
  - Noise generator level is capped at -12 dBFS RMS so noise peaks never clip.
  - Peak Hold tracks each frame instead of the running average; adding an RTA
    channel keeps existing averages; Stereo mode locks its channel boxes.
  - The Waterfall recompute is debounced while editing its settings, and Polar
    explains when loaded sweeps keep the gate they were saved with.

- **Bug fixes.** Fixed a crash canceling a Polar sweep, data loss on failed
  R&D/polar/settings saves, `NaN` bins collapsing to `0 dB` and sweeps being
  dropped on polar save/load, cross-thread races in the Channel Balance scope
  and `atomic_write_text`, custom sweep bands being ignored during
  deconvolution, and second-stage sweeps not stopping the balance tone. A
  failed session-settings save now reports its error instead of looking like
  a no-op, and replaced R&D photos are refreshed on save.

- **Room & Decay Analysis (RT60 & Waterfall / CSD).** Added **Decay…** in the
  Measure toolbar (`measure decay` console command) opening a non-modal analysis
  workspace for any measured sweep or loaded IR `.wav` file:
  - **Waterfall / CSD**: 3D perspective cumulative spectral decay ridge plot
    with hidden-line occlusion, presets (`Room Bass 20–300 Hz`, `Full Range`,
    `Driver / Headphone`), adjustable time range/window/slices/dB range/smoothing/depth,
    **2D Spectrogram** heatmap toggle, and 2× PNG export.
  - **RT60**: ISO 3382-1 reverberation time (`Best`, `T30`, `T20`, `EDT`) in
    1/3-octave and 1/1-octave bands with noise-floor-truncated Schroeder
    integration, midband/broadband summary metrics, **Schroeder EDC** decay
    curves tab, and CSV export.
- **Noise Generator & Single-/Multi-Channel RTA Averaging.** Added a dedicated
  **RTA** workspace (`Shift+3`) with all 8 REW-compatible RTA modes (`Spectrum`,
  `RTA 1/1`, `1/2`, `1/3`, `1/6`, `1/12`, `1/24`, `1/48` octave), `Forever
  (MMM)` / `Exponential` / `Linear (N)` / `None` power averaging, selectable FFT
  length (`4,096`–`65,536`), window, overlap, Peak Hold, Line/Bars display,
  optional SPL calibration, Single/Stereo/Multi-Channel (up to 8 channels) live
  spatial RMS averaging, an independent continuous noise generator (`Pink
  Noise`, `Pink PN (Periodic)`, `White Noise`, `Band-Limited Pink` with level,
  band limits, and output routing), **Save to List** integration, and REW TXT
  export.
- **Free-Field Polar workspace & Polar Globe export.** Added guided multi-angle
  speaker directivity measurement (`Shift+2`) with Polar Globe / Directivity
  Sonogram visualization and Kirkeby deconvolution regularization.
- **Non-destructive Time Gating.** Added per-measurement and per-group real-time
  impulse-response gating via the new **Gate ▾** popover (with linked `ms` / `Hz`
  cutoff controls, a selection-scoped vertical cutoff marker on the Measure
  graph, and `measure gate` console commands). Sweeps remain captured ungated so
  gating can be adjusted or disabled at any time without losing the raw curve.
- **Impulse Response (IR) view.** Added a collapsible **Impulse Response** pane
  (`dB (ETC)` and `Linear` scales, hidden by default) with a draggable gate
  region that updates the frequency response in real time.
- **Geometry-assisted gating.** Added a **Geometry Helper** inside **Gate ▾**
  (mic distance and nearest-boundary distances in `m` or `ft`) that calculates
  the first-reflection arrival time and applies the matching gate in one click.
- **Trace Arithmetic.** Added **Math…** to the Measurements list sidebar for
  `A − B`, `A + B`, RMS average, dB average, power sum, magnitude sum, invert,
  scale, and offset (with optional 1 kHz normalization and log-frequency grid
  alignment).
- **Measure toolbar polish.** Reflowed the Measure plot controls into two clean
  rows and tightened sidebar reorder buttons to `↑` / `↓` so nothing clips at
  1280×800 in Light or Dark themes.

## [0.6.0] - 2026-12-20

A major interface overhaul that simplifies FastGraph into a calm, modern
precision instrument with a unified measurement workspace.

### Highlights

- **Unified Measure workspace.** Measure and R&D are combined into one
  workspace with a collapsible left **Measurements, Groups & Notes** sidebar
  (`List` button or `L`). Each kept measurement is added directly to the list,
  multi-measurement queues automatically group together, and each row's **Show**
  and **Var** checkboxes toggle traces and shaded variation bands directly on
  the main graph. The **Clear All** button has been removed in favor of
  managing items from the list and **Undo**, and a new **Bounds** toggle turns
  preference bounds on or off right in the plot controls bar.
- **Redesigned top navigation and left-sidebar Curator.** Primary navigation
  is now a clean **Measure | Curator** switcher on the left, with live
  headphone/rig metadata, **Inputs**, **Bluetooth**, **Automation**, and
  **Settings** on the right. Curator's layer and view inspector now sits on the
  left to match Measure.
- **Updated shortcuts, Settings, and Automation.** Removed stale R&D tab
  shortcuts and renumbered the four tabs to `Shift+1`–`Shift+4` (with `L` to
  toggle the Measurements List). Removed the retired **Confirm before clearing
  measurements** checkbox in Settings and renamed **R&D Sessions** to **List
  Sessions**. Updated Automation triggers/actions/conditions and the built-in
  guide with `measure_bounds` and `list_*` actions (while keeping legacy
  `rnd_*` automation files loadable), and added `measure bounds on|off` and
  `preference_bounds` to the console.
- **Delta view across every two-channel viewport.** In two-channel mode, delta
  view now replaces the averages of both bottom channels and the combined
  viewport with each one's measurement − target, and the pane titles say Delta.
  Delta panes use the same pinned ±12 dB window as the single-channel delta
  view and take priority over the Variation band. Exported averages keep
  carrying the raw measurement, as before.
- **Crossed two-channel routing detection & Swap L/R inputs.** Two-channel
  measurement now records both ear inputs on every stage and checks the
  routing. A sweep heard on the wrong input (headphone on backwards or ear
  inputs swapped) is reported once as crossed channels instead of a generic
  "no sweep detected" with three pair retries, and loud crosstalk can no longer
  pass as a valid measurement. A new **Swap L/R inputs** option in the Inputs
  panel fixes swapped inputs, and every sweep start logs the selected devices.
- **Clean Light and Dark themes.** Replaced the eight legacy themes (Joel,
  Glow, FastGraph 95, Hackerman 95, Dither) with one cohesive, high-contrast
  **Light** and **Dark** design system. Saved settings from retired themes
  migrate automatically.
- **Curator 4K export and scaling.** Export at HD, 1080p, 1440p, or 4K with
  independent export-only **Trace width** and **Text size** scaling.
- **Distortion overlay.** Single-channel Measure exposes the **Distortion**
  switch for THD and 2nd/3rd harmonic curves on a secondary axis (requires
  >= 20 dB SNR).
- **Safer saves and bug fixes.** Session saves confirm before overwriting the
  resolved canonical path; Compare references and checked sidebar curves
  coexist cleanly; fixed clipped Curator layer rows, wide-screen toolbar
  alignment, blocked-signal toggle rendering, unescaped `R&D` mnemonics, and
  missing-font startup warnings.

## [0.5.0] - 2026-10-01

A reliability and foundation release. The highlights:

- **Measurements you can trust.** Every sweep is checked for integrity in
  every mode, so a silent or noise-only recording is rejected instead of
  drawn; Bluetooth captures recover from weak timing markers; failed
  recordings can be saved for diagnosis.
- **Better signal processing.** Impulse-response windowing, a harmonic
  distortion overlay, band-averaged resampling and an absolute dB SPL level
  mode. Exports now write exactly what the screen shows.
- **Measure sessions.** Save, load and crash-recover a Measure workspace;
  compare against a target or a reference, score the deviation and get a
  parametric EQ suggestion.
- **Present mode.** A presentation window for the Curator with drawing,
  measuring tape, crosshair and laser tools.
- **Population bands.** Variation bands carry the minimum and maximum as a
  faint outer envelope, and a new 1,690-ear in-ear population band is
  included.
- **Safer files and uploads.** Settings, sessions and calibration are
  written atomically with a backup when a file is corrupt; Squiglink uploads
  verify the server's host key and run in the background.
- **Windows.** Saving an R&D session that contains photos works again.
- **Under the hood.** The code was reorganised into small modules, and every
  change is now checked automatically on macOS, Windows and Linux, including
  an end-to-end test that fails if a measured response changes.

### Fixed

- R&D: saving a session that has photos no longer fails on Windows (the photo copy flushed a read-only handle, which Windows rejects).

- Console logging: every console message now goes through Python's standard
  logging (one handler feeds the console and its log file), including worker
  threads, the Curator and Squiglink upload diagnostics. Any ERROR that reaches
  the console, including Curator errors, can now fire the app_error automation
  trigger.
- Audio device, settings and calibration failures that used to be swallowed
  are now logged: device enumeration, level-monitor and sweep errors log a
  warning with the exception, and a settings or calibration file that cannot
  be written logs an error.
- Standard-mode measurements now reject silent or unrelated recordings
  instead of showing a flat 0 dB curve. Alignment confidence is measured as
  peak-to-background of the sweep correlation in every mode (default 6.0),
  with a hard floor on the correlation coefficient and a mid-band noise
  margin; a recording is rejected only when both confidence and margin fail,
  so headphones with strong band-edge rolloff, echoes, and clipped sweeps are
  still accepted. Low SNR warns in the review dialog. A stored 9.0 confidence
  setting from earlier versions moves to the new default once.
- Bluetooth sweeps whose end markers are degraded by codec smear now use the
  sweep-correlation fallback with a warning instead of failing. Only a
  reversed marker order blocks the fallback, and every Bluetooth failure now
  reports SNR and signal-margin diagnostics.
- Test suite: Qt deferred deletes are flushed between tests, so the suite no
  longer slows down quadratically (the slowest file went from 258 s to 16 s).
  The theme controller skips re-applying an unchanged stylesheet.

- Measure queue: a terminal sweep error, a manual Fail, Cancel Queue and
  Clear All now reset the whole queue state, so no phantom queue remains and
  a manual Fail restores the retry budget. Device-unavailable errors are
  terminal in Two Channel mode instead of prompting three pair retries. The
  keyboard shortcut, console and automations can no longer start a queue
  while Channel Balance is active. Device changes no longer re-select
  devices mid-queue. Closing waits for a running sweep or upload and asks
  before discarding kept Measure curves.
- Settings, calibration and automation files are written atomically; a
  damaged file is backed up and reported instead of silently replaced.
- Squiglink uploads verify the server's SSH host key on first use, time out
  after 20 s, run on a background thread with a cancellable progress dialog,
  and save credentials only after a successful upload.
- Curator: decimal-comma and BOM files import correctly, combined variation
  bands use a proper mixture model instead of percentiles of percentiles,
  PNG exports drop out-of-band
  points and honour the 25 dB/decade lock, brand-mode colours pass the contrast
  guard, Show Names works outside Clean Slate, Remove acts on every selected
  layer, layers can be reordered, and combined layers show STALE when a
  source changes.
- Release builds run the test suite first, upload assets one at a time (the
  Windows zip name broke the old upload), publish SHA256SUMS.txt, and
  install from a pinned requirements.lock.
- R&D: saving a session never deletes photos that belong to another
  session, and Save As asks before replacing a file; crash recovery survives
  a failed generation rotation and reports sessions saved by a newer
  Fastgraph instead of quarantining them; View 2 honours a grouped
  measurement's own checkbox; measurements cannot be dropped onto other
  measurements; Remove acts on every selected row; group rename keeps text
  in parentheses; HRTF files are cached instead of re-read on every redraw.
- Automation: the editor keeps the condition operator and values and the
  confirmation flag when an automation is re-saved, Duplicate no longer
  blanks the source, triggers that fire while another automation runs are
  queued instead of dropped, and `console_command` steps that start
  measurements or exports ask for confirmation like the direct actions.
- Audio: level meters no longer emit Qt signals from the PortAudio callback,
  and device enumeration runs on a background thread and pauses during a
  queue, so the interface no longer hitches every 1.5 seconds.

### Changed

- The branded mode is no longer part of the public app. A private brand
  package plugs in through `dms/branding.py` (`FASTGRAPH_BRAND_PLUGIN`);
  without one, Settings shows no brand toggle. The mode is a plain toggle,
  with no password, and its setting is stored as `brand_mode`.
- Code conventions: the default 1/48-octave smoothing and the analysis grid
  use named constants, measurement failure and warning reasons are string
  enums (saved files and dumps keep the same text), module-only helpers are
  private, long UI builders are split into sections, and ruff now enforces
  function size and complexity limits. Internal only.
- Frequency responses are now computed through an impulse-response window
  (deconvolution, circular window with tapers, transform back). The result
  matches the previous method within 0.07 dB on a linear system and keeps
  the headphone's decay while rejecting harmonic distortion products.
  Per-sweep resampling to the log grid averages the power within each cell
  instead of sampling single FFT bins.
- Exported averages and Squiglink uploads now contain the curve shown on
  screen, smoothed at 1/48 octave; the file header says so.
- Population-HRTF variation bands combine measurement and compensation
  spread in quadrature instead of pairing the widest percentiles. The
  unreachable `hrtf_variation_combination = "worst_case"` option has been
  removed, and the key is dropped from saved settings once.
- Bluetooth mode's standard-profile fallback now restores a start alignment
  confidence minimum of 6.0, matching the new default, instead of 9.0.
- Export All writes the same average curves as Export Average: smoothed at
  1/48 octave, with the smoothing and level recorded in the header.
- R&D measurement exports record the R&D smoothing and any vertical offset
  (`* Offset: <x> dB`) in the file header.
- Variation exports record the level mode (1 kHz reference or calibrated dB
  SPL) in the header, the same way average exports do.
- Removed dead and legacy code paths: unused helpers and widgets (the old
  session dialog, theme toggle and chirp marker among them), the unwindowed
  frequency-response and point-sampled resampling paths, the `AppState`
  mirror of the measure queue's states, and several one-line wrappers.
- Duplicated helpers now have one home each: atomic session writes
  (`file_io`), crash recovery for Measure and R&D (`dms/recovery.py`), the
  shared log grid and 1 kHz lookup (`processing.log_grid`, `value_at`),
  TXT parsing including six-column HRTF files (`curator.parser`),
  `SessionData.from_dict`, and the REW export writer. Interpolation uses
  `np.interp` instead of scipy's `interp1d`; outputs are unchanged to
  within 1e-12 dB.
- A reference layer whose file does not reach 1 kHz is now rejected with a
  message instead of being anchored on its nearest end (target curves still
  anchor that way, with the existing warning).
- Combined Curator variation bands use exact normal quantiles, which moves
  them by about 0.0001 dB.
- R&D exports take blank headphone fields as blank instead of writing
  "Unknown".
- Variation bands are one named type, `VariationBand`, built by
  `processing.percentile_band` everywhere. The Measure, R&D, HRTF and
  Curator code previously passed the five percentiles in two different
  orders. Band values are unchanged.
- Graph helpers now have one home each: variation and preference-bounds
  drawing, plot setup, frequency ticks and markers, and the dither band
  (`dms/graph_display.py`); the brand-or-theme colour choice and colour
  mixing (`theme.colors_for`, `theme.mix_colors`). Theme tokens moved to
  `dms/style_tokens.py`, so Curator image export no longer loads UI
  modules. Graphs look the same.

### Added

- Continuous integration: lint, mypy and the test suite on macOS, Windows and
  Linux now run on every push and pull request (`.github/workflows/ci.yml`),
  and release builds reuse the same checks. A golden end-to-end measurement
  test runs first and fails when a change alters a measured frequency
  response.
- Present mode: a standalone Curator window for live presentations (the
  **Present…** button in the Curator, `python main.py --present`, or a
  `FASTGRAPH_MODE=present` build) with freehand drawing, a snapping measuring
  tape, crosshair readout, laser pointer, keyboard layer control, a 1920x1080
  preset and copy-to-clipboard. Annotations are not saved.
- Variation bands now carry the population minimum and maximum (P0/P100),
  drawn as a very faint outer fill in Measure, R&D, Curator and PNG exports.
  Variation exports append P0 and P100 after P90 (older readers of the first
  six columns are unaffected); bands and files without them look and export
  exactly as before.
- Measure: a Distortion toggle between the plots draws THD, H2 and H3
  relative to the fundamental on a right-hand axis when the sweep's SNR is
  at least 20 dB, and the review dialog reports THD over 100 Hz to 10 kHz.
- Measure: a Level selector for 1 kHz reference or absolute dB SPL using
  the input device's SPL calibration and the output level.
- Measure sessions: a Session menu saves and loads `.fastgraph-measure.json`
  files holding the kept sweeps or pairs with their diagnostics, the
  headphone metadata, the HRTF selection and the level mode, so a sitting
  can be reopened and re-exported later. Unsaved work is marked in the
  window title, the close prompt offers Save, and a crash-recovery copy is
  kept like the R&D one. Settings gains a default session folder.
- Compare: a Compare menu loads a target curve, shows the measurement minus
  target as a delta view with a 0 dB line, overlays up to three reference
  curves from TXT or session files with a legend, reports a per-band
  deviation score and match percentage in the review dialog and status bar,
  and suggests a parametric EQ that can be copied or saved as an Equalizer
  APO block. Console commands `measure session`, `measure target` and
  `measure eq` drive the same features.
- Frequency axes are always labelled in Hz instead of an automatic kHz or
  MHz prefix.

- Settings: "Sweep Noise Margin Min", "SNR Warning Below", and "Save failed
  recordings for diagnosis". Saved dumps can be replayed offline with
  `tools/replay_failed_recording.py`.
- Settings: "Squiglink host keys" pinning (`squiglink_host_keys`) and
  "Confirm before discarding kept measurements".
- Diagnostics summaries include the sweep correlation peak, the next-best
  alignment ratio, the mid-band level above noise, and sweep coverage by
  tenth.
- HRTFs: "5128 IEM Population Average (1690 ears)" band built from 1,690
  blocked-canal ear curves (HUTUBS, ARI, SONICOM, Sound Sphere 2) moved to
  the 5128 eardrum with the ISO 11904-1 canal transfer, with a 0.06-octave
  canal-resonance spread, and carrying P0/P100 extrema columns alongside
  P10-P90. `tools/build_population_hrtf.py` regenerates it.

### Notes

- The all-modes enforcement, non-finite sample guard and several persistence
  ideas are adapted from GoldenSound's pull request #9 with thanks.

## [0.4.2] - 2026-08-29

### Added

- Added Two Channel measurement to the Measure tab. Each queue item now captures
  channel 1/L and channel 2/R as one pair with explicit input and output routing.
- Added Combined and Separate two-channel result layouts. Separate mode routes
  exports and transfers through the selected L or R viewport. Combined mode uses
  the power mean and the `BOTH` file label.
- Added Channel Balance with synchronized L/R and L-minus-R scopes, live RMS
  values, and a continuous sine or band-limited square generator.

### Improved

- Added one shared 1 kHz pair offset. The offset preserves the L/R level
  difference while it places the pair's power mean at 0 dB.
- Kept separate single-channel and two-channel Measure workspaces in memory.
  Undo and Clear All now operate on the active workspace.
- Added theme-aware two-channel plot panes for all standard themes and brand
  mode.
- Replaced the two-channel mode switch with a themed segmented control for
  Frequency Response and Channel Balance. Each segment keeps its full label.

### Fixed

- Prevented Dither button labels from cutting off at the left and right edges.

## [0.4.1] - 2026-08-14

### Added

- Theme choices in Settings: Default dark, Default light, FastGraph 95,
  FastGraph 95 Dark, and Hackerman 95.
- A registered theme definition system so future themes can provide their own
  colors, typography, geometry, motion, graph palette, and renderer family.
- FastGraph 95 interface surfaces, classic buttons, tabs, fields, menus,
  dialogs, and dither details.
- FastGraph 95 Dark and Hackerman 95 variants. Hackerman 95 uses charcoal
  interface surfaces with selected neon-green controls and multi-color neon
  graph traces.
- Stepped graph rendering for the 95 themes. It preserves the measured curve
  while giving the display a fine retro step appearance.

### Improved

- Kept graph backgrounds and trace palettes readable in every theme, including
  black graph fields in Hackerman 95.
- Changed the 95-theme level meter to a segmented progress-bar display.
- Made headphone metadata available from a menu that matches the Inputs menu.
- Updated Curator exports with theme-aware graph styling and corrected bottom
  text spacing so labels do not cut off.

### Fixed

- Prevented Curator export legend names from being shortened with an ellipsis.
  Each legend column now expands to fit its longest complete layer name.
- Prevented Linux PipeWire startup and calibration crashes by opening only
  enough input channels to include the selected channel.

## [0.4.0] - 2026-08-08

### Added

- Local R&D crash recovery with two active generations, deferred bundles,
  attachment recovery, startup restore choices, and normal-close dirty checks.
- Measure-to-R&D transfer for one average or a grouped set of kept Var curves.
- A Curator brand-mode Clean Slate export with only the graph, brand logo, and optional
  layer names.
- Collapsible Curator controls with stable list and panel scroll positions.
- A display-independent 50/50 R&D splitter default with a saved user ratio.
- A shared animated Inputs panel that makes device controls available from
  every main tab.
- A responsive Measure queue bar above the top viewport, with device controls
  removed from the old sidebar.
- A brand-mode Measure batch that exports `RAW AVG`, `COMP AVG`, `RAW VAR`, and
  `COMP VAR` without changing the active graph state.
- Six-column population HRTF support for P10, P25, median, P75, and P90
  compensation data.
- A shared interface style system with mode tokens, modern buttons, compact
  spin boxes, rounded viewports, and a visual style guide.

### Improved

- Expanded the diagnostic console with a persistent rotating log, a system
  report, compact exception chains, and detailed Squiglink SFTP stages. Secret
  values remain redacted.
- Replaced the Measure input bar with a smooth, token-based glow meter. Its
  display animation now softens rise and fall changes without increasing the
  audio sampling rate.
- Moved the Measure queue controls into a responsive bar above the top graph
  and renamed Start Queue to Measure. The level meter, Variation, and HRTF
  controls remain between the two viewports.
- Added a purple Inputs accent for the standard dark theme while keeping the
  standard light and brand mode accents unchanged.
- Removed the translucent curve halo from Curator previews and PNG exports in
  standard and brand modes.
- Improved compact R&D toolbar layout and the surface order for dark, light,
  and brand modes.
- Replaced R&D list toggles with View 1 and View 2 checkboxes, preserved group
  collapse state, and changed the initial workspace split to 50/50.
- Kept the standard dark application backdrop in brand mode while retaining
  brand panel, control, graph, and viewport colors.
- Added brand-mode Curator poster layout, metadata controls, font checks, access
  control, and 3840x2160 export.

### Compatibility and Safety

- Manual R&D saves now use atomic JSON replacement and share the recovery
  persistence path.
- Existing two-column HRTF files remain supported.
- Standard mode keeps Squiglink upload and adds password-safe connection
  diagnostics to its console.
- Curator brand-mode image exports keep the existing canvas and brand
  colors.

### Notes

- This release covers all user-facing changes since v0.3.5.
- Release packages are built for Apple Silicon macOS, Windows x64, and Linux
  x64.

## [0.3.5] - 2026-07-19

### Added

- R&D workspace for documenting measurements, HRTF options, and reference photos.
- Curator graph workspace with parsing, transformations, bounds, export, and presentation controls.
- Automation builder and application command console.
- Persistent light and dark themes, plus measurement-workflow refinements.
- Linux build script and packaged Linux application folder.

### Improved

- R&D session HRTF handling, photo controls, and workflow integration.
- Curator exports and graph presentation workflows.
- Windows, macOS, and Linux packaging paths.
- Fastgraph's shared app icon, now using colored analysis traces.

### Notes

- This release covers all user-facing changes since v0.2.6.

## [0.3.4]

The R&D tab now includes a between-viewport smoothing control with `1/48`,
`1/24`, `1/12`, `1/6`, and `1/3` options. The selected smoothing applies to R&D
plotting, TXT export, and Send to Curator while leaving saved raw session curves
unchanged.

R&D also adds bottom-viewport Delta Mode. When enabled, the first bottom item is
used as the reference and later bottom-visible measurements or Var bands are
shown as deltas from that reference. The top viewport remains normal.

The R&D measurement list now has a more obvious vertical scrollbar and supports
measurement multi-select. Ctrl/shift selection can be used to pick measurements,
and New Group moves the selected measurements into a new group in visual order.

## [0.3.3]

R&D session HRTF selections now save both the original file path and the HRTF
name. When a session is opened on another machine or install folder, Fastgraph
tries to reconnect the selection to a matching file in the current `HRTFs`
folder. If an HRTF is still missing, the R&D status line and row dropdown show
that clearly, and export/Curator transfer is blocked until the row is changed to
an available HRTF or `None`.

R&D **Var** behavior is stricter: when a group has **Var** enabled, its original
traces are hidden even if there are not yet enough measurements to draw the
band. The status line reports that the group needs at least two measurements.
The group **View 2** checkbox continues to show the full group in View 2.

## [0.3.2]

R&D groups now draw **Var** with the same confidence-style band used by Measure
and Curator: p10-p90 outer fill, p25-p75 inner fill, and a median line. When a
group's **Var** is active, the band replaces that group's individual traces in
that viewport. Multiple visible group variation bands use distinct colors.

The R&D tab also adds top-of-viewport preference bounds, an importable custom
session target with its own dB offset, row-level Curator-style dB offsets for
measurements and groups, and a default HRTF dropdown next to the R&D Measure
button. Group and measurement offsets are additive, so a group can shift a whole
prototype set while individual measurements can still be fine-tuned. New R&D
measurements inherit the default R&D HRTF selection when they are kept.

R&D session saves include the new offset, target, HRTF, and preference-bounds
state. Older R&D session files still load with offsets set to `0 dB`, no target,
and bounds off.

## [0.3.1]

Fastgraph now includes an **R&D** tab for exploratory single-sweep measurement
sessions. R&D measurements are kept as individual named entries with metadata,
input/channel identity, notes, milestone flags, per-measurement HRTF selection,
View 1 visibility, and View 2 visibility. Measurements can be organized into
named groups with group notes, view checkboxes, milestone marking, and optional
group variation bands.

R&D group variation follows the viewports where the group is visible.
**View 1** and **View 2** control group visibility in each viewport. **Var**
adds the variation band only to those active group viewports. R&D sessions can be saved
and loaded as `.fastgraph-rnd.json`
files; Settings includes a default folder for those session files.

Selected R&D measurements and groups can also keep photo notes. Use **Capture**
to take a webcam photo or **Import** to attach an existing image, then click a
thumbnail to view, caption, or remove it. Photos are saved as compact JPEGs in
a sibling `<session-name>.attachments` folder, so move or copy that folder with
the `.fastgraph-rnd.json` file when sharing a session.

R&D exports operate on the selected measurement or group. Measurements export as
TXT, groups with variation enabled export as variation TXT, and selected
measurements or group variations can be sent directly to Curator.

## [0.3.0]

Fastgraph now includes **Curator**, a graph image generation tool for comparing
headphone frequency-response and variation-band measurements and turning them
into presentation-ready graph images. Curator lives between the Measure and
Automation tabs, shares Fastgraph's HRTF library and theme, and reports its
actions to the same diagnostic console.

The Measure tab can send its current average or variation view directly to
Curator. The transferred layer receives an editable 1 kHz offset so it sits at
0 dB without changing the source data or frequency-response shape. Any active
HRTF remains selected and can be changed or removed in Curator.

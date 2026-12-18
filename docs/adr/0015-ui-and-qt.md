# 0015. UI ownership, redraw, and interaction decisions

**Qt objects have explicit owners.** A theme controller is not parented to the
`QApplication`; the window or `main.py` keeps it alive, avoiding process-lifetime
controllers in tests that create many windows. A stylesheet is reapplied only
when it differs because Qt re-polishes every live widget even for an unchanged
sheet.

**Plot items have explicit ownership.** The distortion overlay lives in its own
`ViewBox`, and target/reference items live outside the ordinary extra-item list,
so a plain redraw does not detach or destroy them. Legends are created once and
reused: pyqtgraph re-anchors a `LegendItem` inside `setParentItem()`, and detaching
it would raise. Overlay legends are parented to the overlay view so they hide
with it. Target and reference pens are contrast-corrected against the plot
background and rebuilt for a new theme.

**Delta view is not a response view.** Sweeps and variation bands have nothing
to describe against a target, and target or absolute-reference lines do not
belong on that scale. The response aspect lock is released for delta view. A
full reset also clears comparison layers; the window immediately re-pushes the
target and references that are still loaded so the user's choices are not lost.

**The Measure graph has one scale.** Sweeps, the average, and the sweep awaiting
pass/fail share a scale, so applying HRTF to the average also applies it to those
curves. The pending sweep survives redraws until Keep or Fail. During review the
pending sweep's analysis is shown; afterwards the most recently kept sweep's
analysis remains visible. Undoing a measurement clears the overlay for the sweep
being undone. Default framing is a 30 dB window around 0 dB, shifted upward when
peaks exceed the top; both ranges are set together so the aspect lock widens the
level window instead of cropping frequency.

**Theme and presentation behavior is deliberate.** Present mode keeps the live
plot and brand colours. The presenter panel retains several layer rows, and an
empty graph cannot latch an ON toggle. Export names carry the actual canvas,
including a brand poster's size, and save dialogs start at the last export folder
or home rather than an arbitrary native-dialog root. The presenter combo releases
focus so single-key shortcuts continue to work.

**Automation and R&D interactions protect saved structure.** Every automation
step field has its own column; sharing a column between condition and step values
used to rewrite files on the first save after loading. An automation source keeps
its own id so blanking it cannot create a second file under a new identity.
Photo captions are applied before removing one photo so another photo's caption
is not lost. R&D drops land between rows, never on one: dropping onto an item
used to nest a group inside a group and empty it. Measurements may be dropped on
a group, but group-on-group drops are moved back to the parent with a warning
because the session model has no nested-group representation. View 2 honours
both the group's and the row's own checkboxes. Group count suffixes are stripped
only when they are the trailing ` (3)` form, preserving names such as
`Prototype (v2)`.

**Device refreshes do not disrupt active work.** Enumeration runs on the poller's
thread and reports only a changed device set. A device that disappears during a
sweep, pair, or open review ends the queue. Devices are not re-selected under a
running queue or review; refresh happens when the window returns to idle.

The theme's monochrome and borderless variants are intentional visual modes, not
missing colours or missing borders. Saved theme keys remain `dark` and `light`
so existing settings continue to work.

**Startup and redraw timing are controlled.** Without a `QApplication` there is
no font database to query, and the heading-family choice is not cached so the
first call after startup still resolves. Curator is made visible before its
reveal animation because some Qt platforms defer animation paints for hidden
tabs. Settings warnings are deferred until a drawn window exists rather than
blocking construction. The Measure guard lives in the controller because the
button, keyboard shortcut, console, and automations all reach it.

**Display and export stay aligned.** Export Average, Export All, and Squiglink
use the same smoothed curve and header as the bottom viewport. In dB SPL mode,
the shared 1 kHz anchor would discard the calibrated offset; average and both
channels retain their absolute levels. An uncalibrated SPL selection falls back
to reference mode with one status note rather than a note after every sweep.
Dither fills are stepped as a group while plain edges are stepped individually.

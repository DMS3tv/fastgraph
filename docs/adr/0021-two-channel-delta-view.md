# 0021. The two-channel delta view covers every bottom viewport

**Delta view replaces every bottom viewport's own average**, not just the
active channel's (issue #26). Channel 1, channel 2 and the combined pane each
show that viewport's measurement minus the target, because a delta view that
silently mixed deltas with averages across panes invited side-by-side
comparison of different quantities. The top viewports keep drawing the kept
sweeps, matching single-channel mode, where delta only ever touches the bottom
plot.

**A delta pane says so.** The pane titles switch from "… Average …" /
"… Variation …" to "… Delta …" whenever a delta curve is drawn, and a delta
pane never claims to show a variation band: delta wins over the Variation
toggle, exactly as in single-channel mode.

**Delta panes use the single-channel delta geometry** (ADR 0006): the 25 dB
per decade aspect lock is released and the window is pinned to ±12 dB around
an emphasized zero line, then restored on the next non-delta redraw.

**Target and reference layers stay hidden during delta**, in both modes. The
two-channel panes never drew them, and the single-channel plot already hides
them while delta is on, so the consistent state is "delta view shows the
difference, nothing else".

**Exports keep carrying the raw average.** Export Average writes the
smoothed measurement, never the delta, in both modes — the same contract
single-channel delta view already had — and the bottom-plot image export
captures whatever the pane shows, delta included, with no special handling.
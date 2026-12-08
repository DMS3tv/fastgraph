# 0001. The Curator poster is laid out once in reference units and scaled

The poster is designed at 1920 x 1080 and drawn with a single painter
transform, so a 4K PNG is the same layout with twice the pixels rather than a
re-flowed one.

**Why.** Re-flowing the layout per canvas means every canvas size is a new
layout to test, and the axis moves between them. Scaling once makes the plot
rectangle, the grid and the data provably identical at every size, which is
what lets one test cover the family.

**What it rules out.** A canvas whose aspect is not 16:9 is filled in reference
units instead of being re-laid-out, so a non-16:9 export keeps the proportions
rather than inventing a new arrangement.

**The two weights on top of the canvas scale.** Trace width and text size scale
geometry, pen width and type together, because a scaled painter already does all
three crisply. They are deliberately the *only* weights offered: nothing may
move the axis or the plot rectangle, so a heavier poster is the same picture at
a different weight.

**Collision policy.** A larger text size can make neighbouring tick labels
touch. The grid lines and the plot never move; only a label that would collide
is dropped, and the drop is decided by measured overlap, not by a fixed count,
because the surviving set depends on the runner's font metrics.

**Footer.** A long footer steps its size down towards the default rather than
being clipped, and never below the default, so today's posters are unchanged.

**Brand mode.** A brand lays its own poster out from the canvas size and owns
the typography, so it is handed device coordinates untouched and the export
weights are hidden. Extending the weights to a branded poster means passing a
style into `Brand.draw_poster` and updating the plugin in the same change.

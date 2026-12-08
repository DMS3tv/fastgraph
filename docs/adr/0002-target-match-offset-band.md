# 0002. Target matching anchors on a band, not on 1 kHz

The level offset between a measurement and its target is taken over 200 Hz to
2 kHz rather than from the single 1 kHz sample.

**Why.** Target matching is conventionally judged with the midrange lined up.
The bass and the top octave are exactly where headphones legitimately differ,
and anchoring on one sample lets a single noisy point rotate the whole verdict.

**What it rules out.** A one-point anchor, however convenient. `1 kHz` remains
the *normalization* reference for a response curve; it is not the comparison
anchor.

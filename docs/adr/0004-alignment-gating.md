# 0004. How a sweep alignment is gated, and what falls back

**The gating confidence is peak-to-background.** Peak-to-next-best is reported
but never gates: a valid sweep with a strong secondary arrival — an echo, a
reflection, a codec re-sync — scores close to 1.0 there, identical to silence,
so gating on the minimum of the two rejected good sweeps.

**A rejection needs two failures.** A recording is only rejected when both the
noise margin and the alignment confidence fall below their minimums. Each
metric alone has valid-measurement counterexamples; the pair does not.

**The peak-correlation floor is hard and not user-configurable.** Silence, hum,
tones and unrelated signals sit at 0.04 or below; valid sweeps sit at 0.39 or
above. The floor sits in that gap.

**Bluetooth gets a marker fallback, with one hard exception.** Codec clock
stretch can decorrelate the sweep while the coded marker still locks, so a
successful start-marker lock is accepted on its own. A *reversed* marker order
is different: the recording is not what was played, so nothing downstream can
be trusted and the fallback is blocked outright. Weak chip agreement or a small
identity margin only means the markers are unusable for timing, which is what
the fallback exists for.

**The reported confidence is never inflated** to hide a fallback decision. The
raw value stays in diagnostics and the zeroed one routes the caller.

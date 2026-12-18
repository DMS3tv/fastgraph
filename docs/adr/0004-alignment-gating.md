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

**The settings thresholds have distinct jobs.** Start alignment confidence and
the middle-band noise margin are both required to reject a recording; either
alone has valid-measurement counterexamples. SNR below its threshold warns but
never rejects. The normalized peak-correlation floor is hard and not
user-configurable, and zero disables the corresponding optional check.

**The recorded tail is separate from the aligned sweep.** The aligned recording
stays exactly sweep-length; analysis that needs the decay concatenates the
post-sweep tail. Bluetooth fallback SNR uses marker-aware noise windows so its
integrity metrics remain comparable with the other paths.

**A reversed marker order is different from a weak marker.** Weak agreement or
a small identity margin makes the markers unusable for timing and permits the
sweep-correlation fallback. A reversed order blocks that fallback outright. The
raw marker confidence remains available in diagnostics when confidence is
zeroed for routing.

**The fallback thresholds are based on observed failure modes.** Real Bluetooth
diagnostics have a median SNR around 16 dB, and the former 18 dB floor made the
fallback unreachable in practice. The deconvolution-free normalized correlation
is used instead of the old raw time-domain dot product because headphone phase
response defeats the latter. The confidence values in settings are separated
from the hard correlation floor so rolloff at the band edges does not make a
valid headphone measurement unmeasurable.

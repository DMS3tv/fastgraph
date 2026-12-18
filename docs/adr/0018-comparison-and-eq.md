# 0018. Comparison grids and EQ conventions

**Suggested peaking filters use a 48 kHz design grid.** Equalizer APO, AutoEQ,
and common convolution hosts assume 48 kHz; a bell's response depends on sample
rate through bilinear frequency warping near Nyquist. The shared analysis
abscissa is read-only because several callers hold references to the same
module-level singleton.

**Partial target files are clamped, not extrapolated.** A partial file is anchored
on its nearest end, deliberately keeping the edge value rather than inventing a
new slope. The target-match band and deviation-score band are recorded separately
in ADRs 0002 and 0003.

**EQ suggestion has a stopping rule and a final normalization.** Filters stop
when one buys less than 0.1 dB of residual RMS improvement. After choosing a gain,
the shape is re-normalized at the gain actually used. Negative zero is collapsed
so formatting does not expose a meaningless `-0.0`.

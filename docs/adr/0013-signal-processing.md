# 0013. Signal-processing grids, windows, and extrema are contracts

**The analysis grid is shared and stable.** Curves use 1,200 log-spaced
points from 20 Hz to 20 kHz, with an exact 1 kHz reference point. The default
fractional-octave smoothing is 1/48 octave. Callers must not silently substitute
another grid or smoothing value when comparing exports and displays.

**Percentile inputs are converted before combination.** The named normal
quantiles for the 90th and 75th percentiles convert percentile columns to
sigmas; independent spreads are then combined in quadrature. The extrema are
stepped with the percentiles so their columns stay aligned.

**The sweep and its window have a defined shape.** The Farina log-sweep phase
and cosine fades avoid clicks. Deconvolution uses a circular impulse response;
the linear-peak search span, harmonic-window span, refinement allowance, and
post-peak ceiling are deliberate bounds. Tapers must not meet in the middle.
When there is nothing to window against, the whole circular response is returned
so the spectrum remains the plain deconvolution.

**Distortion windows are refined at the measured packet.** The analytic packet
position is exact only for an ideal sweep, so the refinement searches the real
packet peak. One extra order supplies the right-hand neighbour needed to measure
the highest requested packet's window. Where only silence follows the linear
response, the distance to H2 is mirrored on both sides.

**Band edges are masked rather than allowed to create false distortion.** An
order above the configured fraction of the harmonic band limit is reported as
NaN. The last few percent before the sweep top or Nyquist are masked because the
window taper and band edge otherwise read as a spurious rise.

**Population extrema are compensation inputs, not another spread.** Minimum and
maximum values are shifted by compensation and are never combined as though they
were independent percentile data.

The RMS average is calculated in linear power space, not by averaging dB values.
The log grid replaces the nearest reference point with the exact reference and
guards the ordering after that replacement.

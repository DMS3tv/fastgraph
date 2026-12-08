# 0005. Population spreads combine in quadrature

Independent spreads are added in quadrature, not by summing.

**Why.** Two independent sources of variation do not add linearly; the
combined standard deviation is the root of the sum of squares. Percentile
columns are converted to a sigma through standard-normal quantiles for that
reason, which is why those constants exist as named values rather than as
literals inside the combination.

**What it rules out.** Percentile-of-percentiles. Taking the 90th percentile
of a set of 90th percentiles is not the 90th percentile of the combined
population, and the error is large enough to matter: the wrong method produced
a visibly narrower band than the same data measured directly.

The pooled minimum and maximum are the outermost of every layer's, and only
when all layers carry them; they are stepped with the percentiles so they stay
aligned, and they never narrow a band.

# 0014. Curator data keeps population, parsing, and provenance semantics

**Population bands retain five values.** Offsets, HRTF compensation, and
smoothing apply to the minimum and maximum as well as the percentiles, but
`bands()` remains five-wide. A mono HRTF has no spread of its own. When layers
are pooled, the minimum and maximum are the outermost of every layer's values,
and only when every layer carries them; they never narrow a band.

**A combined layer carries its source provenance.** The source signature is a
snapshot of each source layer's inputs when the combination was built. The row
can therefore show when a combined layer no longer matches its sources instead
of presenting a stale combination as current.

**Curator text parsing is locale-aware without becoming ambiguous.** Tabs,
semicolons, and whitespace split fields first so a comma can be tested as a
decimal separator; commas become delimiters afterwards. A comma between two
digit runs denotes a decimal-comma number. A decimal-comma locale that also uses
commas as delimiters can leave a hanging delimiter, which is removed from each
token. A single value such as `100,0` is ambiguous and is read as a decimal comma
only when the line still yields at least two columns that way.

**Unordered multi-column rows are not percentile data.** Six or more columns
that are not ordered percentiles, such as a REW distortion export, are read as a
plain response. Frequencies no layer covers use every layer's edge-held value;
they are not extrapolated into a new curve.

**Population construction preserves provenance and measured skew.** Input header
keys are copied to the output for provenance. A ponytail input has no extrema, so
its P10–P90 envelope is the available band. Input offsets are widened from the
median by `sigma / sigma_bc`: this equals median ± Z·sigma for a symmetric input
while retaining the measured skew of an asymmetric one.

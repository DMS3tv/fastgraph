# 0012. The golden measurement is a byte-level contract

One test drives the real pipeline — recording, alignment, frequency response,
averaging, display curve, export — against a fixed synthetic input and compares
the exported text to a stored reference.

**Why.** Every stage of the pipeline rounds, resamples and averages. Rounding
and resampling changes are invisible to unit tests and very visible in an
exported file, so the contract is the exported bytes, not the intermediate
arrays.

**What it rules out.** Regenerating the reference to make a change pass. The
reference is regenerated only deliberately, and a change that moves it is a
change to measured output and is reviewed as one. Tolerances are one unit in
the exported sixth decimal plus float slack for parsed text, because numpy
builds on other platforms differ in the final bits.

**Test comments that state the rule rather than a fixed set are deliberate.**
Which tick labels survive the collision guard, for example, depends on the
runner's font metrics, so the test asserts the rule and not a count that would
only pass on one machine.

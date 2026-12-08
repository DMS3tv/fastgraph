# 0006. The plot's aspect lock and the distortion axis never move

**The response plots are locked at 25 dB per decade**, so a decade across the
frequency axis is the same height as 25 dB up the level axis. A reader can
compare two curves by eye without re-reading the scale.

**The lock is released in delta view.** A difference curve is not a response
curve; forcing the response aspect onto it would rescale the frequency axis to
fit a quantity that has no response shape.

**The distortion overlay's axis is fixed**, well below anything a real
measurement resolves at the bottom and at 10 % THD at the top, because an axis
that moves under the reader makes two sweeps incomparable. The overlay lives in
its own view box so its items are tracked separately from the response items a
redraw clears.

**Distortion is drawn dashed and thin** so it never reads as another response
curve, and the target curve is thin and dashed behind the average so it never
competes with the measurement; reference layers are thin but solid, because
they are measurements too.

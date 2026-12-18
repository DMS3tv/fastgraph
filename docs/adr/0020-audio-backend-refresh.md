# 0020. The audio backend refresh has a narrow error contract

**The refresh is allowed to use sounddevice's private `_terminate()` and
`_initialize()` pair.** sounddevice 0.4.6 exposes no public API that makes
PortAudio rescan devices, and some host APIs cache the device list for the
lifetime of the PortAudio instance. The private pair is the only mechanism,
so `refresh_audio_backend()` keeps it, guarded by a `callable()` check that
turns a future rename or removal into a logged skip instead of an
`AttributeError`.

**Only `sounddevice.PortAudioError` is converted to a `False` result.** A
PortAudio failure is an expected audio condition: the function logs the
error, the sounddevice version, and the PortAudio version, and returns
`False`. Every other exception is treated as a bug in this code or in
sounddevice and is allowed to propagate. A broad `except Exception` around
the private calls hid exactly the failures the contract exists to surface
(issue #23); re-adding one would silently reverse this decision.

**A failed reinitialize is reported as more than a skip.** `_terminate()`
and `_initialize()` are guarded separately. If terminate succeeded but
initialize failed, PortAudio is left TERMINATED and subsequent audio calls
will fail; that case logs at ERROR level and says so explicitly, so a
`False` result from a dead backend can never pass for a harmless skip. The
caller (`manual_refresh_devices`) surfaces a non-`True` result to the
status bar instead of pretending the refresh succeeded.

**Diagnostics never affect the result.** The PortAudio version lookup is
best-effort and falls back to `"unknown"`, because a failed version string
must not change whether the refresh reports success. Its broad handler is
the one deliberate carve-out from the narrow-contract rule above: an
exception escaping the diagnostics helper would replace a clean `False`
result with a crash inside the error path.

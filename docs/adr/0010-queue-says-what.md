# 0010. The queue says what must happen; the window says how

The measurement queue never touches audio, dialogs or plots. It returns a
decision: a new state and a set of effects. The window performs the effects.

**Why.** The transition table is then testable without a window, a device or a
dialog, and every effect the state machine can ask for is enumerated in one
place. It also makes "who cleared this state" a single question with one
answer: `reset()` is the only place sweep-scoped state is cleared, and every
other method delegates to it, so no future transition can leave half of the
state behind.

**A device failure is terminal; a measurement failure is retryable.** Retrying
a device that is gone only repeats the failure, so a two-channel pair is not
offered a retry for it. A PortAudio stream error can be transient — a busy
exclusive-mode device, a hiccup at stream start — so it keeps its retry prompt.
Only a device that is gone or lacks the channel is hopeless.

**A manual Fail restores the retry budget**, because the attempts that produced
a rejected sweep were not timing failures.

**Reset is the single clearing boundary.** Sweep-scoped diagnostics are cleared
before every sweep, including the second stage of a pair; the first channel's
diagnostics have already been parked in `pending_pair_first_diagnostics`. A
terminal error fully resets the queue so no phantom counters survive in the
progress bar or console. Queue effects describe what must happen, while the
window owns the corresponding dialogs, audio operations, and repainting.

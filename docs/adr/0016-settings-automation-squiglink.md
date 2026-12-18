# 0016. Settings, automation, and Squiglink behavior

**Settings coercion happens at load, not deep in a measurement.** Numeric and
boolean keys are selected by their default types rather than by name. This keeps
string settings ending in `_mode` out of boolean coercion and turns hand-edited
or older values into a reported fallback at the boundary. Mapping settings must
remain mappings; otherwise shortcut and host-key lookups would fail later.

**Measure preferences have explicit persistence rules.** The target path is
reloaded at startup when it still exists and dropped when it does not; delta view
and offset mode are remembered like the other Measure toggles. Failed-recording
dumps are written to the app data folder with a JSON sidecar on every alignment
failure so they can be replayed offline. Distortion settings describe a secondary
axis, and absolute dB SPL requires a calibrated input device.

**Automation commands have guarded re-entry and one-pass substitution.**
`export_complete` and `app_error` are not queued when an automation raises them:
queueing would let an automation re-trigger itself indefinitely. `{name}`
placeholders are substituted in one pass, so a value containing another
placeholder is not expanded a second time. Numeric values that began as integers
stay integers in prompts, export names, and comparisons (`3`, not `3.0`).

**Squiglink authentication is ordered around host-key verification.**
`start_client()` completes only the key exchange; authentication is a separate
call so the host key can be checked in between. The TCP socket is opened by
FastGraph with the connect timeout and handed to `paramiko.Transport`, because a
bare `Transport((host, port))` blocks forever on a black-holed route.
`Transport.close()` also closes the socket supplied to the transport. Phone-book entries do not carry terminal
side or unit tags such as L, R, L1, or R2.

**Upload content and credentials follow the displayed result.** Squiglink uploads
what Export Average writes, including its smoothing and header. A Combined
(BOTH) upload is sent as the L side because the service requires exactly one side
and has no combined representation; the `BOTH L` name modifier marks that choice.
Credentials are saved only after a successful upload, never after a rejected host
key or failed authentication. Cancellation sets thread-safe flags directly
because the worker is blocked in `run()` and a queued cancellation could not be
delivered until the upload it was meant to interrupt had finished.

**Trust-on-first-use fails closed.** An absent host-key pin is offered to the
confirmation callback; a caller that forgets the callback rejects the key. Only a
key that actually worked is persisted.

**Prompt waits are bounded.** The Squiglink worker waits long enough for a user
to read a fingerprint but not so long that a lost dialog pins a thread forever.
Releasing a blocked prompt lets the worker loop unwind. The update path remains
non-intrusive: a failed check silently hides the notice rather than interrupting
work, and the release URL is checked again immediately before it reaches the OS.

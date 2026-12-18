# 0007. Threads are waited for or orphaned, never destroyed

**A thread that refuses to join is never destroyed.** Deleting a running
`QThread` aborts the process, so a thread that will not stop is kept in a list
that outlives the widget and is released when the process exits.

**A sweep is joined before the window is torn down.** A live PortAudio duplex
stream at interpreter exit crashes on some hosts, so shutdown aborts *and
waits* rather than firing and forgetting.

**The realtime callback allocates nothing and touches no Qt event queue.** The
audio callback only stores a float; a timer on the thread that owns the monitor
emits it. Signals are never emitted from the callback thread.

**Diagnostics never turn a failure into a crash.** Every diagnostic path is
wrapped, because a crash while explaining a failed sweep destroys the evidence
of the failure.

**The device poller's last guard logs rather than raises**: an escaped
exception on that thread would abort the application.

**PortAudio callbacks do not emit Qt signals.** The callback stores a float;
a timer on the owning thread emits it. This avoids allocation, locking, and Qt
event-queue work in the realtime callback. The same rule applies to the
single- and dual-channel level monitors.

**Polling has a baseline and a safe pause contract.** The first poll establishes
the baseline because the caller already knows the initial device set. A single
boolean assignment is safe from the GUI thread, and pausing holds off hotplug
notification until polling resumes from a fresh baseline. A `QThread` whose C++
object has already been released is not destroyed again.

**Shutdown joins before teardown.** A live PortAudio duplex stream can crash at
interpreter exit, and a Squiglink upload must not leave its `QThread` running
while the window is destroyed. Abort and wait rather than firing and forgetting.
Diagnostic paths must never turn a failed sweep, measurement, or export into a
crash.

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

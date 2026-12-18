# 0008. User files are written atomically and never truncated

**Every file the user authored is written to a temporary file and swapped
in.** A crash mid-write must not truncate a saved session, a calibration, an
automation or a settings file. Settings additionally carry the credentials, so
they are written owner-only.

**A file that cannot be parsed is never moved aside by a read.** Only an
explicit, reported quarantine moves one. A file written by a newer build is
left in place rather than quarantined, so an update can still read it.

**Windows refuses to flush a handle opened read-only**, so the durability check
reopens the temporary file in `"rb+"` before flushing.

**Recovery is scheduled, not immediate.** Snapshotting starts only once the
save-or-discard prompt has been answered, so a snapshot can never overwrite
what the user is being offered.

**Validation happens before the swap.** Measure and R&D writers parse the
temporary bytes back into a session before replacing the real file. An unreadable
file is not necessarily damaged and is never moved aside; an intact file from a
newer build is also left in place so an update can read it.

**Automation files are user-authored work.** They use the process-default mode
because they live in the user's Documents folder and carry no secrets. Settings
are different: they contain encrypted Squiglink credentials and therefore use
owner-only permissions and atomic replacement.

**A degraded recovery snapshot is not a lost newest snapshot.** The newest
snapshot remains safe when only the previous generation could not be kept; the
degraded state clears after a successful rotation. Measure and R&D recovery roots
use separate workspace segments so their snapshots do not collide. Clearing an
already-reviewed workspace does not ask a second save-or-discard question.

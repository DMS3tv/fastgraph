# 0009. Session files carry no machine-specific state

**Runtime-only fields are not serialized.** The path a session was loaded from
or last saved to, and a photo's location in the staging directory, stay out of
the file. A session must open the same way on any machine, and a re-save must
not rewrite paths that belong to the machine that saved it.

The source path is still tracked at runtime, because that is what lets a
Save As avoid deleting the destination's attachments.

**An older file is upgraded in memory.** Anything a file does not carry is
filled in with this version's defaults, so the session is current in memory and
a re-save writes the current schema.

**Photo file names come from the file, so they are basenamed on every write
path**: a crafted `../../` name must never escape the sidecar or the staging
directory.

**Serialized arrays use six decimal places.** That is below the noise floor of
a real measurement and keeps JSON small while retaining the exported precision
contract. Runtime paths and staging locations are not serialized; older files
are upgraded in memory with current defaults so a re-save writes the current
schema.

**Photo identity and capture metadata remain aligned.** A merge that contains
two photos with the same UUID keeps both by assigning the incoming photo a fresh
managed name. Per-capture diagnostics stay beside their curves, while a kept
pair already carries per-channel diagnostics; an imported curve without a sweep
uses an empty metadata slot so the parallel lists remain one-for-one.

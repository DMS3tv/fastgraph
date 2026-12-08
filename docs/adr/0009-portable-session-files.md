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

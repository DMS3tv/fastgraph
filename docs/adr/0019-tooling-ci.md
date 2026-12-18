# 0019. Tooling, CI, and release contracts

**Lint and type-check settings are intentional.** Ruff leaves line length to the
formatter; the `SIM108`, `B905`, and `render_tabs.py` `E402` exceptions are
specific compatibility or readability choices, not blanket suppressions. Mypy
checks the core modules while following imported modules silently.

**Release builds reuse the CI contract.** The release workflow calls the same
check workflow and builds only after those checks pass on the requested ref.
Concurrency is keyed by workflow and ref so a release does not cancel or get
cancelled by a push run. Workflow-level environment is not inherited by called
workflows, so the Python version is repeated in both files and remains CPython
3.14 to match local development and the locked wheels.

**CI tests the dependency ranges, not just the lockfile.** The release build uses
the fully pinned environment, while CI installs the declared ranges to warn early
about a floating upstream release. Linux offscreen tests install the same
X/EGL/ALSA/PortAudio libraries that the packaged app needs. The golden measurement
runs first so a measured-response change is the first clearly labelled failure.

**Requirements have a regeneration contract.** `requirements.lock` is the exact
set installed by all three build scripts and is regenerated only after an
intentional upgrade. The regeneration commands and the need to restore the
header after `pip freeze` are kept here rather than in a generated file. PyInstaller
is pinned exactly because minor releases change bundling behaviour and only that
version is validated. A few platform helpers are resolved by pip rather than
pinned because they cannot be installed on the macOS/Linux runners.

**Signing is not enabled yet.** Enabling macOS signing and notarization requires
an Apple Developer ID certificate in the runner keychain and the repository
secrets. Until then the app is ad-hoc signed; macOS treats each new signature as
a new application and resets the microphone grant. The old commented-out signing
commands are not an implementation to preserve.

**Release assets are uploaded one at a time.** A single wildcard `gh release
upload` command word-splits asset names containing spaces; the loop passes each
asset as one argument.

**Blame ignores formatting commits deliberately.** The repository's
`.git-blame-ignore-revs` lists whole-repository formatting commits. Its usage is
`git config blame.ignoreRevsFile .git-blame-ignore-revs`.

# 0017. Build and packaging constraints

**Linux package names follow the actual release.** Ubuntu 24.04's `t64` and
`time_t` transition means package names differ from 22.04, and each release ships
different `libpythonX.Y` names. The script reads the release and selects packages
that exist on that machine rather than assuming one desktop or CI release.

**Release builds use the lockfile.** `requirements.lock` pins application,
test, and PyInstaller dependencies so release builds are reproducible. It is
regenerated only after an intentional upgrade; its comment header must be
re-added afterwards because `pip freeze` drops it. PyInstaller is pinned exactly
in `requirements-dev.txt` because its minor releases change bundling behaviour
and the packaged app is validated against one version only. CI runs tests in its own job
before building; the build script's `--test` option remains for local builds.
The bare script argument is guarded because `set -u` would otherwise make a
no-argument CI invocation fatal.

**Bundle identity and runtime assets are explicit.** A custom `--name` produces
a different bundle identifier so development and released apps can coexist;
`--icon` selects the square source image. The app folder keeps its display name
while the zip omits spaces for upload and checksum tooling. PowerShell
`Compress-Archive` does not set `$LASTEXITCODE`, so its terminating error is
caught and the zip is checked on disk.

**PyInstaller includes runtime-loaded assets and generated configuration.**
Theme QSS templates live under `dms/stylesheets` and must travel with the app.
An optional brand plugin is bundled only when named at build time. A generated
runtime hook exposes the chosen app name and brand plugin to the window title
without baking them into the source tree. `FASTGRAPH_MODE=present` builds the
standalone presentation app. UPX is disabled because it corrupts Qt DLLs on
Windows and prevents the app from starting.

**Names and suffixes are handled at their actual boundaries.** A packaged build
may have a different app name from the source tree and released bundle. Measure
session names use a two-part suffix, so removing only one `stem` suffix would
leave `.fastgraph-measure` behind.

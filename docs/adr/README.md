# Architecture decision records

Each record here states one decision that is not obvious from the code, why it
was made, and what it rules out. They exist so the reasoning behind a
non-obvious line survives without every line having to carry a paragraph.

| # | Decision | Area |
|---|---|---|
| [0001](0001-poster-reference-units.md) | The Curator poster is laid out once in reference units and scaled | Curator export |
| [0002](0002-target-match-offset-band.md) | Target matching anchors on a band, not on 1 kHz | Comparison |
| [0003](0003-deviation-score-band.md) | The overall deviation score stops at 10 kHz | Comparison |
| [0004](0004-alignment-gating.md) | How a sweep alignment is gated, and what falls back | Alignment |
| [0005](0005-percentiles-in-quadrature.md) | Population spreads combine in quadrature | HRTF, variation |
| [0006](0006-plot-aspect-and-scale.md) | The plot's aspect lock and the distortion axis never move | Plots |
| [0007](0007-thread-ownership.md) | Threads are waited for or orphaned, never destroyed | Audio, threads |
| [0008](0008-atomic-user-files.md) | User files are written atomically and never truncated | Persistence |
| [0009](0009-portable-session-files.md) | Session files carry no machine-specific state | Sessions |
| [0010](0010-queue-says-what.md) | The queue says what must happen; the window says how | Measure queue |
| [0011](0011-release-url-policy.md) | The update feed may only point at this project | Updates |
| [0012](0012-golden-measurement.md) | The golden measurement is a byte-level contract | Testing |
| [0013](0013-signal-processing.md) | Signal-processing grids, windows, and extrema are contracts | Processing |
| [0014](0014-curator-data.md) | Curator data keeps population, parsing, and provenance semantics | Curator |
| [0015](0015-ui-and-qt.md) | UI ownership, redraw, and interaction decisions | UI |
| [0016](0016-settings-automation-squiglink.md) | Settings, automation, and Squiglink behavior | Settings, automation, Squiglink |
| [0017](0017-build-and-packaging.md) | Build and packaging constraints | Build and packaging |
| [0018](0018-comparison-and-eq.md) | Comparison grids and EQ conventions | Comparison and EQ |
| [0019](0019-tooling-ci.md) | Tooling, CI, and release contracts | Tooling and CI |
| [0020](0020-audio-backend-refresh.md) | The audio backend refresh has a narrow error contract | Audio |
| [0021](0021-two-channel-delta-view.md) | The two-channel delta view covers every bottom viewport | Measure, plots |

Substantive inline decisions have been migrated into these records. Tooling
directives such as shebangs, `noqa`, `pragma`, and type-ignore comments remain
with the code they instruct. New records should cover decisions that shape more
than one place, or that a future change would otherwise silently reverse.

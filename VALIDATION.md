# Release review — 0.2.34 GPL package

Status: GPL-licensed release package with limited tested-platform coverage. This document records evidence and limitations; no universal reliability or broad distribution support is claimed.

## Changes

- 0.2.31b installer: preserved the invoked Python environment instead of resolving its executable symlink to system Python.
- 0.2.32: disabled cache cleanup for empty, zero-byte, incomplete or failed measurements, with a second measurement check before confirmation. Retained the launcher correction.
- 0.2.33: corrected obsolete startup text that said installation/removal were disabled. Program structure and non-string constants match 0.2.32. The embedded removal backend is byte-identical to 0.2.32.

- 0.2.34: GPL-3.0-or-later headers and notices; Help & About license summary/viewer; installer writes full GPL terms and notices; standalone source extraction and rebuild helper. The tested maintenance backend remains unchanged.

## Observed user validation

The following were reported by the tester, not executed remotely on the tester's computer:

- Test 100: real APT/dpkg and locked Python removal backend in an isolated filesystem inside KVM; selected disposable feature removed, configuration preserved, other fixtures retained, invalid/protected/manual/needed/stale requests blocked, outer package status unchanged.
- Tests 101–112: application launch, checks and previews, cancel paths, persisted history/preferences, single-instance activation, support mail-handler behavior in Ubuntu 24.04 VM. The initial menu failure exposed the interpreter-path bug, subsequently corrected and retested.
- Tests 113–116: 81 real upgrades, no new packages/removals reported; restart and clean follow-up check; 142.3 MiB cached downloads cleared and result retained in history.
- Test 117 initially failed because an empty-cache button remained available. Retest 117 and Tests 118–123 passed after 0.2.32: empty-cache disabling, history disabling, populated-cache enablement, confirmation cancellation, real cleanup and independent dpkg/Nano verification.
- Tests 124–133: two default-unselected optional fixtures; exact selected removal through app authorization; independent inventory/configuration checks; history cannot replay removal; remaining candidate retained; confirmation and authorization cancellation; expired review blocked.
- Tests 134–135: version/help information verified in VM; 0.2.32 installed and launched on main Ubuntu/KDE desktop with hardware readings, preferences and history retained. No main-desktop destructive maintenance was requested for this check.

- Test 136: 0.2.33 installed and launched from the VM menu, showing the correct version with history/preferences retained.

## Local package checks

- Python syntax validation for source and installer.
- Only string constants differ between 0.2.32 and 0.2.33 application ASTs; removal helper is unchanged.
- Installer payload and approved-icon digests checked.
- Installer regression in temporary home: symlinked virtual-environment path retained, a module available only in that environment importable via generated launcher, existing preferences retained on reinstall.
- Empty/populated/incomplete measurement and confirmation guards checked using extracted production methods and simulated UI objects. No package changes were made by these local regression checks.
- Package manifest and archive extraction/integrity checks.
- Complete GPL text matches the system-supplied canonical GPLv3 copy byte for byte. Asset digests, source extraction/rebuild and installed license files verified.
- Native offscreen Qt installation/viewer checks additionally ran without stubbing icon generation or dependency discovery.

One installer regression stubs Qt artwork rendering and dependency discovery to isolate launcher/data behavior; a separate test exercises those paths with real Qt. Local license UI checks use an offscreen Qt platform and intercept modal exec to inspect contents. The separate user-observed native desktop tests above remain the evidence for that environment; these are not a claim of full native desktop testing for 0.2.34.

## Distribution status and remaining coverage

- Raymond Middleton authorized GPL-compatible distribution with free use and optional donations. This package uses GPL-3.0-or-later for original application/installer/build/documentation material, includes full GPLv3 text, permits commercial use and modifications, and preserves third-party terms. The restrictive personal-use draft is not included or adopted.
- Native user validation of the new 0.2.34 license viewer/source-delivery additions is not yet recorded. Local native Qt checks passed: real icon generation at nine sizes, About version/copyright/GPL/donations text, License & notices button and full installed license/notices display. Local source extraction and rebuilding produced a byte-identical installer; extraction refuses to overwrite existing directories. Fresh/repeated temporary-home installs preserved preferences/history and the venv interpreter path. No maintenance logic changed for licensing.
- This is a Python-script installer with manual prerequisites, not a dependency-installing one-click package. Wider distro claims, desktop environments not tested here and a separate monitoring-service installation require additional work/validation.
- Unusual hardware, disconnected networks, active competing package managers, damaged filesystems and power loss during transactions are not exhaustively validated by these tests.
- No external publication or donation account setup has been performed. Publishing destination and donation URL have not been supplied. Free distribution does not depend on donation configuration.

## Included and excluded

The archive includes the readable installer, matching application source, approved PNG artwork, rebuild helper/instructions, user guide, validation notes, full GPLv3 text, the author's GPL notice, third-party notices and checksums. It excludes private settings/history, machine logs, test fixtures, VM images and third-party runtime binaries. The original approved lion PNG is unchanged.

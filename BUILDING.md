# Source, installation and rebuilding

Copyright © 2026 Raymond Middleton. Licensed under GPL-3.0-or-later.

This is a Python-source application. There is no native application compilation step, signing key, activation system or remote build service required. Python and third-party libraries are external prerequisites, described in README.md and THIRD_PARTY_NOTICES.md.

## Run and install

With PySide6 and psutil available in the chosen Python environment, run the matching standalone source:

```bash
python3 linux_companion_v0234.py
```

For a per-user installation and menu entry:

```bash
python3 install_linux_companion_v0234.py
```

When using a virtual environment, substitute its Python executable in both commands. Use the system /usr/bin/python3 and python3-apt for the separately authorized removal backend; the app invokes that interpreter itself. Running standalone source stores its preferences/history next to that source file. Do not run a second source copy concurrently with an installed copy.

## Rebuild the installer

Keep the installer template, source, PNG, license/notices, this file and build_installer.py together. Edit the preferred-form Python source, artwork or documentation, preserve required notices, and run:

```bash
python3 build_installer.py rebuilt_installer.py
```

This standard-library-only helper refreshes the embedded application, icon, assets and integrity digests. The integrity checks detect packaging errors; they do not prevent rebuilding modified source. If changing the release version, update the displayed version in the app source and APP_VERSION in the installer template as well.

The PNG is the supplied preferred form of the approved artwork; no separate vector master is included. Third-party library source is available from the upstream/distribution sources listed in THIRD_PARTY_NOTICES.md; those libraries are not copied into this archive.

## Source extraction from the standalone installer

Even without GUI dependencies, the standalone installer can export its application source, full installer source, artwork, notices and rebuild helper:

```bash
python3 install_linux_companion_v0234.py --extract-source ./linux-companion-source
```

Choose a directory that does not already exist. This mode does not install the app, touch existing settings/history, request authorization, or run package maintenance. The exported installer template is named installer_source.py. Inside that directory, use build_installer.py to rebuild as above.

## Distribution

Distribute the complete matching source archive alongside any installer offered for download. Include COPYRIGHT/license notices and COPYING, preserve upstream notices, and mark your changes as required by GPLv3 when distributing a modified version. Follow GPLv3's corresponding-source and other applicable obligations; do not add personal-use-only or no-modification terms. A separately bundled or frozen runtime would require its own dependency/source compliance work.

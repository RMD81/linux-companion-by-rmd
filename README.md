# Linux Companion By RMD — 0.2.34 — GPL release

A one-window dashboard for hardware readings and reviewed APT maintenance.

Free to use, with optional donations. Copyright © 2026 Raymond Middleton. Original application code, installer, build script and original documentation are licensed under GNU GPL version 3 or later; see LICENSE.md and COPYING. Personal and commercial use, modification and redistribution are permitted subject to the GPL. Donations are not required and no payment link is configured.

The tested environments are Ubuntu 24.04 LTS in a KVM virtual machine and the developer's Ubuntu/KDE desktop. Broad Linux-distribution compatibility has not been established. Dependencies are installed separately and retain their own licenses; see THIRD_PARTY_NOTICES.md. This archive supplies matching application and installer source, artwork, build instructions and full GPLv3 terms. Earlier restrictive personal-use drafts do not apply to this GPL release.

## Installing or updating

Close Linux Companion first. Run the installer as your normal user, without sudo. Existing installed preferences and history take precedence over copies next to the installer.

If the Python you normally use already has PySide6 and psutil:

```bash
python3 -c "import PySide6, psutil; print('Dependencies available')"
python3 install_linux_companion_v0234.py
```

On a fresh Ubuntu 24.04 system, the following prepares a separate Python environment. Run each command separately and stop if it reports an error:

```bash
sudo apt install python3-venv python3-apt
python3 -m venv ~/.local/share/linux-companion-venv
~/.local/share/linux-companion-venv/bin/python -m pip install PySide6 psutil
~/.local/share/linux-companion-venv/bin/python install_linux_companion_v0234.py
```

The first command installs Ubuntu prerequisites and requires administrator permission. The Python packages are installed in your private environment. The final app installer needs no administrator permission and preserves the interpreter path, including a virtual environment.

APT, dpkg, pkexec and a working graphical authorization agent are needed for maintenance. The removal backend uses Ubuntu's `/usr/bin/python3` and its `python3-apt` package, independently of the app's virtual environment. Do not install python-apt with pip.

Open the applications menu and search for **Linux Companion By RMD**. Opening it again brings the existing window forward. If a menu keeps a previous shortcut after an update, log out and back in. Do not delete the virtual environment while the app's shortcut uses it.

The installer writes to your account:

- Application: `~/.local/share/linux-companion/linux_companion.py`
- Preferences: `~/.local/share/linux-companion/display_preferences.json`
- History: `~/.local/share/linux-companion/maintenance_history.json`
- Menu entry: `~/.local/share/applications/linux-companion-rmd.desktop`
- App icon and size-specific icons under the application folder and your hicolor icon theme.

It does not install or configure a background drive-monitoring service. Previously configured monitoring can be used; a fresh installation may have fewer protected drive readings. Sensor and drive support varies by hardware and permissions. A virtual machine normally cannot report the physical computer's sensors.

## Using the three main buttons

### Check my computer

Checks package status, system-drive free space and downloaded APT installers. It requests permission to refresh online package information. Refreshing changes local APT package lists, but does not install, remove or repair software.

If permission is canceled or refresh fails, a fresh update count may be unavailable. This does not mean there are zero updates.

### Install updates

First produces a review. Installation requires **Install reviewed updates**, confirmation and administrator permission. The conservative upgrade does not remove installed packages or install new dependency packages, so some updates can remain outside this review.

Save work, keep the computer powered on and let an authorized operation finish. Avoid another package manager during maintenance. Restart when the completed result requests it.

### Free up space

First produces a preview; previewing deletes nothing.

**Clear cached downloads** removes APT's downloaded installer archives after confirmation and permission. These are not installed applications. APT can also clear partial downloads. The displayed reduction measures `.deb` files, so actual free-space recovery can differ. The button is disabled when no measured downloads are available.

**Review software components** lists APT cleanup candidates, not all installed applications. No items are selected automatically. Selection and dependency review do not remove anything. Actual removal requires a separate final confirmation and authorization.

| Label | Meaning |
| --- | --- |
| Critical — protected | System safeguards protect this component. |
| Required — keep | Removal would affect other installed components, or the package is held. |
| Optional — review | APT simulated removing this component alone. You may still want its features. |
| Unknown — keep | Checks were incomplete, the role was unclear, or the component is conservatively retained. |

Optional does not mean unwanted or guaranteed safe to remove. Only select features you understand and no longer want. All kernel-related packages are excluded in this build. The backend rechecks eligibility and package state under the package-manager lock, permits only the reviewed deletion set, and does not run a general autoremove or purge. Configuration files normally remain after package removal; reinstalling may be needed to restore a feature.

A changed or expired review must be refreshed. Do not force a blocked operation.

## Readings, history and scope

- Use **Customize display** to select hardware cards and drives. Choices are saved.
- **Not Reporting** means a reading is unavailable; use its information button where provided. It does not establish a hardware failure.
- A passing SMART result does not guarantee future drive health.
- History retains the most recent 100 action records locally. Saved results are clearly marked as history and do not authorize new maintenance.
- This version covers APT packages. It does not check or update Snap and Flatpak applications as separate software sources.
- It does not track whether applications were used in the last 30 days. Cleanup candidacy comes from package-manager dependency information.
- There is no automatic backup of your operating system and no automatic rollback of package operations.

## Backup and recovery

Close the app and copy the entire `~/.local/share/linux-companion/` folder to a backup location. This preserves preferences, history and the installed app. A virtual environment is separate and can be recreated using the installation instructions. These files are an app backup, not a system backup.

On replacement of a differing installed app, the installer keeps one previous copy named `linux_companion.previous.py`. It is not a multi-version archive. To restore that copy, close the app, preserve the current files, then copy the previous file over `linux_companion.py` in the same folder. Use the same Python environment. Restoring the app does not undo APT updates or removals. Preferences/history may require their own saved backup when rolling back between incompatible versions.

If an operation reports that it failed or its result cannot be confirmed, read the report before retrying. Some packages may have changed after an operation started. Do not delete package-manager locks or forcibly stop a live package operation.

If history cannot be read, the app preserves the existing file and disables history writes. Back it up before seeking help; do not overwrite it to hide the error.

## Source and redistribution

See BUILDING.md for running the standalone source, rebuilding the installer or extracting source from it without GUI dependencies. Distribute matching source and required license/notices with redistributed installers under the GPL. The original app source is linux_companion_v0234.py; the installer source is also readable Python. The build helper updates embedded data and hashes after changes.

## Help and support

Open **Help & About**, or email **LinuxCompanion@proton.me**. The link opens your configured mail handler or account chooser; it does not send a message automatically.

Include the app version, Ubuntu version, the action attempted and the relevant result/error. Review logs for personal paths, device details and package lists before sharing. Do not send passwords. Virtual-machine software is a development test tool and is not required to use Linux Companion on an ordinary desktop.

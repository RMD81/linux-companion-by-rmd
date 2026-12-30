# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Raymond Middleton
# This program is free software: you may redistribute and/or modify it under
# GNU GPL version 3 or (at your option) any later version. It is supplied
# WITHOUT ANY WARRANTY; see COPYING and LICENSE.md.
import sys
import os
from PySide6.QtCore import QThread, Signal, QStandardPaths
from PySide6.QtWidgets import QTextEdit, QTextBrowser, QSizePolicy, QDialog
import shutil
import subprocess
from collections import deque
from pathlib import Path

import psutil
from PySide6.QtCore import Qt, QTimer, QPointF, QSize, QRect, QRectF, QUrl
from PySide6.QtGui import QColor, QPainter, QPen, QPolygonF, QIcon, QIconEngine, QPixmap, QPainterPath, QDesktopServices
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QGridLayout, QLabel, QPushButton, QFrame, QProgressBar, QMessageBox,
    QStyle
)


def read(path):
    try:
        return Path(path).read_text().strip()
    except (OSError, UnicodeError):
        return ""


def graphics_name():
    command = shutil.which("lspci")
    if command:
        try:
            result = subprocess.run(
                [command], capture_output=True, text=True, timeout=5
            )
            for line in result.stdout.splitlines():
                if any(s in line for s in (
                    "VGA compatible controller", "3D controller",
                    "Display controller"
                )):
                    return line.split(": ", 1)[-1]
        except (OSError, subprocess.TimeoutExpired):
            pass
    return "Graphics model unavailable"


def sensors():
    temps, fans = [], []
    for folder in sorted(Path("/sys/class/hwmon").glob("hwmon*")):
        chip = read(folder / "name")
        for kind, target in (("temp", temps), ("fan", fans)):
            for file in sorted(folder.glob(f"{kind}*_input")):
                try:
                    value = float(read(file))
                except ValueError:
                    continue
                label = read(folder / file.name.replace("_input", "_label"))
                target.append((
                    chip, label or file.stem.replace("_input", ""),
                    value / 1000 if kind == "temp" else value
                ))
    return temps, fans


def gpu_usage(chip, sensor_label, hwmon_root=Path('/sys/class/hwmon')):
    """Read load from the same device as the selected temperature sensor."""
    for folder in sorted(Path(hwmon_root).glob('hwmon*')):
        if read(folder / 'name').lower() != chip.lower():
            continue
        for sensor in sorted(folder.glob('temp*_input')):
            label = read(folder / sensor.name.replace('_input', '_label'))
            label = label or sensor.stem.replace('_input', '')
            if label != sensor_label:
                continue
            try:
                float(read(sensor))
            except ValueError:
                continue
            # Do not substitute a different GPU if this device has no reading.
            value = read(folder / 'device' / 'gpu_busy_percent')
            try:
                percent = int(value)
            except ValueError:
                return None
            return percent if 0 <= percent <= 100 else None
    return None


class Trend(QWidget):
    def __init__(self):
        super().__init__()
        self.values = deque(maxlen=45)
        self.setFixedHeight(45)

    def add(self, value):
        self.values.append(value)
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(QColor("#303632"), 1))
        painter.drawLine(0, self.height() - 5, self.width(), self.height() - 5)
        if len(self.values) < 2:
            return
        low, high = min(self.values), max(self.values)
        span = max(high - low, 10)
        points = QPolygonF([
            QPointF(
                i * (self.width() - 2) / 44,
                self.height() - 7 - (v - low) / span * 30
            )
            for i, v in enumerate(self.values)
        ])
        painter.setPen(QPen(QColor("#79d94f"), 2))
        painter.drawPolyline(points)


class Card(QFrame):
    def __init__(self, title, explanation):
        super().__init__()
        self.setObjectName("card")
        self.explanation = explanation
        self.temperature_explanation = explanation
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 16, 20, 16)
        layout.setSpacing(8)
        header = QHBoxLayout()
        heading = QLabel(title)
        heading.setObjectName("cardTitle")
        header.addWidget(heading)
        header.addStretch()
        self.info = QPushButton("ⓘ")
        self.info.setFixedSize(28, 28)
        self.info.setAccessibleName(f"Explain unavailable {title} reading")
        self.info.clicked.connect(self.explain)
        self.info.hide()
        header.addWidget(self.info)
        layout.addLayout(header)
        self.model = QLabel("")
        self.model.setWordWrap(True)
        self.model.setObjectName("muted")
        layout.addWidget(self.model)
        self.value = QLabel("Reading…")
        self.value.setObjectName("value")
        readings = QHBoxLayout()
        readings.addWidget(self.value, 3)
        self.trend = Trend()
        self.trend.setMinimumWidth(110)
        readings.addWidget(self.trend, 2)
        layout.addLayout(readings)
        self.bar = QProgressBar()
        self.bar.setRange(0, 100)
        self.bar.setTextVisible(False)
        self.bar.setFixedHeight(18)
        self.detail = QLabel("")
        self.detail.setWordWrap(True)
        self.detail.setObjectName("muted")
        bottom = QHBoxLayout()
        bottom.addWidget(self.bar, 3)
        bottom.addWidget(self.detail, 2)
        layout.addLayout(bottom)

    def explain(self):
        QMessageBox.information(self, "Why is this Not Reporting?",
                                self.explanation)

    def display(self, text, detail="", number=None, percent=None):
        self.value.setText(text)
        self.value.setStyleSheet(
            "color: #969996;" if number is None else "color: #f1f2f1;"
        )
        self.detail.setText(detail)
        self.info.setVisible(number is None)
        self.trend.setVisible(number is not None)
        if number is not None:
            self.trend.add(number)
        self.bar.setVisible(percent is not None)
        if percent is not None:
            self.bar.setValue(round(percent))



class MaintenanceScan(QThread):
    completed = Signal(str, str, bool)

    def run(self):
        try:
            self.scan()
        except Exception as error:
            self.completed.emit(
                "Check could not finish",
                "No software installation, removal, or repair was requested.\n"
                "Package lists may have been refreshed.\n\n"
                "Close and reopen the app, then try again.\n\n"
                f"Technical details: {type(error).__name__}: {error}",
                True
            )

    def scan(self):
        results = []
        problems = []
        disk = psutil.disk_usage("/")
        free = disk.free / 1024**3
        results.append(f"SYSTEM DRIVE\n{free:.1f} GiB free on /.")
        if free < 5:
            problems.append(
                "The system drive has less than 5 GiB free. Review cleanup "
                "options or move files before installing large updates."
            )

        total = 0
        unreadable = 0
        cache = Path("/var/cache/apt/archives")
        if cache.is_dir():
            try:
                for item in cache.glob("*.deb"):
                    try:
                        if item.is_file() and not item.is_symlink():
                            total += item.stat().st_size
                    except OSError:
                        unreadable += 1
                results.append(
                    f"UPDATE DOWNLOAD CACHE\n{total / 1024**2:.1f} MiB "
                    "in cached .deb downloads. Nothing was deleted."
                    + (" Some files could not be measured." if unreadable else "")
                )
            except OSError:
                results.append("UPDATE DOWNLOAD CACHE\nCould not measure this folder.")
        else:
            results.append("UPDATE DOWNLOAD CACHE\nCache folder not found.")

        environment = dict(os.environ)
        environment["LC_ALL"] = "C"

        def command(name, args):
            executable = shutil.which(name)
            if not executable:
                return None, f"{name} is not installed."
            try:
                result = subprocess.run(
                    [executable, *args], capture_output=True, text=True,
                    timeout=90, env=environment
                )
                return result.returncode, (
                    result.stdout + "\n" + result.stderr
                ).strip()
            except subprocess.TimeoutExpired:
                return None, f"{name} did not finish within 90 seconds."

        code, output = command("dpkg", ["--audit"])
        if code == 0 and not output:
            results.append("PACKAGE STATUS\nNo incomplete packages reported by dpkg.")
        else:
            results.append("PACKAGE STATUS\n" + (output or "Check failed."))
            problems.append(
                "The package-status check needs attention. If another updater "
                "is running, let it finish and check again. Otherwise, keep "
                "these details for troubleshooting; no automatic repair was attempted."
            )

        # ONLINE_REFRESH_V1
        refreshed = False
        authorization_canceled = False
        refresh_output = ""
        pkexec = shutil.which("pkexec")
        apt_get = shutil.which("apt-get")
        if not pkexec or not apt_get:
            refresh_output = "Required tool missing: pkexec or apt-get."
        else:
            try:
                refresh = subprocess.run(
                    [
                        pkexec, apt_get,
                        "-o", "APT::Update::Error-Mode=any",
                        "-o", "Acquire::Retries=0",
                        "-o", "Acquire::http::Timeout=20",
                        "-o", "Acquire::https::Timeout=20",
                        "update"
                    ],
                    capture_output=True, text=True, timeout=180,
                    env=environment
                )
                authorization_canceled = refresh.returncode in (126, 127)
                refreshed = refresh.returncode == 0
                refresh_output = (
                    refresh.stdout + "\n" + refresh.stderr
                ).strip()
                if refresh.returncode in (126, 127):
                    refresh_output = (
                        "Administrator authorization was canceled, denied, "
                        "or could not be obtained.\n\n" + refresh_output
                    )
            except subprocess.TimeoutExpired:
                refresh_output = (
                    "The package-information refresh exceeded three minutes. "
                    "Its result could not be confirmed. Some package lists "
                    "may have been updated. Wait before trying again."
                )
            except OSError as error:
                refresh_output = str(error)

        if refreshed:
            results.append(
                "ONLINE PACKAGE INFORMATION\n"
                "APT refreshed package information successfully. "
                "No software was installed."
            )
            code, output = command("apt-get", ["--simulate", "upgrade"])
        else:
            if authorization_canceled:
                results.insert(
                    0,
                    "UPDATE CHECK NOT AUTHORIZED\n"
                    "Administrator permission was not granted. "
                    "No fresh update count is available. "
                    "You can try again whenever you are ready."
                )
            else:
                results.append(
                    "ONLINE REFRESH DID NOT COMPLETE\n" + refresh_output
                )
                problems.append(
                    "A fresh update count is unavailable. Check administrator "
                    "authorization, your internet connection, and the repository "
                    "details below. Do not bypass repository signature errors."
                )
            code, output = None, (
                "Update simulation skipped because fresh package information "
                "could not be confirmed."
            )
        if code == 0:
            upgrades = [
                line.split()[1] for line in output.splitlines()
                if line.startswith("Inst ") and len(line.split()) > 1
            ]
            results.append(
                f"UPDATES — REFRESHED PACKAGE INFORMATION\n"
                f"{len(upgrades)} package upgrades proposed by the simulation.\n"
                "Package information was refreshed during this check. "
                "The count is for the APT upgrade simulation only."
            )
            if upgrades:
                results.append("PROPOSED PACKAGES\n" + "\n".join(upgrades))
        elif refreshed:
            results.append("UPDATE CHECK COULD NOT FINISH\n" + output)
            problems.append(
                "The update simulation failed. Check the details below. "
                "If another updater is active, wait for it to finish. "
                "For repository or dependency errors, use the details to "
                "identify the cause before attempting repairs."
            )

        if problems:
            results.insert(0, "GUIDANCE\n" + "\n\n".join(problems))
        results.append(
            "No packages were installed, removed, or repaired.\n"
            "Refreshing package information can change local APT lists.\n"
            "Scope: APT packages only; Snap and Flatpak are not checked yet."
        )
        summary = (
            "Update check not authorized"
            if authorization_canceled and not problems
            else (
                "Check finished — attention needed"
                if problems else "Check finished — review results"
            )
        )
        self.completed.emit(summary, "\n\n".join(results), bool(problems))




def installed_package_metadata():
    command = find_tool('dpkg-query')
    if not command:
        raise RuntimeError('dpkg-query is required to inspect package protections.')
    result = subprocess.run([command, '-W', '-f',
        '${binary:Package}\t${Version}\t${db:Status-Abbrev}\t${Essential}\t${Protected}\t${Priority}\t${binary:Summary}\n'],
        capture_output=True, text=True, timeout=30,
        env={**os.environ, 'LC_ALL':'C'})
    if result.returncode:
        raise RuntimeError('Installed package metadata could not be read. ' + result.stderr)
    dpkg = find_tool('dpkg')
    if not dpkg:
        raise RuntimeError('dpkg is required to determine the native package architecture.')
    architecture = subprocess.run([dpkg, '--print-architecture'], capture_output=True,
                                  text=True, timeout=10)
    native = architecture.stdout.strip()
    if architecture.returncode or not re.fullmatch(r'[a-z0-9][a-z0-9-]*', native):
        raise RuntimeError('The native package architecture could not be determined.')
    metadata = {}
    for line in result.stdout.splitlines():
        fields = line.split('\t')
        if len(fields) != 7:
            continue
        name, version, status, essential, protected, priority, description = fields
        if len(status) >= 2 and status[1] == 'i':
            metadata[name] = dict(version=version, status=status, essential=essential,
                                  protected=protected, priority=priority, description=description)
            base, separator, package_arch = name.partition(':')
            if separator and package_arch in (native, 'all'):
                metadata[base] = metadata[name]
    if not metadata:
        raise RuntimeError('No installed-package metadata was readable. Removal review is blocked.')
    return metadata


def fallback_kernel(metadata, running):
    choices = []
    for name, information in metadata.items():
        base = name.split(':', 1)[0]
        match = re.match(r'^linux-image-(?:unsigned-)?([0-9].*)$', base)
        if not match:
            continue
        release = match.group(1)
        if release == running:
            continue
        # These files suggest a fallback is present; only booting it proves it works.
        if (Path('/boot', 'vmlinuz-' + release).is_file()
                and Path('/boot', 'initrd.img-' + release).is_file()
                and Path('/lib/modules', release).is_dir()):
            if not any(item[0] == release for item in choices):
                choices.append((release, information['version']))
    if not choices:
        return None
    best = choices[0]
    dpkg = find_tool('dpkg')
    if not dpkg:
        return None
    for candidate in choices[1:]:
        compare = subprocess.run([dpkg, '--compare-versions', candidate[1], 'gt', best[1]],
                                 capture_output=True, text=True, timeout=10)
        if compare.returncode == 0:
            best = candidate
        elif compare.returncode != 1:
            return None
    return best[0]


def protection_reason(name, info, running, fallback):
    base = name.split(':', 1)[0]
    if base.startswith('linux-'):
        if running in base:
            return 'Running-kernel component'
        if fallback and fallback in base:
            return 'Fallback-kernel component'
        return 'Kernel-related package — all kernel packages are protected in this build'
    if info is None:
        return 'Package protection metadata unavailable'
    status = info.get('status', 'ii ')
    if status.startswith('h'):
        return 'Package is held by the package manager'
    if len(status) != 3 or status[1] != 'i' or status[2] != ' ':
        return 'Package status requires review before removal'
    if info.get('essential') == 'yes':
        return 'Marked Essential by the package manager'
    if info.get('protected') == 'yes':
        return 'Marked Protected by the package manager'
    if info.get('priority') in ('required', 'important'):
        return 'Core-system package priority'
    prefixes = ('grub', 'shim', 'systemd', 'udev', 'initramfs', 'dracut',
                'cryptsetup', 'lvm2', 'mdadm', 'zfs', 'network-manager',
                'networkmanager', 'netplan', 'openssh', 'sudo', 'polkit',
                'policykit', 'python3', 'libpython3', 'libpyside6', 'libqt5', 'libqt6', 'libshiboken', 'shiboken',
                'libxcb', 'libx11', 'libxkbcommon', 'libwayland', 'libgl', 'libegl',
                'libgbm', 'libdrm', 'libvulkan', 'vulkan', 'mesa', 'xserver',
                'wayland', 'libnvidia', 'nvidia', 'amdgpu', 'radeon', 'firmware',
                'ubuntu-desktop', 'ubuntustudio', 'kubuntu-desktop',
                'lubuntu-desktop', 'xubuntu-desktop', 'plasma-desktop',
                'plasma-workspace', 'sddm', 'gdm', 'lightdm', 'apt', 'dpkg')
    if base.startswith(prefixes):
        return 'Protected boot, login, network, desktop, graphics, or application dependency'
    return None


COMPONENT_STATES = ('Critical — protected', 'Required — keep', 'Optional — review', 'Unknown — keep')


def component_title(name, info):
    base, _separator, architecture = name.partition(':')
    title = None
    exact = {
        'audacious': 'Audacious music player',
        'audacious-plugins': 'Audacious playback plugins',
        'audacious-plugins-data': 'Audacious plugin support files',
        'nvidia-prime': 'NVIDIA graphics-card switching',
        'nvidia-settings': 'NVIDIA settings application',
        'screen-resolution-extra': 'Screen-resolution settings support',
        'pkg-config': 'Software development support',
    }
    if base in exact:
        title = exact[base]
    else:
        roles = (
            (r'^libaudgui[0-9]', 'Audacious interface support (GTK)'),
            (r'^libaudqt[0-9]', 'Audacious interface support (Qt)'),
            (r'^libaudtag[0-9]', 'Audacious song information support'),
            (r'^libaudcore[0-9]', 'Audacious playback engine'),
            (r'^libcue[0-9]', 'Music cue-sheet support'),
            (r'^libsidplayfp[0-9]', 'Commodore 64 music playback support'),
            (r'^libmms[0-9]', 'Streaming audio and video support'),
            (r'^libsnapd-qt-', 'Snap desktop integration support'),
            (r'^libnvidia-encode-', 'NVIDIA video encoding support'),
            (r'^libnvidia-decode-', 'NVIDIA video decoding support'),
            (r'^libnvidia-gl-', 'NVIDIA 3D graphics support'),
            (r'^libnvidia-cfg[0-9]-', 'NVIDIA driver configuration support'),
            (r'^libnvidia-common-', 'NVIDIA shared driver files'),
            (r'^libnvidia-egl-wayland[0-9]', 'NVIDIA Wayland desktop integration'),
            (r'^libnvidia-fbc[0-9]-', 'NVIDIA screen-capture support'),
            (r'^libnvidia-extra-', 'NVIDIA additional driver support'),
            (r'^nvidia-compute-utils-', 'NVIDIA graphics-computing tools'),
            (r'^nvidia-firmware-', 'NVIDIA hardware firmware'),
            (r'^xserver-xorg-video-nvidia-', 'NVIDIA X11 display driver'),
            (r'^libllvm[0-9]', 'Graphics and software runtime support'),
            (r'^libwayland-server[0-9]', 'Wayland display-server support'),
            (r'^libwayland-client[0-9]', 'Wayland application display support'),
        )
        for pattern, description in roles:
            if re.match(pattern, base):
                title = description
                break
    if title is None and base.startswith('linux-'):
        if re.match(r'^linux-headers-', base):
            title = 'Linux kernel headers for driver building'
        elif re.match(r'^linux-image-', base):
            title = 'Linux kernel image for startup'
        elif 'zfs' in base:
            title = 'Linux kernel ZFS storage support'
        elif 'v4l2loopback' in base:
            title = 'Linux kernel virtual-camera support'
        elif re.match(r'^linux-modules-', base):
            title = 'Linux kernel hardware-driver modules'
        elif re.match(r'^linux-tools-', base):
            title = 'Linux kernel diagnostic tools'
        else:
            title = 'Linux kernel and startup support'
    if title is None:
        description = (info or {}).get('description', '').strip()
        title = description[:180] if description else 'Unidentified software component'
    if architecture == 'i386' and title != 'Unidentified software component':
        title += ' (32-bit)'
    return title


def component_labels(candidates, metadata, running, fallback, budget_seconds=15):
    """Explain each candidate, using only read-only package-manager checks."""
    records = []
    environment = {**os.environ, 'LC_ALL': 'C'}
    apt, dpkg = find_tool('apt-get'), find_tool('dpkg')
    clean = False
    deadline = time.monotonic() + budget_seconds
    if dpkg:
        try:
            audit = subprocess.run([dpkg, '--audit'], capture_output=True, text=True,
                                   timeout=3, env=environment)
            clean = audit.returncode == 0 and not (audit.stdout.strip() or audit.stderr.strip())
        except (OSError, subprocess.TimeoutExpired):
            pass
    for name in candidates:
        info = metadata.get(name)
        title = component_title(name, info)
        protection = protection_reason(name, info, running, fallback)
        state, reason = 'Unknown — keep', 'The app could not complete the checks needed to classify this component. Leave it installed.'
        base = name.split(':', 1)[0]
        if protection:
            if base.startswith('linux-') and running not in base and (not fallback or fallback not in base):
                reason = 'This version protects every kernel-related component, including older ones. Its necessity has not been established.'
            elif info and info.get('status', '').startswith('h'):
                state, reason = 'Required — keep', 'The package manager has been instructed to hold this component. Keep it installed.'
            elif info and not protection.startswith(('Package protection metadata', 'Package status')):
                state, reason = 'Critical — protected', 'Protected by the app’s startup, security or core-system safeguards. ' + protection + '.'
            else:
                reason = protection + '. Keep it installed.'
        elif title == 'Unidentified software component':
            reason = 'The app cannot identify this component’s role confidently. Keep it installed.'
        elif clean and apt and time.monotonic() < deadline:
            try:
                result = subprocess.run([apt, '--simulate', '--no-auto-remove', 'remove', '--', name],
                                        capture_output=True, text=True,
                                        timeout=max(0.1, min(3, deadline - time.monotonic())), env=environment)
                if result.returncode == 0:
                    actual = validated_removal_names(result.stdout + '\n' + result.stderr)
                    if set(actual) == {name}:
                        state = 'Optional — review'
                        reason = ('APT simulated removing this component without other package changes. '
                                  'You may still use its features. Optional does not mean unwanted or approved for deletion.')
                    elif name in actual and set(actual) - {name}:
                        state = 'Required — keep'
                        reason = ('Removing it would also remove other installed components in APT’s simulation. Keep it installed.')
            except (OSError, subprocess.TimeoutExpired, ValueError):
                pass
        records.append(dict(name=name, status=state, title=title, reason=reason))
    # If another updater changed package information, do not retain optimistic labels.
    try:
        unchanged = installed_package_metadata() == metadata
    except Exception:
        unchanged = False
    if not unchanged:
        for item in records:
            if item['status'] != 'Critical — protected':
                item['status'] = 'Unknown — keep'
                item['reason'] = 'Installed-package information changed during the check. Run Free up space again. Keep this component installed.'
    return records


def read_component_labels(report):
    match = re.search(r'^COMPONENT LABELS JSON\n([^\n]+)', report, re.M)
    if not match:
        return []
    try:
        rows = json.loads(match.group(1))
        if not isinstance(rows, list) or len(rows) > 500:
            return []
        for row in rows:
            if (not isinstance(row, dict) or row.get('status') not in COMPONENT_STATES or
                    not all(isinstance(row.get(key), str) for key in ('name', 'title', 'reason'))):
                return []
        return rows
    except (ValueError, TypeError):
        return []


def removal_protection_report(candidates):
    metadata = installed_package_metadata()
    running = os.uname().release
    fallback = fallback_kernel(metadata, running)
    protected = []
    review = []
    for name in candidates:
        info = metadata.get(name)
        reason = protection_reason(name, info, running, fallback)
        if reason:
            protected.append(f'{name} — {reason}')
        else:
            review.append(name)
    report = [
        'PACKAGE REMOVAL SAFEGUARDS — PREVIEW ONLY',
        f'Running kernel: {running} — protected.',
        (f'Fallback candidate: {fallback} — protected. Kernel, initramfs, and module '
         'files are present; successful boot has not been verified.' if fallback else
         'Fallback: Could not verify another installed kernel with kernel, initramfs, '
         'and module files. All kernel-related packages remain protected.'),
        'All kernel-related packages are excluded in this build, not just the running '
        'and fallback kernels. Essential/Protected packages and selected system '
        'components are also excluded.',
        f'PROTECTED / EXCLUDED: {len(protected)}\n' + ('\n'.join(protected) or 'None in this proposal.'),
        f'REQUIRES USER REVIEW: {len(review)}\n' + ('\n'.join(review) or 'None in this proposal.'),
        'Review candidates are NOT approved for deletion. Being unused according to '
        'APT does not establish that a package is unwanted. Dependency checks and '
        'a separately confirmed transaction are still required before removal. '
        'This preview does not remove packages. Removal requires a separate reviewed transaction and authorization.'
    ]
    report.append('COMPONENT LABELS JSON\n' + json.dumps(
        component_labels(candidates, metadata, running, fallback), ensure_ascii=False))
    return '\n\n'.join(report)


class CleanupPreview(QThread):
    completed = Signal(str, str, bool)

    def run(self):
        try:
            self.cache_measurement = (0, 0, False)
            report = [
                "CLEANUP PREVIEW — NOTHING WILL BE DELETED",
                "CACHED UPDATE DOWNLOADS"
            ]
            total = 0
            count = 0
            incomplete = False
            cache = Path("/var/cache/apt/archives")
            if cache.is_dir():
                try:
                    for item in cache.glob("*.deb"):
                        try:
                            if item.is_file() and not item.is_symlink():
                                total += item.stat().st_size
                                count += 1
                        except OSError:
                            incomplete = True
                except OSError:
                    incomplete = True
                report.append(
                    f"{count} cached .deb files: {total / 1024**2:.1f} MiB.\n"
                    "These are downloaded installation files, not installed "
                    "applications. Removing them would mean downloading them "
                    "again if needed."
                )
                if incomplete:
                    report.append("Some files could not be measured; total is incomplete.")
            else:
                report.append("Cache folder not found; no cache size calculated.")

            self.cache_measurement = (count, total, cache.is_dir() and not incomplete)

            executable = shutil.which("apt-get")
            if not executable:
                raise RuntimeError("apt-get was not found.")

            environment = dict(os.environ)
            environment["LC_ALL"] = "C"
            result = subprocess.run(
                [executable, "--simulate", "autoremove"],
                capture_output=True, text=True, timeout=90, env=environment
            )
            output = (result.stdout + "\n" + result.stderr).strip()
            if result.returncode != 0:
                raise RuntimeError(
                    "APT could not prepare an unused-package preview. "
                    "If another updater is active, wait until it finishes "
                    "and try again.\n\n" + output
                )

            candidates = [
                line.split()[1]
                for line in result.stdout.splitlines()
                if line.startswith("Remv ") and len(line.split()) > 1
            ]
            report.append(
                "UNUSED-PACKAGE CANDIDATES\n"
                f"APT proposes removing {len(candidates)} packages.\n"
                "This means APT marks them as automatically installed and "
                "no longer required. It does not guarantee you do not want them."
            )
            report.append(removal_protection_report(candidates))
            report.append(
                "APT DETAILS\n" + output
            )
            report.append(
                "Preview only. No administrator permission was requested.\n"
                "No files or packages were removed. Personal files, browser "
                "data, settings, Snap and Flatpak are outside this preview."
            )
            self.completed.emit(
                "Cleanup preview finished — nothing deleted",
                "\n\n".join(report), False
            )
        except Exception as error:
            self.completed.emit(
                "Cleanup preview could not finish",
                "Nothing was deleted.\n\n" + str(error), True
            )



def cache_download_size():
    directory = Path('/var/cache/apt/archives')
    total = 0
    count = 0
    if not directory.is_dir():
        return 0, 0, False
    complete = True
    try:
        for item in directory.glob('*.deb'):
            try:
                if item.is_file() and not item.is_symlink():
                    total += item.stat().st_size
                    count += 1
            except OSError:
                complete = False
    except OSError:
        complete = False
    return count, total, complete


class CacheCleanup(QThread):
    completed = Signal(str, str, bool)

    def run(self):
        try:
            pkexec = find_tool('pkexec')
            apt = find_tool('apt-get')
            if not pkexec or not apt:
                raise RuntimeError('Administrator authorization (pkexec) and apt-get are required.')
            before_count, before_bytes, before_complete = cache_download_size()
            environment = dict(os.environ)
            environment['LC_ALL'] = 'C'
            result = subprocess.run(
                [pkexec, apt, 'clean'], capture_output=True, text=True,
                timeout=180, env=environment
            )
            output = (result.stdout + '\n' + result.stderr).strip()
            if result.returncode in (126, 127):
                self.completed.emit(
                    'Cache cleanup not authorized',
                    'Administrator permission was not granted. The cleanup '
                    'command was not authorized to run. You can try again when ready.', False
                )
                return
            after_count, after_bytes, after_complete = cache_download_size()
            if result.returncode != 0:
                raise RuntimeError(
                    'APT could not confirm successful cache cleanup. Some cached '
                    'downloads may have been removed. If another package manager '
                    'is running, let it finish and try again. Do not delete lock files.\n\n'
                    + output
                )
            measurement = (
                f'Measured cached .deb downloads decreased by '
                f'{max(0, before_bytes-after_bytes) / 1024**2:.1f} MiB.\n'
                if before_complete and after_complete else
                'The cache could not be fully measured; reclaimed space is not confirmed.\n'
            )
            report = (
                'APT completed cache cleanup successfully.\n\n' + measurement +
                f'{after_count} measurable .deb files remain '
                f'({after_bytes / 1024**2:.1f} MiB).\n\n'
                'APT clean clears its downloaded package archives, including partial '
                'downloads. The measured change above covers .deb files only and may '
                'differ from actual disk-space recovery.\n\n'
                'No installed packages or kernels were removed. Personal files '
                'and application settings were not cleanup targets.'
            )
            self.completed.emit('Cache cleanup completed', report, False)
        except subprocess.TimeoutExpired:
            self.completed.emit(
                'Cache cleanup result unconfirmed',
                'Cleanup exceeded the time limit. Some cached downloads may have '
                'been removed. Wait for any package-manager activity to finish, '
                'then run Free up space again to inspect the remaining cache. '
                'Do not delete package-manager lock files.', True
            )
        except Exception as error:
            self.completed.emit('Cache cleanup needs attention', str(error), True)



class UpdatePreview(QThread):
    completed = Signal(str, str, bool)

    def run(self):
        try:
            apt = find_tool('apt-get')
            if not apt:
                raise RuntimeError('This version supports APT-based distributions for updates. apt-get was not found.')
            environment = dict(os.environ)
            environment['LC_ALL'] = 'C'
            result = subprocess.run(
                [apt, '--simulate', '--no-remove', 'upgrade'],
                capture_output=True, text=True, timeout=90, env=environment
            )
            output = (result.stdout + '\n' + result.stderr).strip()
            if result.returncode != 0:
                raise RuntimeError(
                    'APT could not prepare an update review. If another updater '
                    'is active, let it finish. For dependency or repository errors, '
                    'keep the details below for troubleshooting. No repairs were attempted.\n\n' + output
                )
            removals = [line for line in result.stdout.splitlines() if line.startswith('Remv ')]
            if removals:
                raise RuntimeError('The proposed transaction includes package removals. '
                    'This review does not permit removals. Nothing was installed.\n\n' + output)
            proposed = [line for line in result.stdout.splitlines() if line.startswith('Inst ')]
            descriptions = []
            for line in proposed:
                parts = line.split()
                if len(parts) > 1:
                    descriptions.append(line[5:])
            summary_lines = [line for line in result.stdout.splitlines()
                             if ' upgraded,' in line and 'not upgraded' in line]
            message = (
                'UPDATE REVIEW — NOTHING INSTALLED\n\n'
                + (f'APT proposes {len(descriptions)} package changes.\n'
                   if descriptions else 'No package changes are proposed by this upgrade simulation.\n')
                + '\n'.join(summary_lines) + '\n\n'
                'This review uses the package lists currently on this computer. '
                'Run Check my computer first to refresh them. A newer check or '
                'another package manager can change what is available.\n\n'
                'Packages kept back are not included. This conservative upgrade '
                'does not add new dependency packages or remove installed packages. '
                'Snap, Flatpak, firmware updates, and distribution upgrades are '
                'not included.\n\n'
                'Review only so far. Use Install reviewed updates to proceed. No packages were '
                'downloaded, installed, removed, or repaired. No administrator '
                'permission was requested.'
            )
            if descriptions:
                message += '\n\nPROPOSED PACKAGE CHANGES\n' + '\n'.join(descriptions)
            message += '\n\nAPT DETAILS\n' + output
            self.completed.emit('Update review finished — nothing installed', message, False)
        except subprocess.TimeoutExpired:
            self.completed.emit('Update review timed out',
                'APT did not finish the simulation within 90 seconds. No installation '
                'was requested. Let other package-manager activity finish, then try again.', True)
        except Exception as error:
            self.completed.emit('Update review needs attention', str(error), True)


class ResultsView(QTextEdit):
    """Fit summaries to their wrapped text; bound long technical reports."""
    def __init__(self, parent=None):
        super().__init__(parent)
        self.summary_mode = False
        self.compact_mode = False
        self.height_timer = QTimer(self)
        self.height_timer.setSingleShot(True)
        self.height_timer.timeout.connect(self.fit_content)
        self.document().documentLayout().documentSizeChanged.connect(self.schedule_fit)
        self.textChanged.connect(self.schedule_fit)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setMinimumHeight(100)

    def set_summary_mode(self, enabled):
        self.summary_mode = enabled
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded if self.compact_mode else
                                        (Qt.ScrollBarAlwaysOff if enabled else Qt.ScrollBarAsNeeded))
        self.schedule_fit()

    def schedule_fit(self, *args):
        self.height_timer.start(0)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.schedule_fit()

    def fit_content(self):
        if self.compact_mode:
            self.setMinimumHeight(80)
            self.setMaximumHeight(16777215)
            return
        height = int(self.document().documentLayout().documentSize().height() + 1)
        height += self.frameWidth() * 2 + 12
        target = max(100, height) if self.summary_mode else max(100, min(360, height))
        if self.height() != target or self.minimumHeight() != target or self.maximumHeight() != target:
            self.setFixedHeight(target)


class ActionIconEngine(QIconEngine):
    """Draw matching line icons at the display's native pixel density."""
    def __init__(self, kind, busy=False):
        super().__init__()
        self.kind = kind
        self.busy = busy

    def clone(self):
        return ActionIconEngine(self.kind, self.busy)

    def paint(self, painter, rect, mode, state):
        color = '#89dc59'
        if mode == QIcon.Mode.Disabled:
            color = '#b3e895' if self.busy else '#777e76'
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        side = min(rect.width(), rect.height())
        painter.translate(rect.x() + (rect.width() - side) / 2,
                          rect.y() + (rect.height() - side) / 2)
        painter.scale(side / 24, side / 24)
        pen = QPen(QColor(color), 1.8)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        if self.kind == 'computer':
            painter.drawRoundedRect(QRectF(3, 3, 18, 14), 1.5, 1.5)
            painter.drawLine(QPointF(12, 17), QPointF(12, 21))
            painter.drawLine(QPointF(7, 21), QPointF(17, 21))
        elif self.kind == 'updates':
            path = QPainterPath(QPointF(4, 12))
            path.cubicTo(4, 3, 17, 1, 20, 8)
            path.moveTo(20, 3); path.lineTo(20, 8); path.lineTo(15, 8)
            path.moveTo(20, 12); path.cubicTo(20, 21, 7, 23, 4, 16)
            path.moveTo(4, 21); path.lineTo(4, 16); path.lineTo(9, 16)
            painter.drawPath(path)
        elif self.kind == 'cleanup':
            painter.drawLine(QPointF(3, 6), QPointF(21, 6))
            painter.drawRoundedRect(QRectF(9, 2.5, 6, 3.5), 1, 1)
            path = QPainterPath(QPointF(5, 6))
            path.lineTo(6, 21); path.lineTo(18, 21); path.lineTo(19, 6)
            painter.drawPath(path)
            for x in (9, 12, 15):
                painter.drawLine(QPointF(x, 10), QPointF(x, 17))
        painter.restore()

    def pixmap(self, size, mode, state):
        return self.scaledPixmap(size, mode, state, 1.0)

    def scaledPixmap(self, size, mode, state, scale):
        result = QPixmap(max(1, round(size.width() * scale)),
                         max(1, round(size.height() * scale)))
        result.setDevicePixelRatio(scale)
        result.fill(Qt.GlobalColor.transparent)
        painter = QPainter(result)
        self.paint(painter, QRect(0, 0, size.width(), size.height()), mode, state)
        painter.end()
        return result


TOP_ACTION_STYLE = """
QPushButton#maintenanceAction {
    background: #343638; color: #89dc59;
    border: 1px solid #89dc59; border-radius: 12px;
    padding: 12px; font-size: 20px; font-weight: bold;
}
QPushButton#maintenanceAction:hover:enabled {
    background: #3b4338; color: #a6ee79; border-color: #b0f078;
}
QPushButton#maintenanceAction:focus:enabled {border-color: #c3ff92;}
QPushButton#maintenanceAction:pressed:enabled {
    background: #4a603d; color: #d5ffb6; border-color: #c3ff92;
}
QPushButton#maintenanceAction:disabled {
    background: #252827; color: #777e76; border-color: #454b43;
}
QPushButton#maintenanceAction[busy="true"]:disabled {
    background: #303e2a; color: #b3e895; border-color: #89dc59;
}
"""


class Companion(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Linux Companion By RMD")
        self.resize(1280, 900)
        self.setMinimumSize(1100, 850)

        root = QWidget()
        self.setCentralWidget(root)
        layout = QVBoxLayout(root)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(16)

        title = QLabel("Linux Companion By RMD")
        title.setObjectName("title")
        layout.addWidget(title)

        toolbar = QHBoxLayout()
        for label in ("Check my computer", "Install updates", "Free up space"):
            button = QPushButton(label)
            button.setMinimumHeight(76)
            button.setObjectName("maintenanceAction")
            button.setProperty("busy", False)
            button.setStyleSheet(TOP_ACTION_STYLE)
            icon_kind = {
                "Check my computer": 'computer',
                "Install updates": 'updates',
                "Free up space": 'cleanup',
            }[label]
            button.setProperty('iconKind', icon_kind)
            button.setIcon(QIcon(ActionIconEngine(icon_kind)))
            button.setIconSize(QSize(34, 34))
            button.setEnabled(label == "Check my computer")
            if label == "Check my computer":
                self.check_button = button
                button.clicked.connect(self.start_scan)
                button.setToolTip("Check maintenance status and refresh APT update lists after authorization.")
            elif label == "Free up space":
                self.cleanup_button = button
                button.setEnabled(True)
                button.clicked.connect(self.start_cleanup_preview)
                button.setToolTip("Preview cleanup candidates. Nothing will be deleted.")
            else:
                self.install_button = button
                button.setEnabled(True)
                button.clicked.connect(self.start_update_preview)
                button.setToolTip("Review proposed APT updates. Nothing will be installed in this build.")
            toolbar.addWidget(button)
        layout.addLayout(toolbar)

        missing_temp = (
            "A readable temperature sensor could not be identified. The hardware "
            "or driver may not expose it, access may be restricted, or this "
            "prototype may not recognize it yet. This does not establish a fault."
        )
        missing_cpu_fan = (
            "No fan sensor explicitly labeled as the CPU fan was found. "
            "Motherboard sensors often have generic names such as fan1. "
            "We do not guess which physical fan those names represent.\n\n"
            "The fan may still be spinning. A hub or driver may also prevent "
            "its speed from being reported."
        )
        missing_gpu_fan = (
            "No readable GPU fan-speed sensor was found through the supported "
            "Linux sensor interface. The driver or hardware may not expose it, "
            "or this prototype may not support its interface yet.\n\n"
            "This does not tell us whether the fan is spinning."
        )
        self.cards = {}
        grid = QGridLayout()
        grid.setSpacing(14)
        for i, (key, name, explanation) in enumerate((
            ("cpu", "CPU", missing_temp),
            ("gpu", "GPU", missing_temp),
            ("cpu_fan", "CPU Fan", missing_cpu_fan),
            ("gpu_fan", "GPU Fan", missing_gpu_fan),
            ("memory", "Memory", ""),
            ("storage", "Storage", ""),
        )):
            card = Card(name, explanation)
            card.setMinimumHeight(190)
            self.cards[key] = card
            grid.addWidget(card, i // 3, i % 3)
        for column in range(3):
            grid.setColumnStretch(column, 1)
        for row in range(2):
            grid.setRowStretch(row, 1)
        layout.addLayout(grid, 1)

        cpu = next((
            line.split(":", 1)[1].strip()
            for line in read("/proc/cpuinfo").splitlines()
            if line.startswith("model name") and ":" in line
        ), "Processor model unavailable")
        gpu = graphics_name()
        self.cards["cpu"].model.setText(cpu)
        self.cards["gpu"].model.setText(gpu)
        self.cards["cpu_fan"].model.setText("Explicitly identified CPU fan")
        self.cards["gpu_fan"].model.setText("Graphics cooling")
        self.cards["memory"].model.setText("Available-memory based usage")
        self.cards["storage"].model.setText("System filesystem /")

        footer = QFrame()
        footer.setObjectName("footer")
        columns = QHBoxLayout(footer)
        columns.setContentsMargins(16, 14, 16, 14)
        columns.setSpacing(24)
        for heading, text in (
            ("Installed hardware", f"{cpu}\n{gpu}"),
            ("Linux", read("/etc/os-release")),
            ("Maintenance", "Last check: Not run\nLast cleanup: Not run"),
        ):
            if heading == "Linux":
                text = next((
                    line.split("=", 1)[1].strip('"')
                    for line in text.splitlines()
                    if line.startswith("PRETTY_NAME=")
                ), "Linux")
            section = QVBoxLayout()
            header = QLabel(heading)
            header.setObjectName("footerHeading")
            section.addWidget(header)
            label = QLabel(text)
            label.setObjectName("muted")
            label.setWordWrap(True)
            section.addWidget(label)
            columns.addLayout(section, 1)
        layout.addWidget(footer)

        self.status = QLabel("Read-only build 0.1.1 • Maintenance buttons are not enabled")
        self.status.setObjectName("muted")
        layout.addWidget(self.status)
        self.results = ResultsView()
        self.results.setReadOnly(True)
        self.results.setMinimumHeight(100)
        self.results.setPlaceholderText("Maintenance scan results will appear here.")
        layout.addWidget(self.results)
        self.clear_cache_button = QPushButton('Clear cached downloads…')
        self.clear_cache_button.setStyleSheet('font-size: 14px; padding: 8px;')
        self.clear_cache_button.setToolTip('Review the cleanup preview first. This removes APT downloads only.')
        self.clear_cache_button.setEnabled(False)
        self.clear_cache_button.clicked.connect(self.confirm_cache_cleanup)
        layout.addWidget(self.clear_cache_button)
        self.last_cleanup = 'Not run'
        self.scan_worker = None
        self.status.setText(
            "Ready • Check your computer, review updates, or preview cleanup"
        )
        psutil.cpu_percent()
        self.refresh()
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh)
        self.timer.start(2000)




    def confirm_cache_cleanup(self):
        if self.scan_worker is not None:
            return
        count, size, complete = cache_download_size()
        if not complete or count <= 0 or size <= 0:
            self.clear_cache_button.setEnabled(False)
            self.clear_cache_button.setToolTip('Run Free up space for a fresh cleanup preview.')
            self.status.setText('No cached downloads available — nothing requested for deletion'
                                if complete else 'Cache measurement unavailable — run Free up space again')
            return
        measured = f'{count} cached .deb files totaling {size / 1024**2:.1f} MiB.'
        if not complete:
            measured += ' The measurement may be incomplete.'
        answer = QMessageBox.question(
            self, 'Clear cached downloads?',
            measured + '\n\n'
            'Clear APT’s downloaded package files, including partial downloads? '
            'They will need to be downloaded again if required.\n\n'
            'Installed applications, kernels, personal files, and settings '
            'will not be removed. Administrator permission is required.',
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No
        )
        if answer != QMessageBox.StandardButton.Yes:
            self.status.setText('Cache cleanup canceled — nothing requested for deletion')
            return
        self.install_button.setEnabled(False)
        self.check_button.setEnabled(False)
        if hasattr(self, 'history_choices'):
            self.history_choices.setEnabled(False)
        self.cleanup_button.setEnabled(False)
        self.clear_cache_button.setEnabled(False)
        self.clear_cache_button.setText('Clearing cached downloads…')
        self.status.setText('Waiting for authorization / clearing APT downloads…')
        self.scan_worker = CacheCleanup(self)
        self.scan_worker.completed.connect(self.show_cache_cleanup)
        self.scan_worker.finished.connect(self.scan_finished)
        self.scan_worker.start()

    def show_cache_cleanup(self, summary, report, attention):
        self.status.setText(summary)
        self.results.setPlainText(report)
        if summary == 'Cache cleanup completed':
            self.last_cleanup = datetime.now().strftime('%Y-%m-%d %H:%M') + ' — APT downloads'
            for label in self.findChildren(QLabel):
                if label.text().startswith('Last check:'):
                    label.setText(label.text().split('Last cleanup:', 1)[0] + 'Last cleanup: ' + self.last_cleanup)
        self.clear_cache_button.setText('Clear cached downloads…')
        # Require a new preview before another deletion attempt.
        self.clear_cache_button.setEnabled(False)
        if summary == 'Cache cleanup not authorized':
            QMessageBox.information(self, summary, report)
        elif attention:
            message = QMessageBox(self)
            message.setIcon(QMessageBox.Icon.Warning)
            message.setWindowTitle(summary)
            message.setText(summary)
            message.setInformativeText('Review the results for guidance. Cleanup may be incomplete.')
            message.setDetailedText(report)
            message.exec()


    def start_update_preview(self):
        if self.scan_worker is not None:
            return
        self.check_button.setEnabled(False)
        if hasattr(self, 'history_choices'):
            self.history_choices.setEnabled(False)
        self.cleanup_button.setEnabled(False)
        self.install_button.setEnabled(False)
        self.install_button.setText('Reviewing updates…')
        self.clear_cache_button.setEnabled(False)
        self.status.setText('Preparing update review — nothing will be installed')
        self.results.setPlainText('Asking APT to simulate an upgrade without package removals…')
        self.scan_worker = UpdatePreview(self)
        self.scan_worker.completed.connect(self.show_update_preview)
        self.scan_worker.finished.connect(self.scan_finished)
        self.scan_worker.start()

    def show_update_preview(self, summary, report, attention):
        self.status.setText(summary)
        self.results.setPlainText(report)
        if attention:
            message = QMessageBox(self)
            message.setIcon(QMessageBox.Icon.Warning)
            message.setWindowTitle('Update review')
            message.setText(summary)
            message.setInformativeText('No installation was requested. Review the details for guidance.')
            message.setDetailedText(report)
            message.exec()

    def start_cleanup_preview(self):
        if self.scan_worker is not None:
            return
        self.install_button.setEnabled(False)
        self.check_button.setEnabled(False)
        if hasattr(self, 'history_choices'):
            self.history_choices.setEnabled(False)
        self.clear_cache_button.setEnabled(False)
        self.cleanup_button.setEnabled(False)
        self.cleanup_button.setText("Preparing preview…")
        self.status.setText("Preparing cleanup preview — nothing will be deleted.")
        self.results.setPlainText(
            "Measuring cached downloads and simulating unused-package removal…"
        )
        self.scan_worker = CleanupPreview(self)
        self.scan_worker.completed.connect(self.show_cleanup_preview)
        self.scan_worker.finished.connect(self.scan_finished)
        self.scan_worker.start()

    def show_cleanup_preview(self, summary, report, attention):
        count, size, complete = getattr(self.scan_worker, 'cache_measurement', (0, 0, False))
        self.clear_cache_button.setEnabled(
            not attention and complete and count > 0 and size > 0 and
            bool(find_tool('apt-get')) and bool(find_tool('pkexec')))
        self.clear_cache_button.setToolTip(
            'Review and clear downloaded APT installers.' if self.clear_cache_button.isEnabled()
            else 'No verified cached downloads are available to clear. Run Free up space for a fresh preview.')
        self.status.setText(summary)
        self.results.setPlainText(report)
        if attention:
            message = QMessageBox(self)
            message.setIcon(QMessageBox.Icon.Warning)
            message.setWindowTitle("Cleanup preview")
            message.setText(summary)
            message.setInformativeText(
                "Nothing was deleted. Review the details for guidance."
            )
            message.setDetailedText(report)
            message.exec()

    def start_scan(self):
        if self.scan_worker is not None:
            return
        self.install_button.setEnabled(False)
        self.check_button.setEnabled(False)
        if hasattr(self, 'history_choices'):
            self.history_choices.setEnabled(False)
        self.clear_cache_button.setEnabled(False)
        self.check_button.setText("Checking…")
        self.status.setText("Checking… Approve the administrator prompt to refresh update lists.")
        self.results.setPlainText(
            "Scan running. Update lists will be refreshed after authorization. "
            "No installation, cleanup, or repair will be performed."
        )
        self.cleanup_button.setEnabled(False)
        self.scan_worker = MaintenanceScan(self)
        self.scan_worker.completed.connect(self.show_scan_results)
        self.scan_worker.finished.connect(self.scan_finished)
        self.scan_worker.start()

    def show_scan_results(self, summary, report, attention):
        timestamp = __import__("datetime").datetime.now().strftime("%Y-%m-%d %H:%M")
        self.status.setText(f"{summary} • {timestamp}")
        self.results.setPlainText(report)
        for label in self.findChildren(QLabel):
            if label.text().startswith("Last check:"):
                label.setText(
                    f"Last check: {timestamp}\n"
                    f"See results for refresh status\nLast cleanup: {self.last_cleanup}"
                )
        if summary == "Update check not authorized":
            QMessageBox.information(
                self,
                "Update check not authorized",
                "Administrator permission was not granted.\n\n"
                "No fresh update count is available. "
                "You can try again whenever you are ready.\n\n"
                "Local disk, cache, and package-status results remain "
                "available in the results panel."
            )
        elif attention:
            message = QMessageBox(self)
            message.setIcon(QMessageBox.Icon.Warning)
            message.setWindowTitle("Maintenance check needs attention")
            message.setText(summary)
            message.setInformativeText(
                "Read the guidance in the results panel. "
                "No software installation, removal, or repair was requested. "
                "Package lists may have been refreshed."
            )
            message.setDetailedText(report)
            message.exec()

    def scan_finished(self):
        worker = self.scan_worker
        self.scan_worker = None
        if worker is not None:
            worker.deleteLater()
        self.check_button.setText("Check my computer")
        self.check_button.setEnabled(True)
        self.install_button.setEnabled(True)
        self.install_button.setText('Install updates')
        self.cleanup_button.setEnabled(True)
        self.cleanup_button.setText("Free up space")
        if hasattr(self, 'history_choices'):
            self.history_choices.setEnabled(bool(self.history_entries))

    def closeEvent(self, event):
        if self.scan_worker is not None:
            self.status.setText(
                "Please wait for the current check to finish before closing."
            )
            event.ignore()
        else:
            event.accept()

    def refresh(self):
        temps, fans = sensors()
        for key, chips, preferred in (
            ("cpu", ("k10temp", "coretemp", "zenpower"),
             ("tctl", "tdie", "package id 0")),
            ("gpu", ("amdgpu", "nouveau", "radeon"), ("edge",)),
        ):
            matches = [s for s in temps if s[0].lower() in chips]
            matches.sort(key=lambda s: s[1].lower() not in preferred)
            usage = psutil.cpu_percent() if key == "cpu" else None
            if matches:
                chip, label, value = matches[0]
                if key == "gpu":
                    usage = gpu_usage(chip, label)
                detail = f"{chip} • {label}"
                if usage is not None:
                    detail += f" • {usage:.0f}% use"
                if key == 'gpu' and usage is None:
                    detail += ' • Usage: Not Reporting'
                self.cards[key].display(
                    f"{value:.0f} °C", detail, value, usage
                )
                if key == 'gpu' and usage is None:
                    self.cards[key].explanation = (
                        'The graphics driver is not providing a readable GPU usage percentage '
                        'through the supported sensor interface. Temperature is still shown. '
                        'No additional permissions or driver changes are needed to use the app.'
                    )
                    self.cards[key].info.setAccessibleName('Explain unavailable GPU usage')
                    self.cards[key].info.show()
            else:
                if key == "gpu":
                    self.cards[key].explanation = self.cards[key].temperature_explanation
                    self.cards[key].info.setAccessibleName("Explain unavailable GPU temperature")
                self.cards[key].display("Not Reporting", "Temperature unavailable")

        cpu_fans = [
            f for f in fans
            if "cpu" in f[1].lower()
            and f[0].lower() not in ("amdgpu", "nouveau", "radeon")
        ]
        gpu_fans = [
            f for f in fans if f[0].lower() in ("amdgpu", "nouveau", "radeon")
        ]
        for key, matches in (("cpu_fan", cpu_fans), ("gpu_fan", gpu_fans)):
            if matches:
                chip, label, rpm = matches[0]
                note = f"{chip} • {label}"
                if rpm == 0:
                    note += " • Sensor reports zero; physical state unverified"
                self.cards[key].display(f"{rpm:,.0f} RPM", note, rpm)
            else:
                self.cards[key].display("Not Reporting", "Select ⓘ for an explanation")

        ram = psutil.virtual_memory()
        used = (ram.total - ram.available) / 1024**3
        self.cards["memory"].display(
            f"{used:.1f} / {ram.total / 1024**3:.1f} GiB",
            f"{ram.percent:.0f}% use", ram.percent, ram.percent
        )
        disk = psutil.disk_usage("/")
        free_percent = disk.free / disk.total * 100
        self.cards["storage"].display(
            f"{disk.free / 1024**3:.1f} GiB free",
            f"of {disk.total / 1024**3:.1f} GiB • {free_percent:.0f}% free",
            disk.percent, disk.percent
        )


# Dashboard drive monitoring: independent from maintenance actions.
import json
import time
import tempfile
from datetime import datetime
from PySide6.QtWidgets import QCheckBox, QScrollArea, QTableWidget, QTableWidgetItem, QHeaderView, QGroupBox


def find_tool(name):
    return shutil.which(name) or next((str(p / name) for p in
        (Path('/usr/sbin'), Path('/sbin')) if (p / name).is_file()), None)


def discover_drives():
    command = find_tool('lsblk')
    if not command:
        raise RuntimeError('lsblk is not installed. Install util-linux using your distribution package manager.')
    result = subprocess.run([command, '--json', '--bytes', '--paths', '--output',
        'NAME,TYPE,SIZE,MODEL,TRAN,SERIAL,WWN,MOUNTPOINTS'],
        capture_output=True, text=True, timeout=15)
    if result.returncode:
        raise RuntimeError(result.stderr.strip() or 'Drive discovery failed.')
    roots = json.loads(result.stdout).get('blockdevices', [])
    drives = []
    seen = set()
    def visit(node):
        if node.get('type') == 'disk' and node.get('name') not in seen:
            seen.add(node['name'])
            identity = node.get('wwn') or node.get('serial')
            key = ('id:' + str(identity)) if identity else ('session:' + node['name'])
            mounts = []
            def collect(entry):
                for mount in entry.get('mountpoints') or []:
                    if mount and mount not in mounts:
                        mounts.append(mount)
                for child in entry.get('children') or []:
                    collect(child)
            collect(node)
            drives.append(dict(key=key, path=node['name'], model=(node.get('model') or 'Storage drive').strip(),
                size=int(node.get('size') or 0), transport=node.get('tran') or 'Unknown', mounts=mounts))
        for child in node.get('children') or []:
            visit(child)
    for root in roots:
        visit(root)
    return drives


def decode_smart(data, returncode):
    messages = [m.get('string', '') for m in data.get('smartctl', {}).get('messages', [])]
    reason = '\n'.join(messages)
    # Command/open/SMART-command failure bits. Health bits are NOT command errors.
    if returncode < 0 or returncode & 7:
        return None, None, reason or 'SMART data is unavailable: permissions, standby, unsupported device, or adapter.'
    health = None
    passed = data.get('smart_status', {}).get('passed')
    if passed is False or returncode & 8:
        health = 'Failure reported'
    elif passed is True:
        health = 'SMART passed'
    if returncode & (16 | 32 | 64 | 128):
        health = 'Review SMART warnings'
    nvme = data.get('nvme_smart_health_information_log', {})
    if nvme.get('critical_warning', 0):
        health = 'Critical warning'
    temperature = data.get('temperature', {}).get('current')
    if temperature is None:
        temperature = nvme.get('temperature')
    if temperature is not None and not isinstance(temperature, (int, float)):
        temperature = None
    return health, temperature, reason


def monitor_reading(drive):
    try:
        report = json.loads(Path('/run/linux-companion/drives.json').read_text())
        entry = report.get('drives', {}).get(drive['key'])
        if report.get('schema') != 1 or not entry or entry.get('path') != drive['path']:
            return None
        age = time.time() - float(entry['sampled_at'])
        if not 0 <= age <= 180:
            return None
        return entry
    except (OSError, ValueError, KeyError, TypeError):
        return None


def smart_read(drive, authorize=False):
    entry = monitor_reading(drive) if not authorize else None
    if entry is not None:
        health, temperature, reason = decode_smart(entry['data'], entry['returncode'])
        return health, temperature, reason

    tool = find_tool('smartctl')
    if not tool:
        return None, None, 'smartctl is not installed. Install smartmontools using your distribution package manager.'
    args = [tool, '-j', '-n', 'standby,2', '-H', '-A', drive['path']]
    if authorize:
        pkexec = find_tool('pkexec')
        if not pkexec:
            return None, None, 'Administrator authorization is unavailable (pkexec missing).'
        args.insert(0, pkexec)
    try:
        result = subprocess.run(args, capture_output=True, text=True, timeout=45)
        try:
            data = json.loads(result.stdout)
        except (ValueError, TypeError):
            return None, None, result.stderr.strip() or 'No readable SMART JSON returned. Permission may be required.'
        return decode_smart(data, result.returncode)
    except (OSError, subprocess.TimeoutExpired) as error:
        return None, None, f'Reading could not complete: {error}'


class DriveWorker(QThread):
    ready = Signal(object, str)

    def __init__(self, parent, target=None):
        super().__init__(parent)
        self.target = target

    def run(self):
        try:
            drives = discover_drives()
            if self.target:
                key, path = self.target
                # Check identity again immediately before requesting access.
                drives = [d for d in drives if d['key'] == key and d['path'] == path]
                if not drives:
                    raise RuntimeError('The selected drive disconnected or changed. Refresh the drive list.')
            rows = []
            for drive in drives:
                if self.isInterruptionRequested():
                    break
                health, temp, reason = smart_read(drive, bool(self.target))
                filesystems = []
                seen_fs = set()
                for mount in sorted(drive['mounts'], key=lambda m: (m != '/', m.startswith('/var/lib/'), len(m))):
                    try:
                        stat = os.stat(mount)
                        if stat.st_dev in seen_fs:
                            continue
                        seen_fs.add(stat.st_dev)
                        usage = shutil.disk_usage(mount)
                        filesystems.append(f'{mount}: {usage.free / 1024**3:.1f} GiB free / {usage.total / 1024**3:.1f} GiB')
                    except OSError:
                        continue
                drive.update(health=health, temperature=temp, reason=reason,
                    space='\n'.join(filesystems) or 'Not mounted — free space unavailable',
                    checked=datetime.fromtimestamp((monitor_reading(drive) or {}).get('sampled_at', time.time())).strftime('%H:%M:%S'))
                rows.append(drive)
            self.ready.emit(rows, '')
        except Exception as error:
            self.ready.emit([], str(error))


class DashboardCompanion(Companion):
    def __init__(self):
        super().__init__()
        self.setWindowTitle('Linux Companion By RMD — 0.2.34')
        self.preferences_file = Path(__file__).resolve().parent / 'display_preferences.json'
        self.preferences = {}
        self.preference_error = ''
        try:
            if self.preferences_file.exists():
                self.preferences = json.loads(self.preferences_file.read_text())
                if not isinstance(self.preferences, dict):
                    raise ValueError('Expected a settings object.')
                for section in ('cards', 'fields', 'selected_drives'):
                    if not isinstance(self.preferences.get(section, {}), dict):
                        raise ValueError(f'Invalid settings section: {section}')
        except (OSError, ValueError) as error:
            self.preferences = {}
            self.preference_error = f'Could not load display preferences: {error}'
        self.drive_worker = None
        self.drive_rows = {}
        self.drive_checks = {}
        content = self.centralWidget()
        layout = content.layout()
        title = layout.takeAt(0).widget()
        heading = QHBoxLayout()
        heading.addWidget(title)
        heading.addStretch()
        customize = QPushButton('Customize display')
        customize.setStyleSheet('font-size: 13px; padding: 7px;')
        customize.setCheckable(True)
        heading.addWidget(customize)
        layout.insertLayout(0, heading)

        self.options = QFrame()
        options_layout = QVBoxLayout(self.options)
        self.options.setObjectName('displayOptions')
        options_layout.addWidget(QLabel('Choose what appears on your dashboard. Changes save automatically.'))
        groups = QHBoxLayout()
        groups.setSpacing(18)
        hardware_group = QGroupBox('Hardware cards')
        hardware_layout = QVBoxLayout(hardware_group)
        self.card_checks = {}
        names = {'cpu': 'CPU', 'gpu': 'Graphics card (GPU)', 'cpu_fan': 'CPU fan',
                 'gpu_fan': 'Graphics card fan', 'memory': 'Memory (RAM)', 'storage': 'System space summary'}
        for key, card in self.cards.items():
            check = QCheckBox(names.get(key, key))
            check.setChecked(self.preferences.get('cards', {}).get(key, True))
            check.toggled.connect(self.apply_preferences)
            self.card_checks[key] = check
            if key != 'storage':
                hardware_layout.addWidget(check)
            else:
                # Compatibility with older saved settings; drive cards replace this summary.
                check.hide()
        hardware_layout.addStretch()
        groups.addWidget(hardware_group, 1)
        drives_group = QGroupBox('Drives to show')
        self.drive_options = QVBoxLayout(drives_group)
        reading_group = QGroupBox('Drive readings')
        readings_layout = QVBoxLayout(reading_group)
        self.field_checks = {}
        for key, label in [('drives', 'Show drive cards'), ('health', 'Health'),
                           ('temperature', 'Temperature'), ('space', 'Used / free space')]:
            check = QCheckBox(label)
            check.setChecked(self.preferences.get('fields', {}).get(key, True))
            check.toggled.connect(self.apply_preferences)
            self.field_checks[key] = check
            if key == 'drives':
                self.drive_options.addWidget(check)
            else:
                readings_layout.addWidget(check)
        hint = QLabel('These readings apply to all selected drives.')
        hint.setWordWrap(True)
        hint.setObjectName('muted')
        readings_layout.addWidget(hint)
        readings_layout.addStretch()
        groups.addWidget(drives_group, 2)
        groups.addWidget(reading_group, 1)
        options_layout.addLayout(groups)
        done = QPushButton('Done')
        done.setStyleSheet('font-size: 14px; padding: 7px;')
        done.clicked.connect(lambda: customize.setChecked(False))
        options_layout.addWidget(done, 0, Qt.AlignmentFlag.AlignRight)
        self.options.setStyleSheet(
            'QFrame#displayOptions { background: #202421; border: 1px solid #435344; border-radius: 9px; }'
            'QGroupBox { border: 1px solid #414b43; border-radius: 7px; margin-top: 12px; padding: 12px; font-size: 14px; font-weight: bold; }'
            'QGroupBox::title { subcontrol-origin: margin; left: 10px; padding: 0 5px; color: #c3e1ba; }'
            'QCheckBox { font-size: 13px; spacing: 9px; padding: 4px 0; }'
            'QCheckBox::indicator { width: 18px; height: 18px; border: 2px solid #7e8b80; border-radius: 3px; background: #171b18; }'
            'QCheckBox::indicator:checked { background: #75d64f; border-color: #9be87c; }'
        )
        self.settings_note = QLabel(self.preference_error)
        self.settings_note.setWordWrap(True)
        options_layout.addWidget(self.settings_note)
        self.options.hide()
        customize.toggled.connect(self.options.setVisible)
        layout.insertWidget(1, self.options)

        self.drive_panel = QFrame()
        self.drive_panel.setObjectName('footer')
        panel_layout = QVBoxLayout(self.drive_panel)
        controls = QHBoxLayout()
        controls.addWidget(QLabel('CONNECTED DRIVES'))
        controls.addStretch()
        self.refresh_drives_button = QPushButton('Refresh drives')
        self.refresh_drives_button.setStyleSheet('font-size: 13px; padding: 6px;')
        self.refresh_drives_button.clicked.connect(self.refresh_drives)
        controls.addWidget(self.refresh_drives_button)
        panel_layout.addLayout(controls)
        self.drive_note = QLabel('Discovering drives… No administrator prompts during automatic monitoring.')
        self.drive_note.setWordWrap(True)
        panel_layout.addWidget(self.drive_note)
        self.drive_cards_area = QWidget()
        self.drive_cards_grid = QGridLayout(self.drive_cards_area)
        self.drive_cards_grid.setContentsMargins(0, 0, 0, 0)
        self.drive_cards_grid.setSpacing(14)
        panel_layout.addWidget(self.drive_cards_area)
        # Insert above the footer; results and maintenance remain separate.
        layout.insertWidget(layout.count() - 4, self.drive_panel)

        # Scroll the single dashboard rather than squeezing cards when drives are added.
        self.takeCentralWidget()
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(content)
        self.setCentralWidget(scroll)
        self.hardware_grid = next((layout.itemAt(i).layout() for i in range(layout.count())
            if isinstance(layout.itemAt(i).layout(), QGridLayout)), None)
        self.apply_preferences(save=False)
        self.drive_timer = QTimer(self)
        self.drive_timer.timeout.connect(self.refresh_drives)
        self.drive_timer.start(60000)
        self.refresh_drives()
        self.status.setText('Build 0.2.34 • Ready • Maintenance actions require review and permission')

    def apply_preferences(self, _checked=None, save=True):
        if not hasattr(self, 'drive_panel'):
            return
        visible = []
        for key, card in self.cards.items():
            shown = self.card_checks[key].isChecked() and key != 'storage'
            card.setVisible(shown)
            if self.hardware_grid:
                self.hardware_grid.removeWidget(card)
            if shown:
                visible.append(card)
        if self.hardware_grid:
            for index, card in enumerate(visible):
                self.hardware_grid.addWidget(card, index // 3, index % 3)
            for row in range(2):
                self.hardware_grid.setRowStretch(row, 1 if row * 3 < len(visible) else 0)
        self.drive_panel.setVisible(self.field_checks['drives'].isChecked())
        self.render_drives()
        if save:
            self.save_preferences()

    def save_preferences(self):
        preferences = dict(self.preferences)
        preferences['cards'] = {key: check.isChecked() for key, check in self.card_checks.items()}
        preferences['fields'] = {key: check.isChecked() for key, check in self.field_checks.items()}
        selections = dict(preferences.get('selected_drives', {}))
        # /dev/sdX names can change: never persist a selection without hardware identity.
        selections.update({key: check.isChecked() for key, check in self.drive_checks.items() if not key.startswith('session:')})
        preferences['selected_drives'] = selections
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(mode='w', dir=self.preferences_file.parent,
                    prefix='.display-', suffix='.json', delete=False) as file:
                temporary = file.name
                json.dump(preferences, file, indent=2)
            os.replace(temporary, self.preferences_file)
            self.preferences = preferences
            self.settings_note.setText('Saved')
        except OSError as error:
            self.settings_note.setText(f'Could not save preferences: {error}')
        finally:
            if temporary and Path(temporary).exists():
                Path(temporary).unlink()

    def refresh_drives(self, _checked=False, target=None):
        if self.drive_worker is not None:
            return
        self.refresh_drives_button.setEnabled(False)
        self.drive_note.setText('Reading drive status in the background…')
        self.drive_worker = DriveWorker(self, target)
        self.drive_worker.ready.connect(lambda rows, error: self.receive_drives(rows, error, bool(target)))
        self.drive_worker.finished.connect(self.drive_finished)
        self.drive_worker.start()

    def receive_drives(self, rows, error, partial):
        if error:
            self.drive_note.setText('Drive discovery unavailable: ' + error)
            if not partial:
                self.drive_rows = {}
                self.render_drives()
            return
        previous_rows = self.drive_rows
        if not partial:
            self.drive_rows = {}
        for row in rows:
            previous = previous_rows.get(row['key'], {})
            row['retained'] = []
            row['sample_times'] = {}
            for field in ('health', 'temperature'):
                if row.get(field) is not None:
                    row['sample_times'][field] = row['checked']
                elif previous.get(field) is not None:
                    row[field] = previous[field]
                    row['sample_times'][field] = previous.get('sample_times', {}).get(field, previous['checked'])
                    row['retained'].append(field)
            self.drive_rows[row['key']] = row
        for key, row in self.drive_rows.items():
            if key not in self.drive_checks:
                check = QCheckBox(f"{Path(row['path']).name}" + (' — Main drive' if '/' in row['mounts'] else ''))
                check.setToolTip(row['model'])
                check.setToolTip(row['model'] + (' • Selection applies this session only.' if key.startswith('session:') else ' • Selection follows the drive identity.'))
                check.setChecked(self.preferences.get('selected_drives', {}).get(key, True))
                check.toggled.connect(self.apply_preferences)
                self.drive_checks[key] = check
                self.drive_options.addWidget(check)
        for key, check in self.drive_checks.items():
            check.setVisible(key in self.drive_rows)
        self.drive_note.setText(
            f'{len(self.drive_rows)} drives detected • ' + ('Background monitor connected • ' if Path('/run/linux-companion/drives.json').exists() else 'Background monitor not enabled • ') + 'Select ⓘ for help.')
        self.render_drives()

    def render_drives(self):
        if not hasattr(self, 'drive_cards_grid'):
            return
        while self.drive_cards_grid.count():
            item = self.drive_cards_grid.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        rows = [row for key, row in self.drive_rows.items()
                if key in self.drive_checks and self.drive_checks[key].isChecked()]
        rows.sort(key=lambda row: '/' not in row['mounts'])
        for index, row in enumerate(rows):
            main = '/' in row['mounts']
            card = QFrame()
            card.setObjectName('card')
            card.setMinimumHeight(190)
            inside = QVBoxLayout(card)
            inside.setContentsMargins(18, 16, 18, 16)
            heading = QHBoxLayout()
            brand = row['model'].split()[0]
            for prefix, manufacturer in [('WDC', 'Western Digital'), ('WD ', 'Western Digital'), ('ST', 'Seagate'), ('TOSHIBA', 'Toshiba'), ('TEAM', 'TeamGroup'), ('Samsung', 'Samsung'), ('Lexar', 'Lexar')]:
                if row['model'].upper().startswith(prefix.upper()):
                    brand = manufacturer
                    break
            name = QLabel(Path(row['path']).name + (' • Main drive' if main else ''))
            name.setObjectName('cardTitle')
            heading.addWidget(name)
            heading.addStretch()
            info = QPushButton('ⓘ')
            info.setAccessibleName('Drive reading information')
            info.setStyleSheet('font-size: 16px; padding: 3px;')
            info.setFixedSize(30, 30)
            info.clicked.connect(lambda checked=False, data=dict(row): self.drive_information(data))
            heading.addWidget(info)
            inside.addLayout(heading)
            model = QLabel(row['model'])
            model.setWordWrap(True)
            model.setObjectName('muted')
            inside.addWidget(model)
            if self.field_checks['space'].isChecked():
                summary = row['space'].split('\n')[0]
                if 'GiB free' in summary:
                    summary = summary.split(': ', 1)[-1]
                elif not row['mounts']:
                    summary = f"{row['size'] / 1024**3:.0f} GiB • Not mounted"
                value = QLabel(summary)
                value.setWordWrap(True)
                value.setStyleSheet('font-size: 19px; color: #ededed; font-weight: bold;')
                inside.addWidget(value)
            if self.field_checks['temperature'].isChecked():
                temperature = f"{row['temperature']:g} °C" if row['temperature'] is not None else 'Not Reporting'
                temperature_label = 'Temperature: ' + temperature
                if 'temperature' in row.get('retained', []):
                    temperature_label += ' • Last read ' + row['sample_times']['temperature']
                inside.addWidget(QLabel(temperature_label))
            if self.field_checks['health'].isChecked():
                health = {'SMART passed': 'No SMART failure reported'}.get(row['health'], row['health'])
                health_label = 'Health: ' + (health or 'Not Reporting')
                if 'health' in row.get('retained', []):
                    health_label += ' • Last read ' + row['sample_times']['health']
                inside.addWidget(QLabel(health_label))
            if row.get('retained'):
                note = QLabel('Could not refresh protected readings. Select ⓘ to read again.')
                note.setWordWrap(True)
                note.setObjectName('muted')
                inside.addWidget(note)
            inside.addStretch()
            self.drive_cards_grid.addWidget(card, index // 3, index % 3)
        for column in range(3):
            self.drive_cards_grid.setColumnStretch(column, 1)
        if not rows:
            self.drive_cards_grid.addWidget(QLabel('No drives selected or detected.'), 0, 0)

    def drive_information(self, row):
        message = QMessageBox(self)
        message.setWindowTitle(row['model'])
        message.setText('About this drive’s readings')
        message.setInformativeText(
            'Not Reporting may mean permission is needed, the drive is asleep, '
            'or its connection does not provide that reading. A passing SMART '
            'result does not guarantee a drive will remain healthy.\n\n'
            'Space shown belongs to mounted filesystems. Nothing is mounted '
            'or cleaned by monitoring. Readings refresh once a minute.')
        message.setDetailedText(row['path'] + '\n' + row['space'] + '\n\n' + (row['reason'] or 'No additional device message.'))
        message.setStandardButtons(QMessageBox.StandardButton.Close)
        access = None
        if row['health'] is None or row['temperature'] is None or row.get('retained'):
            access = message.addButton('Read protected readings…', QMessageBox.ButtonRole.ActionRole)
        message.exec()
        if access is not None and message.clickedButton() == access:
            self.authorize_drive(row)

    def authorize_drive(self, row):
        if self.drive_worker is not None:
            return
        choice = QMessageBox.question(self, 'Read drive health and temperature',
            f"Request administrator permission to read SMART data for {row['model']} ({row['path']})?\n\n"
            'No settings will be changed and no self-test will start. '
            'A sleeping drive may be skipped. This does not grant permanent access.',
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No)
        if choice == QMessageBox.StandardButton.Yes:
            self.refresh_drives(target=(row['key'], row['path']))

    def drive_finished(self):
        worker = self.drive_worker
        self.drive_worker = None
        if worker:
            worker.deleteLater()
        self.refresh_drives_button.setEnabled(True)

    def closeEvent(self, event):
        if self.drive_worker is not None:
            self.drive_worker.requestInterruption()
            self.drive_note.setText('Waiting for the current drive read to finish before closing. Please close again afterward.')
            event.ignore()
            return
        super().closeEvent(event)



# Local maintenance history. Records contain results, never authentication credentials.
from PySide6.QtWidgets import QComboBox


class HistoryCompanion(DashboardCompanion):
    def __init__(self):
        super().__init__()
        self.history_path = Path(__file__).resolve().parent / 'maintenance_history.json'
        self.history_entries = []
        self.history_latest = {}
        self.history_writable = True
        self.history_issue = ''
        try:
            if self.history_path.exists():
                data = json.loads(self.history_path.read_text())
                if not isinstance(data, dict) or data.get('schema') != 1 or not isinstance(data.get('entries'), list):
                    raise ValueError('Unsupported history format')
                for entry in data['entries'][-100:]:
                    if not isinstance(entry, dict) or not all(isinstance(entry.get(k), str) for k in ('time', 'kind', 'summary', 'report')):
                        raise ValueError('Invalid history record')
                    datetime.fromisoformat(entry['time'])
                    self.history_entries.append({k:entry[k] for k in ('time', 'kind', 'summary', 'report')})
                latest = data.get('latest', {})
                if not isinstance(latest, dict):
                    raise ValueError('Invalid latest-action metadata')
                for kind, entry in latest.items():
                    if kind not in ('check', 'cleanup') or not isinstance(entry, dict) or not all(isinstance(entry.get(k), str) for k in ('time', 'kind', 'summary', 'report')):
                        raise ValueError('Invalid latest-action record')
                    datetime.fromisoformat(entry['time'])
                    self.history_latest[kind] = entry
        except (OSError, ValueError, TypeError) as error:
            self.history_entries = []
            self.history_latest = {}
            self.history_writable = False
            self.history_issue = f'History could not be loaded; existing file was left unchanged: {error}'
        content = self.centralWidget().widget()
        layout = content.layout()
        controls = QHBoxLayout()
        controls.addWidget(QLabel('Maintenance history'))
        self.history_choices = QComboBox()
        self.history_choices.setMinimumContentsLength(28)
        self.history_choices.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        controls.addWidget(self.history_choices, 1)
        self.history_choices.setToolTip('Select an action to display its saved result immediately.')
        # activated is emitted for user choices, including reselecting the current
        # entry. Programmatic repopulation must not replace a fresh result.
        self.history_choices.activated.connect(lambda _index: self.view_history())
        self.history_note = QLabel(self.history_issue)
        self.history_note.setWordWrap(True)
        self.history_note.setObjectName('muted')
        result_index = next(i for i in range(layout.count()) if layout.itemAt(i).widget() is self.results)
        layout.insertLayout(result_index, controls)
        layout.insertWidget(result_index+1, self.history_note)
        self.populate_history()
        self.restore_history_footer()
        if self.history_entries:
            self.view_history()

    def populate_history(self):
        self.history_choices.clear()
        for entry in reversed(self.history_entries):
            when = datetime.fromisoformat(entry['time']).strftime('%Y-%m-%d %H:%M:%S')
            self.history_choices.addItem(f"{when} — {entry['summary']}")
        self.history_choices.setEnabled(bool(self.history_entries) and self.scan_worker is None)

    def record_history(self, kind, summary, report):
        if not self.history_writable:
            self.history_note.setText(self.history_issue + ' New results are not being saved.')
            return
        entry = dict(time=datetime.now().astimezone().isoformat(timespec='seconds'),
                     kind=kind, summary=summary, report=report[:100000])
        entries = (self.history_entries + [entry])[-100:]
        latest = dict(self.history_latest)
        if kind == 'check' or (kind == 'cleanup' and summary == 'Cache cleanup completed'):
            latest[kind] = entry
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(mode='w', dir=self.history_path.parent,
                    prefix='.maintenance-history-', suffix='.json', delete=False) as file:
                temporary = file.name
                os.fchmod(file.fileno(), 0o600)
                json.dump({'schema':1, 'entries':entries, 'latest':latest}, file, indent=2)
                file.flush()
                os.fsync(file.fileno())
            os.replace(temporary, self.history_path)
            self.history_entries = entries
            self.history_latest = latest
            self.populate_history()
            self.history_note.setText('Results saved on this computer • Most recent 100 actions retained')
        except OSError as error:
            self.history_note.setText(f'This result could not be saved: {error}')
        finally:
            if temporary and Path(temporary).exists():
                try:
                    Path(temporary).unlink()
                except OSError:
                    pass

    def restore_history_footer(self):
        check = self.history_latest.get('check') or next((entry for entry in reversed(self.history_entries) if entry['kind'] == 'check'), None)
        cleanup = self.history_latest.get('cleanup') or next((entry for entry in reversed(self.history_entries)
                        if entry['kind'] == 'cleanup' and entry['summary'] == 'Cache cleanup completed'), None)
        if cleanup:
            self.last_cleanup = datetime.fromisoformat(cleanup['time']).strftime('%Y-%m-%d %H:%M') + ' — APT downloads'
        for label in self.findChildren(QLabel):
            if label.text().startswith('Last check:'):
                checked = datetime.fromisoformat(check['time']).strftime('%Y-%m-%d %H:%M') if check else 'Not run'
                state = check['summary'] if check else 'No saved check'
                label.setText(f'Last check: {checked}\n{state}\nLast cleanup: {self.last_cleanup}')

    def view_history(self):
        if self.scan_worker is not None:
            self.history_note.setText('Wait for the current maintenance action to finish before viewing history.')
            return
        index = self.history_choices.currentIndex()
        if index < 0:
            return
        entry = self.history_entries[-1-index]
        when = datetime.fromisoformat(entry['time']).strftime('%Y-%m-%d %H:%M:%S %Z')
        self.results.setPlainText(f"SAVED RESULT — {when}\nThis is history, not a fresh scan.\n\n{entry['report']}")
        self.status.setText('Viewing saved result — ' + entry['summary'])
        # A saved preview must never authorize a new deletion action.
        self.clear_cache_button.setEnabled(False)

    def show_update_preview(self, summary, report, attention):
        self.record_history('update_preview', summary, report)
        super().show_update_preview(summary, report, attention)

    def show_scan_results(self, summary, report, attention):
        self.record_history('check', summary, report)
        super().show_scan_results(summary, report, attention)

    def show_cleanup_preview(self, summary, report, attention):
        self.record_history('preview', summary, report)
        super().show_cleanup_preview(summary, report, attention)

    def show_cache_cleanup(self, summary, report, attention):
        self.record_history('cleanup', summary, report)
        super().show_cache_cleanup(summary, report, attention)

    def confirm_cache_cleanup(self):
        super().confirm_cache_cleanup()
        if self.status.text().startswith('Cache cleanup canceled'):
            self.record_history('cleanup', 'Cache cleanup canceled',
                                'Canceled before administrator authorization. No cleanup was requested.')



import re


def upgrade_plan(output):
    if any(line.startswith('Remv ') for line in output.splitlines()):
        raise ValueError('APT proposed package removals. Installation is blocked.')
    result = []
    for line in output.splitlines():
        if line.startswith('Inst '):
            match = re.match(r'^Inst (\S+) (?:\[[^]]+\] )?\((\S+)', line)
            if not match:
                raise ValueError('A package change could not be identified. Installation is blocked.')
            result.append((match.group(1), match.group(2)))
    return sorted(result)


class UpdateInstall(QThread):
    completed = Signal(str, str, bool)
    progress = Signal(str)

    def __init__(self, parent, approved):
        super().__init__(parent)
        self.approved = list(approved)

    def run(self):
        started = False
        log = ''
        try:
            apt = find_tool('apt-get')
            pkexec = find_tool('pkexec')
            env_tool = find_tool('env')
            if not apt or not pkexec or not env_tool:
                raise RuntimeError('apt-get, pkexec and env are required for this installation method.')
            environment = dict(os.environ)
            environment['LC_ALL'] = 'C'
            preview = subprocess.run([apt, '--simulate', '--no-remove', 'upgrade'],
                capture_output=True, text=True, timeout=90, env=environment)
            if preview.returncode or upgrade_plan(preview.stdout) != self.approved:
                self.completed.emit('Update plan changed — review again',
                    'Installation was not started. The package proposal changed or '
                    'could not be verified. Run Check my computer and review updates again.\n\n'
                    + preview.stdout + '\n' + preview.stderr, False)
                return
            self.progress.emit('Requesting administrator permission. Keep the computer powered on.\n')
            args = [pkexec, env_tool, 'LC_ALL=C', 'DEBIAN_FRONTEND=noninteractive', apt,
                '--assume-yes', '--no-remove',
                '-o', 'Dpkg::Options::=--force-confdef',
                '-o', 'Dpkg::Options::=--force-confold', 'upgrade']
            process = subprocess.Popen(args, stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT, text=True, bufsize=1, env=environment)
            started = True
            # Never impose a timeout or terminate a running package installation.
            for line in process.stdout:
                log = (log + line)[-250000:]
                self.progress.emit(line)
            code = process.wait()
            if code in (126, 127):
                self.completed.emit('Update installation not authorized',
                    'Administrator permission was not granted. No installation '
                    'was authorized. Run a fresh review to try again.\n\n' + log, False)
                return
            if code != 0:
                raise RuntimeError(
                    'APT did not report a successful installation. Some packages '
                    'may already have changed. Keep the details below. Let any '
                    'other updater finish, then run Check my computer to inspect '
                    'package status. Do not delete package-manager lock files.\n\n' + log)
            reboot = Path('/var/run/reboot-required').exists()
            report = ('APT reported successful completion.\n'
                + ('A restart is requested by the system. Save your work and restart when ready.\n'
                   if reboot else 'The system is not currently flagging a required restart.\n')
                + '\nNo package-removal command was run. This used a conservative '
                  'APT upgrade; kept-back packages may remain.\n\nINSTALLATION OUTPUT\n' + log)
            self.completed.emit('Update installation completed', report, False)
        except Exception as error:
            prefix = ('Installation was requested; some changes may already have occurred.\n\n'
                      if started else 'Installation was not started.\n\n')
            self.completed.emit('Update installation needs attention', prefix + str(error), True)


class InstallCompanion(HistoryCompanion):
    def __init__(self):
        super().__init__()
        self.approved_plan = None
        self.review_time = 0
        layout = self.centralWidget().widget().layout()
        self.apply_updates_button = QPushButton('Install reviewed updates…')
        self.apply_updates_button.setStyleSheet('font-size: 14px; padding: 8px;')
        self.apply_updates_button.setEnabled(False)
        self.apply_updates_button.clicked.connect(self.confirm_update_install)
        index = next(i for i in range(layout.count()) if layout.itemAt(i).widget() is self.clear_cache_button)
        layout.insertWidget(index, self.apply_updates_button)

    def invalidate_review(self):
        self.approved_plan = None
        if hasattr(self, 'apply_updates_button'):
            self.apply_updates_button.setEnabled(False)

    def start_scan(self):
        self.invalidate_review()
        super().start_scan()

    def start_cleanup_preview(self):
        self.invalidate_review()
        super().start_cleanup_preview()

    def confirm_cache_cleanup(self):
        self.invalidate_review()
        super().confirm_cache_cleanup()

    def start_update_preview(self):
        self.invalidate_review()
        super().start_update_preview()

    def view_history(self):
        if self.scan_worker is None:
            self.invalidate_review()
        super().view_history()

    def show_update_preview(self, summary, report, attention):
        super().show_update_preview(summary, report, attention)
        if attention:
            return
        try:
            raw = report.split('APT DETAILS\n', 1)[1]
            self.approved_plan = upgrade_plan(raw)
            self.review_time = time.monotonic()
            self.apply_updates_button.setEnabled(bool(self.approved_plan))
        except (ValueError, IndexError):
            self.invalidate_review()

    def confirm_update_install(self):
        if self.scan_worker is not None or not self.approved_plan:
            return
        if time.monotonic() - self.review_time > 300:
            self.invalidate_review()
            QMessageBox.information(self, 'Review updates again',
                'The review is more than five minutes old. Click Install updates to prepare a fresh review.')
            return
        packages = '\n'.join(f'{name} → {version}' for name, version in self.approved_plan)
        message = QMessageBox(self)
        message.setWindowTitle('Install reviewed updates?')
        message.setText(f'Install {len(self.approved_plan)} reviewed package update(s)?')
        message.setInformativeText(
            'Save your work and keep this computer powered on. Administrator '
            'permission is required. Applications or services may restart.\n\n'
            'APT will use configuration-file defaults and keep existing files '
            'when a choice is otherwise required. Package removals are blocked. '
            'Do not run another updater at the same time.')
        message.setDetailedText(packages)
        message.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        message.setDefaultButton(QMessageBox.StandardButton.No)
        if message.exec() != QMessageBox.StandardButton.Yes:
            self.status.setText('Update installation canceled — nothing requested')
            self.record_history('update_install', 'Update installation canceled',
                                'Canceled before authorization. No installation requested.')
            return
        approved = list(self.approved_plan)
        self.invalidate_review()
        for button in (self.check_button, self.cleanup_button, self.install_button, self.clear_cache_button):
            button.setEnabled(False)
        self.results.setPlainText('Rechecking reviewed updates…\n')
        self.status.setText('Preparing installation — keep the computer powered on')
        self.scan_worker = UpdateInstall(self, approved)
        self.scan_worker.progress.connect(self.update_install_progress)
        self.scan_worker.completed.connect(self.show_update_install)
        self.scan_worker.finished.connect(self.scan_finished)
        self.scan_worker.start()

    def update_install_progress(self, text):
        # Bound the visible log; the worker separately retains the final 250 KB.
        if len(self.results.toPlainText()) > 250000:
            self.results.setPlainText(self.results.toPlainText()[-200000:])
        cursor = self.results.textCursor()
        cursor.movePosition(cursor.MoveOperation.End)
        cursor.insertText(text)
        self.results.setTextCursor(cursor)
        self.results.ensureCursorVisible()

    def show_update_install(self, summary, report, attention):
        self.record_history('update_install', summary, report)
        self.status.setText(summary)
        self.results.setPlainText(report)
        if attention:
            message = QMessageBox(self)
            message.setIcon(QMessageBox.Icon.Warning)
            message.setWindowTitle(summary)
            message.setText(summary)
            message.setInformativeText('Review the results for guidance. Some packages may already have changed.')
            message.setDetailedText(report)
            message.exec()
        elif summary == 'Update installation not authorized':
            QMessageBox.information(self, summary, 'Administrator permission was not granted. No installation was authorized.')



PACKAGE_NAME = re.compile(r'^[a-z0-9][a-z0-9+.-]*(?::[a-z0-9][a-z0-9-]*)?$')


def removal_names(output):
    names = []
    for line in output.splitlines():
        if line.startswith('Remv '):
            fields = line.split()
            if len(fields) < 2 or not PACKAGE_NAME.fullmatch(fields[1]):
                raise ValueError('An APT removal entry could not be identified.')
            names.append(fields[1])
    return sorted(set(names))


def review_candidate_names(report):
    match = re.search(r'REQUIRES USER REVIEW: ([0-9]+)\n(.*?)\n\nReview candidates', report, re.S)
    if not match:
        return []
    names = [line.strip() for line in match.group(2).splitlines() if line.strip()]
    if int(match.group(1)) == 0:
        return []
    if len(names) != int(match.group(1)) or not all(PACKAGE_NAME.fullmatch(n) for n in names):
        return []
    return names


def validated_removal_names(output):
    """Fail closed unless APT's summary and detailed transaction agree."""
    summaries = re.findall(r'^(\d+) upgraded, (\d+) newly installed, (\d+) to remove and (\d+) not upgraded\.\s*$',
                           output, re.M)
    if len(summaries) != 1:
        raise ValueError('APT did not provide one complete transaction summary. Removal review is blocked.')
    upgraded, installed, removed, _held = map(int, summaries[0])
    if upgraded or installed or any(line.startswith(('Inst ', 'Conf ', 'Purg '))
                                   for line in output.splitlines()):
        raise ValueError('APT proposed changes beyond a removal-only simulation. Review is blocked.')
    lines = [line for line in output.splitlines() if line.startswith('Remv ')]
    names = removal_names(output)
    if len(lines) != len(names) or len(names) != removed:
        raise ValueError('APT removal details do not match its summary. Review is blocked.')
    for line in lines:
        if not re.fullmatch(r'Remv [a-z0-9][a-z0-9+.-]*(?::[a-z0-9][a-z0-9-]*)? \[[^\]\s]+\](?: \[.*\])?\s*', line):
            raise ValueError('An APT removal record is incomplete. Review is blocked.')
    return names


def removal_dependency_report(selected):
    if not selected or len(selected) > 500 or not all(PACKAGE_NAME.fullmatch(name) for name in selected):
        raise ValueError('Select valid package names from a fresh cleanup preview.')
    apt = find_tool('apt-get')
    if not apt:
        raise RuntimeError('This dependency preview requires apt-get.')
    environment = {**os.environ, 'LC_ALL':'C'}
    def simulate(args):
        result = subprocess.run([apt, '--simulate', *args], capture_output=True,
                                text=True, timeout=90, env=environment)
        output = result.stdout + '\n' + result.stderr
        if result.returncode:
            raise RuntimeError('APT could not complete the simulation. Nothing was removed. '
                'Let other package managers finish and inspect the details below.\n\n' + output)
        return output
    # Recheck current eligibility; never trust a saved list or the old display alone.
    dpkg = find_tool('dpkg')
    if not dpkg:
        raise RuntimeError('dpkg is required to check package status before this review.')
    audit = subprocess.run([dpkg, '--audit'], capture_output=True, text=True,
                           timeout=30, env=environment)
    if audit.returncode or audit.stdout.strip() or audit.stderr.strip():
        return ('Dependency review blocked — package status needs attention',
                'The package-status check did not report a clean state. Nothing was removed. '
                'Let other updaters finish, then run Check my computer.\n\nPACKAGE STATUS\n'
                + audit.stdout + '\n' + audit.stderr, False)
    metadata = installed_package_metadata()
    fresh = validated_removal_names(simulate(['autoremove']))
    no_longer_candidates = sorted(set(selected) - set(fresh))
    if no_longer_candidates:
        return ('Dependency review blocked — refresh cleanup preview',
                'These selected packages are no longer in the current unused-package '
                'proposal. Run Free up space again.\n\n' + '\n'.join(no_longer_candidates)
                + '\n\nNothing was removed.', False)
    running = os.uname().release
    fallback = fallback_kernel(metadata, running)
    selected_protected = [(name, protection_reason(name, metadata.get(name), running, fallback)) for name in selected]
    selected_protected = [(name, reason) for name, reason in selected_protected if reason]
    if selected_protected:
        return ('Dependency review blocked — protected selection',
                'The selection includes protected packages. Nothing was removed.\n\n'
                + '\n'.join(f'{name} — {reason}' for name, reason in selected_protected), False)
    output = simulate(['--no-auto-remove', 'remove', '--', *sorted(set(selected))])
    actual = validated_removal_names(output)
    if installed_package_metadata() != metadata:
        return ('Dependency review blocked — installed packages changed',
                'Installed package information changed during this review. Nothing was removed. '
                'Wait for other package managers to finish, then run Free up space again.', False)
    if any(line.startswith('Inst ') for line in output.splitlines()):
        return ('Dependency review blocked — unexpected package changes',
                'APT also proposed installing/upgrading packages. Nothing was changed.\n\nAPT DETAILS\n'+output,False)
    additional = sorted(set(actual) - set(selected))
    protected = [(name, protection_reason(name, metadata.get(name), running, fallback)) for name in actual]
    protected = [(name, reason) for name, reason in protected if reason]
    missing = sorted(set(selected) - set(actual))
    blocked = bool(protected or additional or missing)
    summary = ('Dependency review blocked — review impact' if blocked else
               'Dependency review finished — no additional removals proposed')
    report = [
        'DEPENDENCY REVIEW — NOTHING REMOVED',
        'SELECTED PACKAGES\n' + '\n'.join(f'{name} [{metadata[name]["version"]}]' for name in sorted(set(selected))),
        'PACKAGE STATUS\nNo incomplete packages were reported. Installed-package information stayed unchanged during this simulation.',
        f'APT PROPOSED REMOVALS: {len(actual)}\n' + ('\n'.join(actual) or 'None.'),
        f'ADDITIONAL REMOVALS: {len(additional)}\n' + ('\n'.join(additional) or 'None.'),
        f'PROTECTED COMPONENTS IN PROPOSAL: {len(protected)}\n'
            + ('\n'.join(f'{name} — {reason}' for name, reason in protected) or 'None identified.'),
        'Running kernel: ' + running + ' — protected.\nFallback candidate: '
            + (fallback or 'Not verified') + '. All kernel-related packages remain excluded.',
        ('This proposal is blocked because it differs from the selection or affects '
         'protected components.' if blocked else
         'No additional removals or protected packages were identified in this simulation. '
         'This does not prove the selected packages are unwanted or that every '
         'application will continue working without them.'),
        'This dependency preview makes no changes '
        'and requests no administrator permission.',
        'APT DETAILS\n' + output
    ]
    if missing:
        report.insert(4, 'SELECTED PACKAGES NOT PROPOSED FOR REMOVAL\n' + '\n'.join(missing))
    return summary, '\n\n'.join(report), False


class DependencyReview(QThread):
    completed = Signal(str, str, bool)

    def __init__(self, parent, selected):
        super().__init__(parent)
        self.selected = list(selected)

    def run(self):
        try:
            self.completed.emit(*removal_dependency_report(self.selected))
        except Exception as error:
            self.completed.emit('Dependency review could not finish', str(error), True)


class DependencyCompanion(InstallCompanion):
    def __init__(self):
        super().__init__()
        self.package_checks = {}
        self.selection_current = False
        self.selection_frame = QGroupBox('Review unused packages — no deletion')
        selection_layout = QVBoxLayout(self.selection_frame)
        hint = QLabel('Select packages to check what their removal would affect. '
                      'Nothing is selected automatically. This check does not remove software.')
        hint.setWordWrap(True)
        selection_layout.addWidget(hint)
        area = QScrollArea()
        area.setWidgetResizable(True)
        area.setMaximumHeight(180)
        area.setMinimumHeight(90)
        content = QWidget()
        self.selection_layout = QGridLayout(content)
        area.setWidget(content)
        selection_layout.addWidget(area)
        self.dependency_button = QPushButton('Check selected packages')
        self.dependency_button.setStyleSheet('font-size: 14px; padding: 8px;')
        self.dependency_button.setEnabled(False)
        self.dependency_button.clicked.connect(self.start_dependency_review)
        selection_layout.addWidget(self.dependency_button)
        self.selection_frame.hide()
        layout = self.centralWidget().widget().layout()
        index = next(i for i in range(layout.count()) if layout.itemAt(i).widget() is self.clear_cache_button)
        layout.insertWidget(index, self.selection_frame)

    def invalidate_review(self):
        super().invalidate_review()
        if hasattr(self, 'selection_frame'):
            self.selection_current = False
            self.dependency_button.setEnabled(False)
            self.selection_frame.hide()

    def show_cleanup_preview(self, summary, report, attention):
        super().show_cleanup_preview(summary, report, attention)
        if not hasattr(self, 'selection_frame'):
            return
        while self.selection_layout.count():
            item = self.selection_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        self.package_checks = {}
        names = review_candidate_names(report) if not attention else []
        for index, name in enumerate(names):
            check = QCheckBox(name)
            check.setChecked(False)
            check.toggled.connect(self.selection_changed)
            self.package_checks[name] = check
            self.selection_layout.addWidget(check, index // 2, index % 2)
        self.selection_current = bool(names)
        self.selection_frame.setVisible(bool(names))
        self.selection_frame.setEnabled(True)
        self.selection_changed()

    def selection_changed(self, _checked=False):
        self.dependency_button.setEnabled(self.selection_current and
            self.scan_worker is None and any(c.isChecked() for c in self.package_checks.values()))

    def scan_finished(self):
        super().scan_finished()
        if hasattr(self, 'selection_frame'):
            self.selection_frame.setEnabled(True)
            self.selection_changed()

    def start_dependency_review(self):
        if self.scan_worker is not None or not self.selection_current:
            return
        selected = [name for name, check in self.package_checks.items() if check.isChecked()]
        if not selected:
            return
        for button in (self.check_button, self.cleanup_button, self.install_button,
                       self.clear_cache_button, self.apply_updates_button):
            button.setEnabled(False)
        self.history_choices.setEnabled(False)
        self.selection_frame.setEnabled(False)
        self.status.setText('Checking selected packages — no removal will be performed')
        self.results.setPlainText('Rechecking eligibility and simulating the selected removal…')
        self.scan_worker = DependencyReview(self, selected)
        self.scan_worker.completed.connect(self.show_dependency_review)
        self.scan_worker.finished.connect(self.scan_finished)
        self.scan_worker.start()

    def show_dependency_review(self, summary, report, attention):
        self.selection_current = False
        self.dependency_button.setEnabled(False)
        self.record_history('dependency_review', summary, report)
        self.status.setText(summary)
        self.results.setPlainText(report)
        if attention:
            QMessageBox.warning(self, 'Dependency review',
                'The preview could not finish. Nothing was removed. See the results for details.')



def simple_cleanup_summary(report):
    cache = re.search(r'([0-9]+) cached \.deb files: ([0-9.]+) MiB', report)
    candidates = re.search(r'APT proposes removing ([0-9]+) packages', report)
    protected = re.search(r'PROTECTED / EXCLUDED: ([0-9]+)', report)
    review = re.search(r'REQUIRES USER REVIEW: ([0-9]+)', report)
    if not cache or not candidates or not protected or not review:
        return None
    labels = read_component_labels(report)
    label_text = ''
    if labels:
        counts = [f'{sum(row["status"] == state for row in labels)} {state}' for state in COMPONENT_STATES]
        label_text = ('Component labels\n' + '\n'.join(counts) +
                      '\nUse Review software components for descriptions and reasons. '
                      'Optional does not mean safe to delete. Nothing is selected for removal.\n\n')
    count, size = cache.groups()
    if float(size) == 0 and int(count) == 0:
        cache_text = 'No cached update downloads were found. There is nothing measured to clear.'
    else:
        cache_text = f'{size} MiB in {count} downloaded package file(s).'
    return (
        'CLEANUP SUMMARY — NOTHING DELETED\n\n'
        'Downloaded update files\n' + cache_text + '\n'
        'These are copies of installers already downloaded by the package manager. '
        'Clearing them does not uninstall your applications. They can be downloaded '
        'again if needed. Partial downloads may also be cleared.\n\n'
        'Unused software components\n'
        + candidates.group(1) + ' components were suggested by the package manager. '
        + protected.group(1) + ' are excluded by the current protections; '
        + review.group(1) + ' need further review.\n'
        'There is no need to choose unfamiliar package names for routine cleanup. '
        'Optional components can be selected through Review software components for a separate removal review.\n\n'
        + label_text + 'System protection\n'
        'All kernel-related packages are excluded. Other checks protect packages '
        'marked essential and selected core system components.\n\n'
        'To clear downloaded update files, use Clear cached downloads below. '
        'You will review a confirmation before anything is deleted.\n\n'
        'Package lists and dependency checks are available under Advanced details.'
    )



def simple_update_summary(report, historical=False):
    counts = re.search(r'([0-9]+) upgraded, ([0-9]+) newly installed, ([0-9]+) to remove and ([0-9]+) not upgraded', report)
    if not counts:
        return None
    upgraded, installed, removed, held = map(int, counts.groups())
    if installed or removed:
        # Unexpected transaction shapes must keep their full details visible.
        return None
    if upgraded == 0:
        available = 'No updates are proposed by this review.'
        next_step = 'There is nothing to install from this review.'
    else:
        available = (f'{upgraded} software component can be updated.' if upgraded == 1
                     else f'{upgraded} software components can be updated.')
        next_step = ('Run Install updates again for a fresh review before installing.'
                     if historical else
                     'Select Install reviewed updates below to review the confirmation. '
                     'Administrator permission will be requested before installation.')
    kept = (f'\n\n{held} additional component(s) were kept back by the package manager. '
            'They are not included in this proposal.' if held else '')
    return (
        ('SAVED UPDATE SUMMARY — NOT A FRESH SCAN' if historical else
         'UPDATE SUMMARY — NOTHING INSTALLED')
        + '\n\n' + available + kept + '\n\n'
        'This review uses the update information already saved on this computer. '
        'Check my computer refreshes that information. It covers APT packages; '
        'other software sources are not included.\n\n'
        + next_step + '\n\n'
        'No software was installed or removed by this review. '
        'Package versions and technical output are under Advanced details.'
    )


def simple_check_summary(report, historical=False):
    disk = re.search(r'SYSTEM DRIVE\n([0-9.]+) GiB free on /\.', report)
    if not disk or 'PACKAGE STATUS\n' not in report:
        return None
    heading = 'SAVED CHECK SUMMARY — NOT A FRESH SCAN' if historical else 'CHECK SUMMARY — NOTHING INSTALLED'
    updates = re.search(r'UPDATES — REFRESHED PACKAGE INFORMATION\n([0-9]+) package upgrades', report)
    if 'UPDATE CHECK NOT AUTHORIZED' in report:
        update_status = 'Updates: administrator permission was not granted. No fresh update count is available.'
    elif 'ONLINE REFRESH DID NOT COMPLETE' in report:
        update_status = 'Updates: the online refresh did not complete. No fresh update count is available.'
    elif 'UPDATE CHECK COULD NOT FINISH' in report:
        update_status = 'Updates: information was refreshed, but the update review could not finish.'
    elif updates:
        count = int(updates.group(1))
        update_status = ('Updates: no APT upgrades were proposed after refreshing update information.' if not count else
                         f'Updates: {count} software component(s) can be updated. Use Install updates for a review.')
    else:
        return None
    package_status = ('Package status: no incomplete packages were reported.' if
                      'PACKAGE STATUS\nNo incomplete packages reported by dpkg.' in report else
                      'Package status: needs attention. See the guidance below and Advanced details. No repair was attempted.')
    cache = re.search(r'UPDATE DOWNLOAD CACHE\n([0-9.]+) MiB in cached', report)
    cache_status = (f'Downloaded update files: {cache.group(1)} MiB.' if cache else
                    'Downloaded update files: size could not be determined. See Advanced details.')
    if 'Some files could not be measured.' in report:
        cache_status += ' Some files could not be measured.'
    guidance = ''
    if 'GUIDANCE\n' in report:
        guidance = report.split('GUIDANCE\n', 1)[1].split('\n\nSYSTEM DRIVE', 1)[0]
        guidance = guidance.split('\n\nUPDATE CHECK NOT AUTHORIZED', 1)[0]
        guidance = '\n\nATTENTION\n' + guidance
    return (heading + '\n\n' + update_status + '\n\n' + package_status +
            f'\n\nSystem drive: {disk.group(1)} GiB free.' + '\n\n' + cache_status + guidance +
            '\n\nNo software was installed, removed, or repaired. This check covers APT packages; '
            'Snap and Flatpak are not checked. Technical output is under Advanced details.')


class BeginnerCompanion(DependencyCompanion):
    def __init__(self):
        super().__init__()
        self.cleanup_full_report = None
        self.cleanup_simple_report = None
        self.advanced_button = QPushButton('Advanced details')
        self.advanced_button.setCheckable(True)
        self.advanced_button.setStyleSheet('font-size: 13px; padding: 6px;')
        self.advanced_button.toggled.connect(self.toggle_cleanup_details)
        self.advanced_button.hide()
        layout = self.centralWidget().widget().layout()
        index = next(i for i in range(layout.count()) if layout.itemAt(i).widget() is self.results)
        layout.insertWidget(index, self.advanced_button)
        if self.history_entries:
            self.view_history()

    def invalidate_review(self):
        super().invalidate_review()
        if hasattr(self, 'advanced_button'):
            self.results.set_summary_mode(False)
            self.advanced_button.blockSignals(True)
            self.advanced_button.setChecked(False)
            self.advanced_button.blockSignals(False)
            self.advanced_button.hide()
            self.cleanup_full_report = None
            self.cleanup_simple_report = None

    def mark_top_action_busy(self, active=None):
        for button in (self.check_button, self.install_button, self.cleanup_button):
            button.setProperty('busy', button is active)
            button.setIcon(QIcon(ActionIconEngine(button.property('iconKind'), button is active)))
            button.style().unpolish(button)
            button.style().polish(button)
            button.update()

    def start_scan(self):
        super().start_scan()
        if self.scan_worker is not None:
            self.mark_top_action_busy(self.check_button)

    def start_update_preview(self):
        super().start_update_preview()
        if self.scan_worker is not None:
            self.mark_top_action_busy(self.install_button)

    def start_cleanup_preview(self):
        super().start_cleanup_preview()
        if self.scan_worker is not None:
            self.mark_top_action_busy(self.cleanup_button)

    def scan_finished(self):
        super().scan_finished()
        self.mark_top_action_busy()

    def display_simple_cleanup(self, report, historical=False):
        if not hasattr(self, 'advanced_button'):
            return
        summary = simple_cleanup_summary(report)
        if summary is None:
            return
        prefix = report.split('CLEANUP PREVIEW', 1)[0] if historical else ''
        if historical:
            summary = summary.replace('CLEANUP SUMMARY — NOTHING DELETED',
                                      'SAVED CLEANUP SUMMARY — NOT A FRESH SCAN', 1)
        self.cleanup_full_report = report
        self.cleanup_simple_report = prefix + summary
        self.advanced_button.blockSignals(True)
        self.advanced_button.setChecked(False)
        self.advanced_button.blockSignals(False)
        self.advanced_button.setText('Advanced details')
        self.advanced_button.show()
        self.selection_frame.hide()
        self.results.set_summary_mode(True)
        self.results.setPlainText(self.cleanup_simple_report)

    def display_simple_update(self, report, historical=False):
        if not hasattr(self, 'advanced_button'):
            return
        summary = simple_update_summary(report, historical)
        if summary is None:
            return
        prefix = report.split('UPDATE REVIEW', 1)[0] if historical else ''
        self.cleanup_full_report = report
        self.cleanup_simple_report = prefix + summary
        self.advanced_button.blockSignals(True)
        self.advanced_button.setChecked(False)
        self.advanced_button.blockSignals(False)
        self.advanced_button.setText('Advanced details')
        self.advanced_button.show()
        self.selection_frame.hide()
        self.results.set_summary_mode(True)
        self.results.setPlainText(self.cleanup_simple_report)

    def display_simple_check(self, report, historical=False):
        if not hasattr(self, 'advanced_button'):
            return
        summary = simple_check_summary(report, historical)
        if summary is None:
            return
        prefix = report.split('\n\n', 1)[0] + '\n\n' if historical else ''
        self.cleanup_full_report = report
        self.cleanup_simple_report = prefix + summary
        self.advanced_button.blockSignals(True)
        self.advanced_button.setChecked(False)
        self.advanced_button.blockSignals(False)
        self.advanced_button.setText('Advanced details')
        self.advanced_button.show()
        self.selection_frame.hide()
        self.results.set_summary_mode(True)
        self.results.setPlainText(self.cleanup_simple_report)

    def show_scan_results(self, summary, report, attention):
        super().show_scan_results(summary, report, attention)
        self.display_simple_check(report)

    def show_update_preview(self, summary, report, attention):
        super().show_update_preview(summary, report, attention)
        if not attention:
            self.display_simple_update(report)

    def toggle_cleanup_details(self, visible):
        if self.cleanup_full_report is None:
            return
        self.results.set_summary_mode(not visible)
        self.results.setPlainText(self.cleanup_full_report if visible else self.cleanup_simple_report)
        self.selection_frame.setVisible(visible and self.selection_current)
        self.advanced_button.setText('Hide advanced details' if visible else 'Advanced details')

    def show_cleanup_preview(self, summary, report, attention):
        super().show_cleanup_preview(summary, report, attention)
        if not attention:
            self.display_simple_cleanup(report)

    def view_history(self):
        super().view_history()
        if hasattr(self, 'advanced_button') and self.scan_worker is None:
            report = self.results.toPlainText()
            if 'CLEANUP PREVIEW — NOTHING WILL BE DELETED' in report:
                self.display_simple_cleanup(report, historical=True)
            elif 'UPDATE REVIEW — NOTHING INSTALLED' in report:
                self.display_simple_update(report, historical=True)
            elif 'SYSTEM DRIVE\n' in report and 'PACKAGE STATUS\n' in report:
                self.display_simple_check(report, historical=True)

    def show_dependency_review(self, summary, report, attention):
        super().show_dependency_review(summary, report, attention)
        # This result belongs to the explicitly opened advanced workflow.
        self.cleanup_full_report = None
        self.cleanup_simple_report = None
        self.advanced_button.hide()
        self.selection_frame.hide()


class CompactCompanion(BeginnerCompanion):
    """Keep the dashboard fixed; only long reports and excess drives scroll."""
    def __init__(self):
        self.compact_ready = False
        super().__init__()
        old_scroll = self.centralWidget()
        content = old_scroll.takeWidget()
        layout = content.layout()
        items = [layout.takeAt(0) for _ in range(layout.count())]
        heading = items[0].layout()
        toolbar = next(item.layout() for item in items if item.layout() is not None
                       and any(item.layout().itemAt(i).widget() is self.check_button
                               for i in range(item.layout().count())))
        history = next(item.layout() for item in items if item.layout() is not None
                       and any(item.layout().itemAt(i).widget() is self.history_choices
                               for i in range(item.layout().count())))
        footer = next(item.widget() for item in items if isinstance(item.widget(), QFrame)
                      and item.widget().objectName() == 'footer' and item.widget() is not self.drive_panel)
        self.setCentralWidget(content)
        old_scroll.deleteLater()
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(8)
        layout.addLayout(heading)
        layout.addLayout(toolbar)
        layout.addLayout(self.hardware_grid)
        for button in (self.check_button, self.install_button, self.cleanup_button):
            button.setMinimumHeight(50)
            button.setMaximumHeight(54)
            button.setIconSize(QSize(28, 28))
            button.setStyleSheet(button.styleSheet() +
                '\nQPushButton#maintenanceAction {font-size: 17px; padding: 8px;}')
        for card in self.cards.values():
            card.setStyleSheet('QLabel#value {font-size: 21px; font-weight: bold;} '
                              'QLabel#cardTitle {font-size: 16px; font-weight: bold;} '
                              'QLabel#muted {font-size: 11px;}')
            card.setMinimumHeight(110)
            card.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)
            card.layout().setContentsMargins(10, 8, 10, 8)
            card.layout().setSpacing(4)
            card.model.hide()
            card.setToolTip(card.model.text())
            card.value.setStyleSheet('font-size: 21px; font-weight: bold; color: #f1f2f1;')
            card.detail.setStyleSheet('font-size: 11px; color: #b8bdb9;')
            card.trend.setMinimumWidth(48)
            card.trend.setMaximumWidth(70)
            card.trend.setFixedHeight(36)
            card.bar.setFixedHeight(8)
            card.info.setFixedSize(22, 22)
            card.info.setStyleSheet('font-size: 13px; padding: 1px;')
            for label in card.findChildren(QLabel):
                if label.objectName() == 'cardTitle':
                    label.setStyleSheet('font-size: 16px; font-weight: bold;')
        body = QHBoxLayout()
        body.setSpacing(12)
        layout.addLayout(body, 1)
        body.addWidget(self.drive_panel, 1)
        self.drive_panel.setMinimumWidth(410)
        self.drive_panel.layout().setContentsMargins(8, 8, 8, 8)
        self.drive_panel.layout().setSpacing(4)
        drive_layout = self.drive_panel.layout()
        drive_layout.removeWidget(self.drive_cards_area)
        self.drives_scroll = QScrollArea()
        self.drives_scroll.setWidgetResizable(True)
        self.drives_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.drives_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.drives_scroll.setWidget(self.drive_cards_area)
        drive_layout.addWidget(self.drives_scroll, 1)
        self.drive_cards_grid.setSpacing(6)
        self.drive_cards_grid.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.drive_note.setStyleSheet('font-size: 10px; color: #b8bdb9;')
        self.refresh_drives_button.setStyleSheet('font-size: 12px; padding: 5px;')
        report_panel = QFrame()
        report_panel.setObjectName('reportPanel')
        report_panel.setMinimumWidth(500)
        reports = QVBoxLayout(report_panel)
        reports.setContentsMargins(10, 8, 10, 8)
        reports.setSpacing(6)
        body.addWidget(report_panel, 1)
        self.status.setWordWrap(True)
        self.status.setStyleSheet('font-size: 12px; font-weight: bold; color: #c7dfb8;')
        reports.addWidget(self.status)
        reports.addLayout(history)
        self.history_choices.setMinimumContentsLength(15)
        self.history_choices.setMinimumWidth(0)
        self.history_note.setStyleSheet('font-size: 10px; color: #a6ada7;')
        reports.addWidget(self.history_note)
        reports.addWidget(self.advanced_button)
        self.advanced_button.setStyleSheet('font-size: 12px; padding: 5px;')
        self.results.compact_mode = True
        self.results.setMinimumHeight(80)
        self.results.setMaximumHeight(16777215)
        self.results.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.results.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        reports.addWidget(self.results, 1)
        reports.addWidget(self.selection_frame)
        self.selection_frame.setMaximumHeight(210)
        actions = QHBoxLayout()
        actions.setSpacing(6)
        for button in (self.apply_updates_button, self.clear_cache_button):
            button.setStyleSheet('font-size: 12px; padding: 7px; border-radius: 7px;')
            actions.addWidget(button)
        reports.addLayout(actions)
        layout.addWidget(footer)
        footer.layout().setContentsMargins(10, 6, 10, 6)
        footer.layout().setSpacing(16)
        for label in footer.findChildren(QLabel):
            label.setStyleSheet('font-size: 10px; color: #b8bdb9;')
        customize = next(heading.itemAt(i).widget() for i in range(heading.count())
                         if isinstance(heading.itemAt(i).widget(), QPushButton))
        customize.toggled.disconnect()
        self.display_dialog = QDialog(self)
        self.display_dialog.setWindowTitle('Customize display')
        self.display_dialog.resize(780, 480)
        dialog_layout = QVBoxLayout(self.display_dialog)
        settings_scroll = QScrollArea()
        settings_scroll.setWidgetResizable(True)
        settings_scroll.setWidget(self.options)
        dialog_layout.addWidget(settings_scroll)
        self.options.show()
        def toggle_settings(checked):
            if checked:
                self.display_dialog.show()
                self.display_dialog.raise_()
            else:
                self.display_dialog.hide()
        customize.toggled.connect(toggle_settings)
        self.display_dialog.finished.connect(lambda _result: customize.setChecked(False))
        self.compact_ready = True
        self.setMinimumSize(1100, 760)
        available = QApplication.primaryScreen().availableGeometry()
        self.resize(max(1100, min(1440, available.width() - 40)),
                    max(760, min(900, available.height() - 60)))
        self.reflow_hardware()
        self.render_drives()
        if not self.history_entries:
            self.status.setText('Ready — choose a maintenance action above.')

    def reflow_hardware(self):
        if not self.compact_ready:
            return
        visible = [card for key, card in self.cards.items()
                   if key != 'storage' and self.card_checks[key].isChecked()]
        for card in self.cards.values():
            self.hardware_grid.removeWidget(card)
        columns = 5 if self.width() >= 1320 else 4
        for row in range(6):
            self.hardware_grid.setRowStretch(row, 0)
        for col in range(6):
            self.hardware_grid.setColumnStretch(col, 1 if col < min(columns, len(visible)) else 0)
        for index, card in enumerate(visible):
            self.hardware_grid.addWidget(card, index // columns, index % columns)
        self.hardware_grid.setSpacing(8)

    def apply_preferences(self, _checked=None, save=True):
        super().apply_preferences(_checked, save)
        if self.compact_ready:
            self.reflow_hardware()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self.compact_ready:
            self.reflow_hardware()

    def render_drives(self):
        super().render_drives()
        if not self.compact_ready:
            return
        cards = []
        while self.drive_cards_grid.count():
            item = self.drive_cards_grid.takeAt(0)
            if item.widget():
                cards.append(item.widget())
        for col in range(3):
            self.drive_cards_grid.setColumnStretch(col, 1 if col < 2 else 0)
        for index, card in enumerate(cards):
            if isinstance(card, QFrame) and card.layout() is not None:
                card.setMinimumHeight(0)
                card.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)
                card.layout().setContentsMargins(9, 7, 9, 7)
                card.layout().setSpacing(3)
                for label in card.findChildren(QLabel):
                    label.setWordWrap(True)
                    if label.objectName() == 'cardTitle':
                        label.setStyleSheet('font-size: 15px; font-weight: bold;')
                    elif label.styleSheet():
                        label.setStyleSheet('font-size: 13px; color: #ededed; font-weight: bold;')
                    else:
                        label.setStyleSheet('font-size: 11px;')
                for button in card.findChildren(QPushButton):
                    button.setFixedSize(23, 23)
                    button.setStyleSheet('font-size: 13px; padding: 1px;')
            self.drive_cards_grid.addWidget(card, index // 2, index % 2)


class FriendlyCompanion(CompactCompanion):
    def __init__(self):
        self.component_review_report = ''
        super().__init__()
        self.component_review_button = QPushButton('Review software components')
        self.component_review_button.setStyleSheet('font-size: 12px; padding: 6px;')
        self.component_review_button.clicked.connect(self.review_components)
        layout = self.advanced_button.parentWidget().layout()
        index = next(i for i in range(layout.count()) if layout.itemAt(i).widget() is self.advanced_button)
        layout.insertWidget(index, self.component_review_button)
        self.component_review_button.hide()
        heading = self.centralWidget().layout().itemAt(0).layout()
        self.help_button = QPushButton('Help & About')
        self.help_button.setAccessibleName('Open Linux Companion help and version information')
        self.help_button.setStyleSheet('font-size: 13px; padding: 7px;')
        self.help_button.clicked.connect(self.show_help)
        heading.insertWidget(heading.count() - 1, self.help_button)
        if self.history_entries:
            self.view_history()

    def show_help(self):
        from html import escape
        dialog = QDialog(self)
        dialog.setWindowTitle('Help & About — Linux Companion By RMD')
        dialog.resize(800, 650)
        dialog.setMinimumSize(600, 420)
        layout = QVBoxLayout(dialog)
        text = QTextBrowser()
        text.setReadOnly(True)
        text.setOpenLinks(False)
        text.anchorClicked.connect(lambda url: QDesktopServices.openUrl(url)
                                   if url.toString() == 'mailto:LinuxCompanion@proton.me' else None)
        text.setAccessibleName('Linux Companion beginner guide and support email')
        text.setStyleSheet('font-size: 14px; padding: 8px;')
        folder = Path(__file__).resolve().parent
        text.setHtml('''
            <style>b, strong, h2, h3 { color: #89dc59; }</style>
            <h2>Linux Companion By RMD</h2>
            <p><b>Version 0.2.34</b> · Linux maintenance and hardware monitoring</p>
            <p><b>Support:</b> <a href="mailto:LinuxCompanion@proton.me" style="color: #89dc59;">LinuxCompanion@proton.me</a></p>
            <p>Opening Linux Companion again returns to the existing window instead of starting a second copy.</p>
            <h3>Start with the three buttons</h3>
            <p><b>Check my computer</b> checks package status, disk space and downloaded
            update files. It asks for administrator permission to refresh update information.
            It does not install software. If you cancel permission, the fresh update count
            is unavailable; that does not mean there are zero updates.</p>
            <p><b>Install updates</b> first shows a review. Nothing is installed until you
            choose <b>Install reviewed updates</b>, confirm, and grant permission.
            This conservative update does not remove installed packages or add new
            dependency packages. Other updates may remain outside this review.</p>
            <p><b>Free up space</b> first shows a preview; nothing is deleted.
            <b>Clear cached downloads</b> clears copies of downloaded update installers
            after confirmation and permission. It does not uninstall your applications
            or clear personal documents, browser history or settings. Files may need
            to be downloaded again later.</p>
            <h3>Understand software-component labels</h3>
            <p>These labels describe the components in the cleanup proposal,
            not every component installed on your computer.</p>
            <p><b>Critical — protected:</b> startup, security or core-system safeguards
            protect this component.</p>
            <p><b>Required — keep:</b> APT’s simulation would also remove other installed
            components, or the package manager has been told to hold it. Keep it installed.</p>
            <p><b>Optional — review:</b> APT simulated removing the component alone.
            You may still want its features. This label does not mean safe to delete
            or approved for deletion.</p>
            <p><b>Unknown — keep:</b> checks were incomplete, its role was unclear,
            or the app conservatively protects it, such as an older kernel.
            Keep it installed.</p>
            <p><b>Removal requires a separate review and administrator authorization.</b>
            Review software components lets you select only optional features you no longer want.
            Nothing is selected automatically. Critical, required and unknown components are kept.
            Cancel the final confirmation to leave installed software unchanged.</p>
            <h3>Fresh results and saved history</h3>
            <p>Choosing Maintenance history displays a saved result, not a new scan.
            Saved labels describe that earlier check. Installation and cache clearing
            stay disabled for saved results. Use the corresponding top button for a
            fresh review. Advanced details shows the technical output when needed.</p>
            <h3>Hardware readings</h3>
            <p>CPU, GPU, fan and memory cards update automatically. A reading marked
            <b>Not Reporting</b> means the supported interface is not supplying it;
            it does not by itself mean the hardware has failed. Select the nearby
            information icon for an explanation. Customize display controls which
            cards and drives appear. A SMART pass does not guarantee a drive is healthy.</p>
            <h3>Coverage and saved data</h3>
            <p>Update and cleanup reviews cover APT packages. Updates through Snap,
            Flatpak or separate device-firmware tools, and distribution upgrades,
            are not included. The latest 100
            maintenance actions and your display choices are saved on this computer.</p>
            <p><b>For backup:</b> close the app and copy display_preferences.json and
            maintenance_history.json from:<br><code>''' + escape(str(folder)) + '''</code></p>
            <h3>License and donations</h3>
            <p><b>Copyright © 2026 Raymond Middleton.</b> Licensed under GNU GPL
            version 3 or later. You may use, modify and redistribute this program,
            including commercially, under the GPL. Supplied without warranty.</p>
            <p>Donations are optional. Full terms and third-party notices are
            available through License &amp; notices below.</p>
            <p>By RMD · Raymond Middleton Designs</p>
        ''')
        layout.addWidget(text, 1)
        license_button = QPushButton('License & notices')
        license_button.clicked.connect(self.show_license)
        layout.addWidget(license_button)
        done = QPushButton('Done')
        done.setStyleSheet('font-size: 13px; padding: 7px;')
        done.clicked.connect(dialog.accept)
        layout.addWidget(done)
        dialog.exec()

    def show_license(self):
        dialog = QDialog(self)
        dialog.setWindowTitle('License & notices — Linux Companion By RMD')
        dialog.resize(800, 650)
        layout = QVBoxLayout(dialog)
        text = QTextBrowser()
        text.setAccessibleName('GPL license and third-party notices')
        folder = Path(__file__).resolve().parent
        sections = []
        for name in ('LICENSE.md', 'COPYING', 'THIRD_PARTY_NOTICES.md'):
            content = read(folder / name)
            if content:
                sections.append(name + '\n\n' + content)
        text.setPlainText('\n\n'.join(sections) if sections else
            'Copyright © 2026 Raymond Middleton. GNU GPL version 3 or later.\n'
            'This program comes without warranty. See the license and notices in '
            'the matching release archive or https://www.gnu.org/licenses/.')
        layout.addWidget(text, 1)
        done = QPushButton('Done')
        done.clicked.connect(dialog.accept)
        layout.addWidget(done)
        dialog.exec()

    def invalidate_review(self):
        super().invalidate_review()
        if hasattr(self, 'component_review_button'):
            self.component_review_button.hide()
            self.component_review_report = ''

    def display_simple_cleanup(self, report, historical=False):
        super().display_simple_cleanup(report, historical)
        if hasattr(self, 'component_review_button'):
            self.component_review_report = report
            self.component_review_button.setVisible(bool(read_component_labels(report)))
            self.component_review_button.setText('Review saved component labels' if historical else
                                                 'Review software components')

    def show_cleanup_preview(self, summary, report, attention):
        super().show_cleanup_preview(summary, report, attention)
        labels = {row['name']: row for row in read_component_labels(report)}
        for name, check in self.package_checks.items():
            row = labels.get(name)
            check.setEnabled(bool(row and row['status'] == 'Optional — review'))
            if row:
                check.setText(row['title'] + ' — ' + row['status'])
                check.setToolTip(name + '\n' + row['reason'])
            else:
                check.setText('Unknown — keep')
                check.setToolTip(name + '\nClassification is unavailable; keep installed.')

    def show_dependency_review(self, summary, report, attention):
        super().show_dependency_review(summary, report, attention)
        if hasattr(self, 'component_review_button'):
            self.component_review_button.hide()

    def review_components(self):
        rows = read_component_labels(self.component_review_report)
        if not rows:
            return
        dialog = QDialog(self)
        dialog.setWindowTitle('Software components — nothing will be removed')
        dialog.resize(920, 580)
        layout = QVBoxLayout(dialog)
        note = QLabel(('Saved labels — not a fresh check.\n' if
                       self.component_review_report.startswith('SAVED RESULT') else '') +
                      'Critical components are protected. Required and unknown components are kept. '
                      'Optional means review the features you may still want. These labels are not approval to delete.')
        note.setWordWrap(True)
        layout.addWidget(note)
        table = QTableWidget(len(rows), 3)
        table.setHorizontalHeaderLabels(['Status', 'Component', 'What this means'])
        table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        table.setWordWrap(True)
        table.verticalHeader().hide()
        table.setColumnWidth(0, 155)
        table.setColumnWidth(1, 230)
        table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        colors = {'Critical — protected':'#89dc59', 'Required — keep':'#a8c9ef',
                  'Optional — review':'#e7c778', 'Unknown — keep':'#b8bdb9'}
        for index, row in enumerate(rows):
            for col, key in enumerate(('status', 'title', 'reason')):
                item = QTableWidgetItem(row[key])
                item.setToolTip(row['name'])
                if col == 0:
                    item.setForeground(QColor(colors[row['status']]))
                table.setItem(index, col, item)
        table.resizeRowsToContents()
        layout.addWidget(table, 1)
        done = QPushButton('Done')
        done.setStyleSheet('font-size: 13px; padding: 7px;')
        done.clicked.connect(dialog.accept)
        layout.addWidget(done)
        dialog.exec()


def raise_companion_window(app):
    window = getattr(app, '_companion_window', None)
    if window is None:
        app._companion_activation_pending = True
        return
    if window.isMinimized():
        window.showNormal()
    else:
        window.show()
    window.raise_()
    window.activateWindow()
    modal = app.activeModalWidget()
    if modal is not None:
        modal.raise_()
        modal.activateWindow()


def claim_companion_instance(app, runtime_folder=None):
    """Use a per-user OS lock and activation-only marker; no maintenance IPC."""
    import fcntl
    import stat
    if runtime_folder is None:
        runtime = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.RuntimeLocation)
        folder = (Path(runtime) / 'linux-companion-rmd' if runtime else
                  Path(tempfile.gettempdir()) / f'linux-companion-rmd-{os.getuid()}')
    else:
        folder = Path(runtime_folder)
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    if folder.is_symlink() or not folder.is_dir():
        raise RuntimeError('The application session folder is not a normal directory.')
    permissions = folder.stat()
    if permissions.st_uid != os.getuid() or permissions.st_mode & 0o077:
        raise RuntimeError('The application session folder must be private to your account.')
    lock_path = folder / 'instance.lock'
    marker = folder / 'activate'
    descriptor = os.open(lock_path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    information = os.fstat(descriptor)
    if not stat.S_ISREG(information.st_mode) or information.st_uid != os.getuid():
        os.close(descriptor)
        raise RuntimeError('The application session lock is not a normal file for your account.')
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        os.close(descriptor)
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(dir=folder, prefix='.activate-', delete=False) as file:
                temporary = Path(file.name)
                file.write(b'activate\n')
            os.replace(temporary, marker)
        finally:
            if temporary is not None and temporary.exists():
                temporary.unlink()
        return False
    except OSError:
        os.close(descriptor)
        raise
    # OS locks are released automatically after a process stops. Keep the lock file
    # itself in place, so every process locks the same inode.
    if marker.is_symlink():
        os.close(descriptor)
        raise RuntimeError('The application activation marker is not a normal file.')
    marker.unlink(missing_ok=True)
    app._companion_instance_descriptor = descriptor
    timer = QTimer(app)
    timer.setInterval(250)
    def check_activation():
        try:
            if marker.is_symlink():
                return
            if marker.is_file():
                with marker.open('rb') as file:
                    request = file.read(64)
                marker.unlink(missing_ok=True)
                if request == b'activate\n':
                    raise_companion_window(app)
        except OSError:
            pass
    timer.timeout.connect(check_activation)
    timer.start()
    app._companion_activation_timer = timer
    def release():
        timer.stop()
        handle = getattr(app, '_companion_instance_descriptor', None)
        if handle is not None:
            app._companion_instance_descriptor = None
            fcntl.flock(handle, fcntl.LOCK_UN)
            os.close(handle)
    app.aboutToQuit.connect(release)
    return True


def removal_inventory_digest():
    import hashlib
    result = subprocess.run(['/usr/bin/dpkg-query', '-W', '-f',
        '${binary:Package}\t${Version}\t${db:Status-Abbrev}\t${Essential}\t${Protected}\t${Priority}\t${binary:Summary}\n'],
        capture_output=True, text=True, encoding='utf-8', timeout=30,
        env={**os.environ, 'LC_ALL':'C'})
    if result.returncode:
        raise RuntimeError('Installed-package information could not be verified.')
    return hashlib.sha256(result.stdout.encode('utf-8')).hexdigest()


REMOVAL_HELPER = "import os, sys, json, re, time, subprocess\nos.environ['LC_ALL']='C'\nPACKAGE_NAME=re.compile(r'^[a-z0-9][a-z0-9+.-]*(?::[a-z0-9][a-z0-9-]*)?$')\ndef find_tool(name):\n    if name not in ('dpkg','dpkg-query'):\n        return None\n    path='/usr/bin/'+name\n    return path if os.path.isfile(path) else None\n\n\ndef installed_package_metadata():\n    command = find_tool('dpkg-query')\n    if not command:\n        raise RuntimeError('dpkg-query is required to inspect package protections.')\n    result = subprocess.run([command, '-W', '-f',\n        '${binary:Package}\\t${Version}\\t${db:Status-Abbrev}\\t${Essential}\\t${Protected}\\t${Priority}\\t${binary:Summary}\\n'],\n        capture_output=True, text=True, timeout=30,\n        env={**os.environ, 'LC_ALL':'C'})\n    if result.returncode:\n        raise RuntimeError('Installed package metadata could not be read. ' + result.stderr)\n    dpkg = find_tool('dpkg')\n    if not dpkg:\n        raise RuntimeError('dpkg is required to determine the native package architecture.')\n    architecture = subprocess.run([dpkg, '--print-architecture'], capture_output=True,\n                                  text=True, timeout=10)\n    native = architecture.stdout.strip()\n    if architecture.returncode or not re.fullmatch(r'[a-z0-9][a-z0-9-]*', native):\n        raise RuntimeError('The native package architecture could not be determined.')\n    metadata = {}\n    for line in result.stdout.splitlines():\n        fields = line.split('\\t')\n        if len(fields) != 7:\n            continue\n        name, version, status, essential, protected, priority, description = fields\n        if len(status) >= 2 and status[1] == 'i':\n            metadata[name] = dict(version=version, status=status, essential=essential,\n                                  protected=protected, priority=priority, description=description)\n            base, separator, package_arch = name.partition(':')\n            if separator and package_arch in (native, 'all'):\n                metadata[base] = metadata[name]\n    if not metadata:\n        raise RuntimeError('No installed-package metadata was readable. Removal review is blocked.')\n    return metadata\n\ndef protection_reason(name, info, running, fallback):\n    base = name.split(':', 1)[0]\n    if base.startswith('linux-'):\n        if running in base:\n            return 'Running-kernel component'\n        if fallback and fallback in base:\n            return 'Fallback-kernel component'\n        return 'Kernel-related package — all kernel packages are protected in this build'\n    if info is None:\n        return 'Package protection metadata unavailable'\n    status = info.get('status', 'ii ')\n    if status.startswith('h'):\n        return 'Package is held by the package manager'\n    if len(status) != 3 or status[1] != 'i' or status[2] != ' ':\n        return 'Package status requires review before removal'\n    if info.get('essential') == 'yes':\n        return 'Marked Essential by the package manager'\n    if info.get('protected') == 'yes':\n        return 'Marked Protected by the package manager'\n    if info.get('priority') in ('required', 'important'):\n        return 'Core-system package priority'\n    prefixes = ('grub', 'shim', 'systemd', 'udev', 'initramfs', 'dracut',\n                'cryptsetup', 'lvm2', 'mdadm', 'zfs', 'network-manager',\n                'networkmanager', 'netplan', 'openssh', 'sudo', 'polkit',\n                'policykit', 'python3', 'libpython3', 'libpyside6', 'libqt5', 'libqt6', 'libshiboken', 'shiboken',\n                'libxcb', 'libx11', 'libxkbcommon', 'libwayland', 'libgl', 'libegl',\n                'libgbm', 'libdrm', 'libvulkan', 'vulkan', 'mesa', 'xserver',\n                'wayland', 'libnvidia', 'nvidia', 'amdgpu', 'radeon', 'firmware',\n                'ubuntu-desktop', 'ubuntustudio', 'kubuntu-desktop',\n                'lubuntu-desktop', 'xubuntu-desktop', 'plasma-desktop',\n                'plasma-workspace', 'sddm', 'gdm', 'lightdm', 'apt', 'dpkg')\n    if base.startswith(prefixes):\n        return 'Protected boot, login, network, desktop, graphics, or application dependency'\n    return None\n\ndef removal_inventory_digest():\n    import hashlib\n    result = subprocess.run(['/usr/bin/dpkg-query', '-W', '-f',\n        '${binary:Package}\\t${Version}\\t${db:Status-Abbrev}\\t${Essential}\\t${Protected}\\t${Priority}\\t${binary:Summary}\\n'],\n        capture_output=True, text=True, encoding='utf-8', timeout=30,\n        env={**os.environ, 'LC_ALL':'C'})\n    if result.returncode:\n        raise RuntimeError('Installed-package information could not be verified.')\n    return hashlib.sha256(result.stdout.encode('utf-8')).hexdigest()\n\n\ndef locked_removal(request):\n    import apt\n    import apt_pkg\n    import apt.progress.base\n    import math\n    if os.geteuid() != 0:\n        raise RuntimeError('Administrator authorization is required.')\n    if (not isinstance(request, dict) or set(request) != {'packages', 'inventory', 'expires'} or\n            not isinstance(request['packages'], dict) or not 1 <= len(request['packages']) <= 100 or\n            not isinstance(request['inventory'], str) or not re.fullmatch(r'[a-f0-9]{64}', request['inventory']) or\n            not isinstance(request['expires'], (int,float)) or not math.isfinite(request['expires'])):\n        raise RuntimeError('Invalid reviewed-removal request.')\n    for name, version in request['packages'].items():\n        if (not isinstance(name,str) or not PACKAGE_NAME.fullmatch(name) or\n                not isinstance(version,str) or not re.fullmatch(r'[A-Za-z0-9.+:~_-]{1,150}', version)):\n            raise RuntimeError('Invalid package or version in the removal review.')\n    apt_pkg.init()\n    with apt_pkg.SystemLock():\n        if not time.monotonic() < request['expires'] <= time.monotonic() + 301:\n            raise RuntimeError('The review expired. Run Free up space again.')\n        if removal_inventory_digest() != request['inventory']:\n            raise RuntimeError('Installed packages changed after the review. Nothing was requested for removal.')\n        audit = subprocess.run(['/usr/bin/dpkg', '--audit'], capture_output=True, text=True,\n                               timeout=30, env={**os.environ,'LC_ALL':'C'})\n        if audit.returncode or audit.stdout.strip() or audit.stderr.strip():\n            raise RuntimeError('Package status needs attention. No removal was requested.')\n        metadata = installed_package_metadata()\n        cache = apt.Cache(memonly=True)\n        if cache.broken_count or cache.dpkg_journal_dirty:\n            raise RuntimeError('The package database needs attention. No removal was requested.')\n        selected = []\n        for name, version in request['packages'].items():\n            info = metadata.get(name)\n            reason = protection_reason(name, info, os.uname().release, None)\n            if reason:\n                raise RuntimeError(name + ' is protected: ' + reason)\n            package = cache[name]\n            if (not package.is_installed or package.installed.version != version or\n                    not package.is_auto_installed or not package.is_auto_removable):\n                raise RuntimeError(name + ' is no longer eligible for this cleanup.')\n            selected.append(package)\n        expected = {package.fullname for package in selected}\n        if len(expected) != len(selected):\n            raise RuntimeError('Duplicate package identities in the removal request.')\n        with cache.actiongroup():\n            for package in selected:\n                package.mark_delete(auto_fix=False, purge=False)\n        changes = cache.get_changes()\n        if (cache.broken_count or {package.fullname for package in changes} != expected or\n                any(not package.marked_delete or package.marked_install or package.marked_upgrade or\n                    package.marked_downgrade or package.marked_reinstall for package in changes) or\n                cache.required_download != 0):\n            raise RuntimeError('APT cannot apply exactly the reviewed removal without other changes. Nothing was removed.')\n        for package in changes:\n            if protection_reason(package.name, metadata.get(package.name), os.uname().release, None):\n                raise RuntimeError('The final proposal contains a protected component.')\n        if time.monotonic() >= request['expires']:\n            raise RuntimeError('The review expired before removal. Run Free up space again.')\n        class Progress(apt.progress.base.InstallProgress):\n            def status_change(self, package, percent, status):\n                print(f'{percent:.0f}% — {package}: {status}', flush=True)\n            def error(self, package, message):\n                print(f'Package error — {package}: {message}', flush=True)\n        os.environ['DEBIAN_FRONTEND'] = 'noninteractive'\n        apt_pkg.config.set('Dpkg::Options::', '--force-confdef')\n        apt_pkg.config.set('Dpkg::Options::', '--force-confold')\n        print('REMOVAL_STARTED', flush=True)\n        if not cache.commit(fetch_progress=apt.progress.base.AcquireProgress(),\n                            install_progress=Progress(), allow_unauthenticated=False):\n            raise RuntimeError('APT did not report successful completion. Some packages may have changed.')\n        remaining = installed_package_metadata()\n        if any(name in remaining for name in request['packages']):\n            raise RuntimeError('Removal completed but the selected package state could not be confirmed.')\n        print('REMOVAL_DONE', flush=True)\n\nif __name__ == '__main__':\n    try:\n        if len(sys.argv) != 2 or len(sys.argv[1]) > 32768:\n            raise RuntimeError('Invalid removal request size.')\n        locked_removal(json.loads(sys.argv[1]))\n    except Exception as error:\n        print('Removal blocked or failed: '+str(error), flush=True)\n        sys.exit(2)\n"

class RemovalPlanReview(QThread):
    completed = Signal(str, str, object)
    def __init__(self, parent, selected):
        super().__init__(parent)
        self.selected = list(selected)
    def run(self):
        try:
            probe = subprocess.run(['/usr/bin/python3','-I','-c','import apt, apt_pkg; import apt.progress.base'],
                                   capture_output=True, text=True, timeout=15)
            if probe.returncode:
                raise RuntimeError('This computer’s system Python is missing python3-apt. '
                                   'Removal is unavailable; checks and cache cleanup remain available.')
            before = removal_inventory_digest()
            summary, report, attention = removal_dependency_report(self.selected)
            if summary != 'Dependency review finished — no additional removals proposed' or attention:
                self.completed.emit(summary, report, None)
                return
            metadata = installed_package_metadata()
            if removal_inventory_digest() != before:
                raise RuntimeError('Installed packages changed during the review. Run Free up space again.')
            plan = dict(packages={name:metadata[name]['version'] for name in self.selected},
                        inventory=before, expires=time.monotonic()+300)
            self.completed.emit('Removal review ready — nothing removed',report,plan)
        except Exception as error:
            self.completed.emit('Removal review blocked — nothing removed',str(error),None)


class ReviewedRemoval(QThread):
    progress = Signal(str)
    completed = Signal(str, str, bool)
    def __init__(self, parent, plan):
        super().__init__(parent)
        self.plan = plan
    def run(self):
        output = []
        started = False
        done = False
        process = None
        try:
            pkexec = find_tool('pkexec')
            if not pkexec:
                raise RuntimeError('Administrator authorization is unavailable: pkexec was not found.')
            process = subprocess.Popen([pkexec, '/usr/bin/python3', '-I', '-c', REMOVAL_HELPER,
                                        json.dumps(self.plan, separators=(',',':'))],
                                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                       text=True, encoding='utf-8', errors='replace')
            # Once authorized, never kill dpkg because of a GUI timeout.
            for line in process.stdout:
                started = started or line.strip() == 'REMOVAL_STARTED'
                done = done or line.strip() == 'REMOVAL_DONE'
                output.append(line)
                if sum(map(len,output)) > 200000:
                    output = output[-1000:]
                self.progress.emit(line)
            code = process.wait()
            report = ''.join(output)
            if code == 0 and done:
                self.completed.emit('Reviewed component removal completed',
                    'APT completed the reviewed removal. No purge or general autoremove command was run.\n\n'
                    'REMOVAL OUTPUT\n'+report,False)
            elif code in (126,127) and not started:
                self.completed.emit('Component removal not authorized',
                    'Administrator permission was not granted. No removal was authorized.\n\n'+report,False)
            else:
                changed = 'Some packages may have changed. ' if started else 'No removal was started. '
                self.completed.emit('Component removal did not complete',changed+
                                    'Review the details before trying again.\n\n'+report,True)
        except Exception as error:
            if process is not None and process.poll() is None:
                process.communicate()  # Drain and wait; never abandon a live package operation.
            self.completed.emit('Component removal result could not be confirmed',
                'Review package status before another operation. Some packages may have changed.\n\n'+str(error),True)


class RemovalCompanion(FriendlyCompanion):
    def __init__(self):
        self.cleanup_review_time = None
        self.pending_removal_confirmation = None
        super().__init__()

    def invalidate_review(self):
        super().invalidate_review()
        self.cleanup_review_time = None
        self.pending_removal_confirmation = None

    def show_cleanup_preview(self, summary, report, attention):
        super().show_cleanup_preview(summary, report, attention)
        self.cleanup_review_time = time.monotonic() if not attention else None

    def review_components(self):
        rows = read_component_labels(self.component_review_report)
        if not rows:
            return
        fresh = (self.cleanup_review_time is not None and
                 time.monotonic()-self.cleanup_review_time<300 and self.scan_worker is None and
                 not self.component_review_report.startswith('SAVED RESULT'))
        dialog = QDialog(self)
        dialog.setWindowTitle('Software components — review before removal')
        dialog.resize(960,600)
        layout = QVBoxLayout(dialog)
        note = QLabel(('Saved labels — not a fresh check. Removal is unavailable.\n' if not fresh else '')+
                      'Critical, required and unknown components are kept. Optional does not mean unwanted. '
                      'Select only optional features you no longer want. Nothing is removed by selecting or reviewing them.')
        note.setWordWrap(True);layout.addWidget(note)
        table = QTableWidget(len(rows),3)
        table.setHorizontalHeaderLabels(['Status','Component','What this means'])
        table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        table.setWordWrap(True);table.verticalHeader().hide()
        table.setColumnWidth(0,175);table.setColumnWidth(1,245)
        table.horizontalHeader().setSectionResizeMode(2,QHeaderView.ResizeMode.Stretch)
        selectable = []
        colors = {'Critical — protected':'#89dc59','Required — keep':'#a8c9ef',
                  'Optional — review':'#e7c778','Unknown — keep':'#b8bdb9'}
        for index,row in enumerate(rows):
            for col,key in enumerate(('status','title','reason')):
                item=QTableWidgetItem(row[key]);item.setToolTip(row['name'])
                if col==0:
                    item.setForeground(QColor(colors[row['status']]))
                if col==0 and fresh and row['status']=='Optional — review':
                    item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                    item.setCheckState(Qt.CheckState.Unchecked)
                    selectable.append((item,row['name']))
                table.setItem(index,col,item)
        table.resizeRowsToContents();layout.addWidget(table,1)
        buttons=QHBoxLayout()
        review=QPushButton('Review selected removal…');review.setEnabled(False)
        review.setStyleSheet('font-size: 13px; padding: 7px;')
        done=QPushButton('Done');done.setStyleSheet('font-size: 13px; padding: 7px;')
        buttons.addWidget(review);buttons.addWidget(done);layout.addLayout(buttons)
        table.itemChanged.connect(lambda _item:review.setEnabled(any(item.checkState()==Qt.CheckState.Checked for item,_name in selectable)))
        chosen=[]
        def prepare():
            chosen.extend(name for item,name in selectable if item.checkState()==Qt.CheckState.Checked)
            dialog.accept()
        review.clicked.connect(prepare);done.clicked.connect(dialog.reject)
        dialog.exec()
        if chosen:
            self.start_removal_review(chosen)

    def start_removal_review(self, selected):
        if self.scan_worker is not None or self.cleanup_review_time is None:
            return
        rows={row['name']:row for row in read_component_labels(self.component_review_report)}
        if (time.monotonic()-self.cleanup_review_time>=300 or not selected or
                any(name not in rows or rows[name]['status']!='Optional — review' for name in selected)):
            QMessageBox.information(self,'Refresh cleanup preview','Run Free up space for a fresh review first.')
            return
        self.invalidate_review()
        for button in (self.check_button,self.install_button,self.cleanup_button,self.clear_cache_button,self.apply_updates_button):
            button.setEnabled(False)
        self.history_choices.setEnabled(False)
        self.status.setText('Preparing exact removal review — nothing removed')
        self.results.setPlainText('Rechecking package status, versions, protections and dependency impact…')
        self.scan_worker=RemovalPlanReview(self,selected)
        self.scan_worker.completed.connect(self.show_removal_plan)
        self.scan_worker.finished.connect(self.scan_finished)
        self.scan_worker.start()

    def show_removal_plan(self, summary, report, plan):
        self.record_history('removal_review',summary,report)
        self.status.setText(summary);self.results.setPlainText(report)
        self.pending_removal_confirmation=(report,plan) if plan else None
        if plan is None:
            QMessageBox.information(self,summary,report)

    def scan_finished(self):
        super().scan_finished()
        if self.pending_removal_confirmation is not None:
            QTimer.singleShot(0,self.confirm_reviewed_removal)

    def confirm_reviewed_removal(self):
        pending=self.pending_removal_confirmation
        self.pending_removal_confirmation=None
        if pending is None or self.scan_worker is not None:
            return
        report,plan=pending
        if time.monotonic()>=plan['expires']:
            self.results.setPlainText('The removal review expired. Run Free up space again. Nothing was removed.')
            return
        try:
            metadata=installed_package_metadata()
        except Exception as error:
            QMessageBox.information(self,'Removal review blocked',str(error))
            return
        descriptions='\n'.join('• '+component_title(name,metadata.get(name)) for name in plan['packages'])
        message=QMessageBox(self)
        message.setWindowTitle('Remove reviewed software components?')
        message.setText('Remove these '+str(len(plan['packages']))+' selected component(s)?')
        message.setInformativeText(descriptions+'\n\nContinue only if you no longer want these features. '
            'Administrator permission is required. Package configuration files are not purged. '
            'You may need to reinstall components to restore their features. Keep the computer powered on.')
        message.setDetailedText(report)
        remove=message.addButton('Remove reviewed components',QMessageBox.ButtonRole.AcceptRole)
        cancel=message.addButton('Cancel',QMessageBox.ButtonRole.RejectRole)
        message.setDefaultButton(cancel);message.exec()
        if message.clickedButton() is not remove:
            self.status.setText('Component removal canceled — nothing requested')
            self.results.setPlainText('Component removal canceled before authorization. Nothing was removed.')
            self.record_history('removal_cancel','Component removal canceled','Canceled before authorization. Nothing was removed.')
            return
        self.invalidate_review()
        for button in (self.check_button,self.install_button,self.cleanup_button,self.clear_cache_button,self.apply_updates_button):
            button.setEnabled(False)
        self.history_choices.setEnabled(False)
        self.results.setPlainText('Requesting authorization for the exact reviewed removal…\n')
        self.status.setText('Reviewed removal in progress — keep the computer powered on')
        self.scan_worker=ReviewedRemoval(self,plan)
        self.scan_worker.progress.connect(self.removal_progress)
        self.scan_worker.completed.connect(self.show_removal_result)
        self.scan_worker.finished.connect(self.scan_finished)
        self.scan_worker.start()

    def removal_progress(self, text):
        cursor=self.results.textCursor();cursor.movePosition(cursor.MoveOperation.End)
        cursor.insertText(text);self.results.setTextCursor(cursor);self.results.ensureCursorVisible()

    def show_removal_result(self, summary, report, attention):
        self.record_history('removal',summary,report)
        self.status.setText(summary);self.results.setPlainText(report)
        if attention:
            QMessageBox.warning(self,summary,report)
        elif summary=='Component removal not authorized':
            QMessageBox.information(self,summary,'Administrator permission was not granted. No removal was authorized.')


# A stable application identity lets KDE associate the window with its menu entry.
app = QApplication([sys.argv[0], '-name', 'linux-companion-rmd', *sys.argv[1:]])
app.setApplicationName('linux-companion-rmd')
app.setApplicationDisplayName('Linux Companion By RMD')
app.setDesktopFileName('linux-companion-rmd')
app.setWindowIcon(QIcon(str(Path(__file__).resolve().parent / 'linux-companion-rmd.png')))
try:
    if not claim_companion_instance(app):
        sys.exit(0)
except (OSError, RuntimeError) as error:
    QMessageBox.critical(None, 'Linux Companion could not open', str(error))
    sys.exit(1)

app.setStyle("Fusion")
app.setStyleSheet("""
QWidget {
    background: #151615; color: #e5e7e5;
    font-family: "DejaVu Sans"; font-size: 13px;
}
QLabel#title {font-size: 27px; font-weight: bold; color: #ededed;}
QLabel#muted {color: #a4aaa4; font-size: 12px;}
QLabel#cardTitle {font-size: 17px; font-weight: bold; color: #e5e7e5;}
QLabel#value {font-size: 27px; font-weight: bold; color: #89dc59;}
QFrame#card {
    background: #242624; border: 1px solid #414541;
    border-radius: 10px;
}
QFrame#card QLabel, QFrame#card QWidget {background: transparent;}
QFrame#footer {
    background: #202220; border: 1px solid #3b403b; border-radius: 8px;
}
QFrame#footer QLabel {background: transparent;}
QLabel#footerHeading {font-weight: bold; color: #cdddca;}
QPushButton {
    background: #303830; border: 1px solid #647b58;
    padding: 8px; border-radius: 7px; font-size: 14px; font-weight: bold;
}
QPushButton:disabled {background: #292e28; color: #a2b39b; border-color: #4a5844;}
QPushButton:hover {background: #425a36;}
QProgressBar {border: none; background: #3a4037; border-radius: 3px;}
QProgressBar::chunk {background: #83d34e; border-radius: 3px;}
""")
app.setStyleSheet(app.styleSheet() + '\n/* Reference layout: black, charcoal, green and white */\nQWidget {background: #111312;}\nQLabel#title {font-size: 27px; color: #ededed;}\nQFrame#card {\n    background: #242627; border: 1px solid #3d4140; border-radius: 12px;\n}\nQLabel#cardTitle {font-size: 23px; font-weight: bold;}\nQLabel#value {font-size: 31px; color: #f1f2f1; font-weight: bold;}\nQLabel#muted {font-size: 13px; color: #b8bdb9;}\nQPushButton {\n    font-size: 20px; background: #343638; border: 1px solid #464a47;\n    border-radius: 12px; padding: 12px;\n}\nQPushButton:disabled {background: #343638; color: #eceeec; border-color: #464a47;}\nQPushButton#primary:disabled {background: #369a3e; color: white; border-color: #48aa4d;}\nQProgressBar {background: #484b49; border: none; border-radius: 7px;}\nQProgressBar::chunk {background: #70d954; border-radius: 7px;}\nQFrame#footer {background: #282b29; border-radius: 12px;}\nQLabel#footerHeading {font-size: 17px; color: #ededed;}\n')
app.setStyleSheet(app.styleSheet() + """
QPushButton:disabled {
    background: #252827; color: #777e76; border-color: #454b43;
}
""")
window = RemovalCompanion()
window.setWindowIcon(app.windowIcon())
app._companion_window = window
window.show()
if getattr(app, '_companion_activation_pending', False):
    QTimer.singleShot(0, lambda: raise_companion_window(app))
sys.exit(app.exec())

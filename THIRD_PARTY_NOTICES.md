# Third-party components

Linux Companion By RMD uses the components below. They retain their own copyrights and applicable licenses. The application's GPL-3.0-or-later notice does not claim ownership of them or impose additional restrictions on them.

This source-and-installer archive does not include Python, Qt/PySide6, psutil, python-apt, APT, dpkg or other system-tool binaries or source trees. The installer does not download or install them. Users obtain dependencies separately. Their license texts and notices are supplied by their upstream/distribution packages. Anyone distributing a combined runtime, dependency wheels, frozen executable or OS image must also fulfill the exact dependencies' corresponding license/source/notice obligations; this archive is not a complete notice/source kit for such a different distribution.

## Python

Python Software Foundation and other copyright holders. Python is available under the Python Software Foundation License and other applicable historical/component licenses.

- Copyright and license: https://docs.python.org/3/license.html
- Source: https://github.com/python/cpython

## PySide6, Shiboken and Qt

The Qt Company Ltd. and other contributors. Qt for Python offers LGPLv3/GPLv3 and commercial licensing options. Individual Qt modules and included third-party components may have additional or different terms. This app imports QtCore, QtGui and QtWidgets; it does not import WebEngine or PDF modules.

The application's GPLv3-or-later grant does not remove recipients' independently applicable LGPL/GPL rights in Qt libraries. Users may replace/modify the libraries in accordance with those licenses. This Python-source distribution does not statically link or bundle them and does not prevent running compatible modified libraries.

- Qt for Python licenses: https://doc.qt.io/qtforpython-6/licenses.html
- Source and licensing files: https://code.qt.io/cgit/pyside/pyside-setup.git/
- Qt source: https://code.qt.io/
- LGPL requirements: https://www.qt.io/development/open-source-lgpl-obligations

## psutil

Giampaolo Rodola and contributors. psutil is distributed under the BSD 3-Clause license. This app imports it as a separately installed Python dependency.

- Project and source: https://github.com/giampaolo/psutil
- Upstream license: https://github.com/giampaolo/psutil/blob/master/LICENSE

## python-apt / apt_pkg

Canonical Ltd., Julian Andres Klode and other contributors. Debian's python-apt copyright metadata specifies GPL version 2 or later for the main code. The application's privileged removal helper imports apt, apt_pkg and apt.progress.base. The application's original code is released under GPL version 3 or later; the GPLv3 option is used for compatibility when combining with GPL-2-or-later material. The upstream project retains its own license notices.

- Source: https://salsa.debian.org/apt-team/python-apt
- Copyright metadata: https://metadata.ftp-master.debian.org/changelogs/main/p/python-apt/python-apt_3.0.0_copyright
- Installed Ubuntu notice: /usr/share/doc/python3-apt/copyright

## Standalone Linux utilities

The application invokes separately installed programs such as apt-get, dpkg, dpkg-query, lsblk, lspci, smartctl where available, and pkexec for graphical administrator authorization. They are independent upstream packages with their own licenses. This release does not include copies of those programs. Consult the respective packages' /usr/share/doc/<package>/copyright files and upstream source for the versions installed on the user's system.

## Application and icon

Raymond Middleton supplies the original application material and the approved lion icon with the rights stated in LICENSE.md. No upstream Python, Qt, APT or Linux-project endorsement is implied. No test VM image, private maintenance history or user preferences are part of this release.

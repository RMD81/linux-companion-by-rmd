#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Raymond Middleton
"""Rebuild embedded source/artwork/notices using only Python's standard library."""
import ast
import base64
import hashlib
from pathlib import Path
import sys
import zlib


def build(folder, output):
    folder=Path(folder)
    template=folder/'install_linux_companion_v0234.py'
    if not template.is_file():
        template=folder/'installer_source.py'
    text=template.read_text()
    source=(folder/'linux_companion_v0234.py').read_bytes()
    icon=(folder/'linux-companion-rmd.png').read_bytes()
    assets={name:(folder/name).read_text() for name in
            ('COPYING','LICENSE.md','THIRD_PARTY_NOTICES.md','BUILDING.md','build_installer.py')}
    replacements={
        'APP_DIGEST':hashlib.sha256(source).hexdigest(),
        'APP_PAYLOAD':base64.b85encode(zlib.compress(source,9)).decode(),
        'ICON_DIGEST':hashlib.sha256(icon).hexdigest(),
        'ICON_PAYLOAD':base64.b85encode(icon).decode(),
        'DISTRIBUTION_ASSETS':assets,
        'DISTRIBUTION_DIGESTS':{k:hashlib.sha256(v.encode()).hexdigest() for k,v in assets.items()},
    }
    tree=ast.parse(text)
    found=set()
    for node in tree.body:
        if isinstance(node,ast.Assign) and isinstance(node.targets[0],ast.Name):
            name=node.targets[0].id
            if name in replacements:
                text=text.replace(ast.get_source_segment(template.read_text(),node),
                                  name+' = '+repr(replacements[name]),1)
                found.add(name)
    if found!=set(replacements):
        raise RuntimeError('Required installer template fields are missing.')
    compile(text,str(output),'exec')
    Path(output).write_text(text)
    print('Rebuilt installer:',output)


if __name__=='__main__':
    base=Path(__file__).resolve().parent
    target=Path(sys.argv[1]) if len(sys.argv)==2 else base/'rebuilt_installer.py'
    if len(sys.argv)>2:
        raise SystemExit('Usage: python3 build_installer.py [output_file]')
    build(base,target)

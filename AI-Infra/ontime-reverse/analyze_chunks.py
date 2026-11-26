# -*- coding: utf-8 -*-
"""Aggregate endpoint literals across all task-hall chunks."""
import io
import os
import re

HALL = r'D:\All Projects\AI-Infra\ontime-reverse\bundle\hall'

endpoints = {}
for fn in sorted(os.listdir(HALL)):
    if not fn.endswith('.js'):
        continue
    src = io.open(os.path.join(HALL, fn), encoding='utf-8', errors='replace').read()
    for m in re.finditer(r'["\'`](/[A-Za-z0-9_\-/{}$.:]{2,140})["\'`]', src):
        s = m.group(1)
        low = s.lower()
        if any(x in low for x in ('assets/', '.svg', '.png', '.gif', '.css', '.js', '.glb',
                                  '.woff', '.ico', '.ttf', '/src/views', '/src/layout')):
            continue
        endpoints.setdefault(s, set()).add(fn)

print('total distinct endpoint literals: %d\n' % len(endpoints))
for s in sorted(endpoints):
    print(s)

print('\n===== download / file / export related =====')
for s in sorted(endpoints):
    low = s.lower()
    if any(k in low for k in ('download', 'export', 'zip', 'oss', 'file', 'upload', 'package', 'pack')):
        print('%s   <- %s' % (s, sorted(endpoints[s])[:3]))

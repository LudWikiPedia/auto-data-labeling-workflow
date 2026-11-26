# -*- coding: utf-8 -*-
"""Static-ish extraction from the target bundle: endpoints, token keys, presigned URL flow."""
import io
import re
import sys

PATH = r'D:\All Projects\AI-Infra\ontime-reverse\bundle\pc-index.js'
src = io.open(PATH, 'r', encoding='utf-8', errors='replace').read()
print('bundle chars: %d' % len(src))


def show(title, pattern, ctx=140, limit=12):
    print('\n===== %s =====' % title)
    n = 0
    seen = set()
    for m in re.finditer(pattern, src, re.I):
        a = max(0, m.start() - ctx)
        b = min(len(src), m.end() + ctx)
        frag = src[a:b].replace('\n', ' ')
        key = frag[:80]
        if key in seen:
            continue
        seen.add(key)
        print('---\n%s' % frag)
        n += 1
        if n >= limit:
            break
    if n == 0:
        print('(none)')


show('token key construction', r'prod token', 220, 6)
show('localStorage get/set keys', r'lwe\.(?:get|set)\(', 120, 8)
show('presignedUrl', r'presignedUrl', 200, 8)
show('axios instance creation', r'create\(\{timeout', 260, 4)

# Endpoint-ish string literals
cands = set()
for m in re.finditer(r'["\'`]([A-Za-z0-9_\-/{}.:$]{3,90})["\'`]', src):
    s = m.group(1)
    if not s or ' ' in s:
        continue
    low = s.lower()
    if any(x in low for x in ('.js', '.css', '.svg', '.png', '.gif', '.glb', '.json', 'assets/')):
        continue
    if '/' not in s:
        continue
    if low.startswith(('http://', 'https://', 'ws://')):
        cands.add(s)
        continue
    segs = [p for p in s.split('/') if p]
    if not segs:
        continue
    if all(re.fullmatch(r'[a-z0-9_\-]+', p) for p in segs) and len(segs) >= 1:
        cands.add(s)

print('\n===== endpoint-ish literals (%d) =====' % len(cands))
for s in sorted(cands):
    print(s)

KEYWORDS = ('record', 'project', 'dataset', 'frame', 'data', 'file', 'oss', 'minio',
            's3', 'url', 'token', 'login', 'task', 'anno', 'export', 'download', 'zip')
print('\n===== keyword literals =====')
kw = set()
for m in re.finditer(r'["\'`]([A-Za-z0-9_\-/{}.:$]{4,90})["\'`]', src):
    s = m.group(1)
    low = s.lower()
    if ' ' in s or '.' in s and not low.endswith(('.zip', '.pcd', '.json')):
        continue
    if any(k in low for k in KEYWORDS) and '/' in s:
        kw.add(s)
for s in sorted(kw):
    if s not in cands:
        print(s)

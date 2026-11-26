# -*- coding: utf-8 -*-
import io
import os
import re

D = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'bundle', 'hall2')
hits = {}
pat = re.compile(r'''["'`]((?:/)?[A-Za-z0-9_\-]*(?:V2|V1)?/(?:dataset|sampleTask|record|task|project|data)[A-Za-z0-9_\-/{}$.]*)["'`]''')
for fn in os.listdir(D):
    if not fn.endswith('.js'):
        continue
    src = io.open(os.path.join(D, fn), encoding='utf-8', errors='replace').read()
    for m in pat.finditer(src):
        hits.setdefault(m.group(1), set()).add(fn)

print('candidates: %d' % len(hits))
for k in sorted(hits):
    print('%-58s %s' % (k, sorted(hits[k])[:2]))

print('\n--- files containing "领取" ---')
for fn in os.listdir(D):
    if not fn.endswith('.js'):
        continue
    src = io.open(os.path.join(D, fn), encoding='utf-8', errors='replace').read()
    if '领取' in src:
        print(fn, [s for s in re.findall(r'[^\n]{0,40}领取[^\n]{0,40}', src)][:4])

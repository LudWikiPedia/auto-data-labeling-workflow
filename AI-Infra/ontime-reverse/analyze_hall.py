# -*- coding: utf-8 -*-
import io
import re

PATH = r'D:\All Projects\AI-Infra\ontime-reverse\bundle\hall-index.js'
src = io.open(PATH, 'r', encoding='utf-8', errors='replace').read()
print('chars=%d' % len(src))

eps = set()
for m in re.finditer(r'["\'`](/[A-Za-z0-9_\-/{}$.:]{2,140})["\'`]', src):
    s = m.group(1)
    if any(x in s.lower() for x in ('assets/', '.svg', '.png', '.gif', '.css', '.js', '.glb', '.woff', '.ico', '.ttf')):
        continue
    eps.add(s)

print('\n===== path literals (%d) =====' % len(eps))
for s in sorted(eps):
    print(s)


def show(title, pattern, ctx=170, limit=10):
    print('\n===== %s =====' % title)
    n = 0
    seen = set()
    for m in re.finditer(pattern, src):
        a = max(0, m.start() - ctx)
        b = min(len(src), m.end() + ctx)
        frag = src[a:b].replace('\n', ' ')
        if frag[:70] in seen:
            continue
        seen.add(frag[:70])
        print('---\n%s' % frag)
        n += 1
        if n >= limit:
            break
    if n == 0:
        print('(none)')


show('chinese claim/download strings', r'(领取|下载|提包|题包)', 150, 14)
show('download-ish api names', r'(download|export|claim|receive|receiveTask|accept)', 130, 14)

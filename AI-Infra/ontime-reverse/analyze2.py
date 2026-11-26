# -*- coding: utf-8 -*-
import io
import re

PATH = r'D:\All Projects\AI-Infra\ontime-reverse\bundle\pc-index.js'
src = io.open(PATH, 'r', encoding='utf-8', errors='replace').read()

# every quoted literal that looks like an absolute endpoint path
eps = set()
for m in re.finditer(r'["\'`](/[A-Za-z0-9_\-/{}$.:]{2,140})["\'`]', src):
    s = m.group(1)
    if any(x in s.lower() for x in ('assets/', '.svg', '.png', '.gif', '.css', '.js', '.glb', 'draco')):
        continue
    eps.add(s)

print('===== absolute-path literals (%d) =====' % len(eps))
for s in sorted(eps):
    print(s)


def show(title, pattern, ctx=180, limit=10):
    print('\n===== %s =====' % title)
    n = 0
    seen = set()
    for m in re.finditer(pattern, src, re.I):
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


show('data load: frame/source url', r'(frameList|dataList|getDataInfo|sourceUrl|filePath|objectKey)', 160, 10)
show('presign producers', r'(ossToken|stsToken|presign|getSignedUrl|signedUrl)', 160, 8)
show('login / user', r'["\']/(?:[A-Za-z0-9_\-]*)?(?:login|user|auth)[A-Za-z0-9_\-/]*["\']', 120, 10)
show('tool init payload', r'(recordId|projectId|datasetId)', 120, 10)

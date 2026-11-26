# -*- coding: utf-8 -*-
"""Download every lazily-loaded chunk of the task hall and index its API literals."""
import io
import os
import re
import time

import requests

BASE = 'http://9.20.7.7:8070'
HERE = r'D:\All Projects\AI-Infra\ontime-reverse'
HALL = os.path.join(HERE, 'bundle', 'hall')
os.makedirs(HALL, exist_ok=True)

src = io.open(os.path.join(HERE, 'bundle', 'hall-index.js'), encoding='utf-8', errors='replace').read()
chunks = sorted(set(re.findall(r'assets/([A-Za-z0-9_\-\.]+\.js)', src)))
print('chunk refs found: %d' % len(chunks))

s = requests.Session()
s.headers.update({'User-Agent': 'Mozilla/5.0 Edg/141.0.0.0'})
ok = 0
for name in chunks:
    dst = os.path.join(HALL, name)
    if os.path.exists(dst) and os.path.getsize(dst) > 0:
        ok += 1
        continue
    url = '%s/assets/%s' % (BASE, name)
    try:
        r = s.get(url, timeout=60)
        if r.status_code == 200 and len(r.content) > 200:
            io.open(dst, 'wb').write(r.content)
            ok += 1
        else:
            print('  fail %s -> %s %d' % (name, r.status_code, len(r.content)))
    except Exception as exc:
        print('  err %s :: %r' % (name, exc))
    time.sleep(0.02)
print('downloaded: %d / %d' % (ok, len(chunks)))

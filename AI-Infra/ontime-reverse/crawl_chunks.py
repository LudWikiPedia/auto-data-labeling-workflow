# -*- coding: utf-8 -*-
"""Crawl task-hall chunks transitively (index -> stub -> real component code)."""
import io
import os
import re
import time

import requests

BASE = 'http://9.20.7.7:8070'
HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, 'bundle', 'hall2')
os.makedirs(OUT, exist_ok=True)

seed = [name for name in os.listdir(os.path.join(HERE, 'bundle', 'hall')) if name.endswith('.js')]
seen = set()
queue = list(seed)
s = requests.Session()
s.headers.update({'User-Agent': 'Mozilla/5.0 Edg/141'})
fetched = 0

while queue and fetched < 1200:
    name = queue.pop(0)
    if name in seen:
        continue
    seen.add(name)
    path = os.path.join(OUT, name)
    try:
        if os.path.exists(path) and os.path.getsize(path) > 0:
            data = io.open(path, 'rb').read()
        else:
            url = '%s/assets/%s' % (BASE, name)
            r = s.get(url, timeout=60)
            if r.status_code != 200:
                print('  miss %s -> %s' % (name, r.status_code))
                continue
            data = r.content
            io.open(path, 'wb').write(data)
            fetched += 1
    except Exception as exc:
        print('  err %s :: %r' % (name, exc))
        continue
    text = data.decode('utf-8', 'replace')
    for m in re.finditer(r'from\s*"\./([A-Za-z0-9_\-\.]+\.js)"', text):
        dep = m.group(1)
        if dep not in seen:
            queue.append(dep)
    time.sleep(0.01)

print('files present: %d (downloads this run: %d)' % (len(os.listdir(OUT)), fetched))

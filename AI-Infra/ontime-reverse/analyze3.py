# -*- coding: utf-8 -*-
import io
import re

PATH = r'D:\All Projects\AI-Infra\ontime-reverse\bundle\pc-index.js'
src = io.open(PATH, 'r', encoding='utf-8', errors='replace').read()


def show(title, pattern, ctx=200, limit=8):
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


show('mwe constant map', r'(ANNOTATION\s*:\s*["\'][^"\']+["\'])', 200, 3)
show('findAllDataByRecordId', r'findAllDataByRecordId', 260, 5)
show('dataset info call', r'dataset/info', 240, 3)
show('binary fetch / arrayBuffer', r'(arrayBuffer\(\)|responseType\s*:\s*["\']arraybuffer)', 200, 6)
show('file-url literals', r'["\'`][^"\'`]*(?:/oss|/file|/static|/download|/media)[^"\'`]{0,90}["\'`]', 120, 12)
show('object storage host hints', r'(minio|aliyuncs|myqcloud|amazonaws|obs\.|s3)', 140, 8)

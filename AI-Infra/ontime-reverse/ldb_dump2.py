# -*- coding: utf-8 -*-
"""Corrected Chromium Local Storage leveldb reader: key/value extraction."""
import io
import json
import os
import struct

import snappy

MAGIC = 0xdb4775248b80fb57
LD = (os.environ.get('LD_DIR') or
      r'C:\Users\98060\AppData\Local\Microsoft\Edge\User Data\Default\Local Storage\leveldb')


def varint(buf, pos):
    result = 0
    shift = 0
    while True:
        b = buf[pos]
        pos += 1
        result |= (b & 0x7F) << shift
        if not b & 0x80:
            return result, pos
        shift += 7


def block(data, off, size):
    payload = data[off:off + size]
    ctype = data[off + size] if off + size < len(data) else 0
    if ctype == 1:
        try:
            return snappy.decompress(payload)
        except Exception:
            return None
    if ctype == 0:
        return payload
    return None


def entries(blk):
    if not blk or len(blk) < 4:
        return
    n = len(blk)
    num_restarts = struct.unpack_from('<I', blk, n - 4)[0]
    limit = n - 4 - 4 * num_restarts
    if limit <= 0:
        return
    pos = 0
    prev = b''
    while pos < limit:
        shared, pos = varint(blk, pos)
        nonshared, pos = varint(blk, pos)
        vlen, pos = varint(blk, pos)
        key = prev[:shared] + blk[pos:pos + nonshared]
        pos += nonshared
        val = blk[pos:pos + vlen]
        pos += vlen
        prev = key
        yield key, val


def table(path):
    data = io.open(path, 'rb').read()
    if len(data) < 48 or struct.unpack_from('<Q', data, len(data) - 8)[0] != MAGIC:
        return
    footer = data[len(data) - 48:]
    pos = 0
    _mo, pos = varint(footer, pos)
    _ms, pos = varint(footer, pos)
    io_, pos = varint(footer, pos)
    is_, pos = varint(footer, pos)
    idx = block(data, io_, is_)
    for _k, handle in entries(idx):
        h = 0
        off, h = varint(handle, h)
        size, h = varint(handle, h)
        for k, v in entries(block(data, off, size)):
            yield k, v


def dec(raw):
    if not raw:
        return ''
    if raw[0] == 0:
        return raw[1:].decode('utf-16-le', 'replace')
    if raw[0] == 1:
        return raw[1:].decode('latin-1', 'replace')
    return raw.decode('utf-8', 'replace')


found = {}
for fn in sorted(os.listdir(LD)):
    if not fn.endswith('.ldb'):
        continue
    total = 0
    hits = 0
    for k, v in table(os.path.join(LD, fn)):
        total += 1
        try:
            ks = k.decode('utf-8', 'replace')
        except Exception:
            ks = repr(k)
        if '9.20.7.7' in ks:
            hits += 1
            vv = dec(v)
            found[ks] = vv
            print('[%s] KEY=%r' % (fn, ks))
            print('     VAL=%s' % (vv[:900],))
    print('-- %s entries=%d site-hits=%d' % (fn, total, hits))

print('\n==== summary ====')
for k, v in found.items():
    print(k, '=>', (v[:120] if len(v) > 120 else v))

# -*- coding: utf-8 -*-
"""Ontime raw-package downloader.

Pipeline per record:
  1. GET /annotationV2/data/findAllDataByRecordId/{id}      -> frame ids (read-only)
  2. GET /annotationV2/data/listByIds?dataIds=a,b,c          -> presigned COS urls (read-only)
  3. GET each presigned COS url                              -> encrypted blob (direct CDN)
  4. RSA(PKCS1v15) unwrap per-file AES key, AES-ECB/PKCS7 decrypt
  5. write a clean local package tree

No workflow/claim/status endpoint is touched, so the platform-side task state is
never modified: the only requests are metadata reads plus the same CDN GETs the
browser itself performs.
"""
import argparse
import base64
import concurrent.futures as futures
import hashlib
import io
import json
import os
import sys
import time

import requests
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import padding
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

BASE = 'http://9.20.7.7:8070'
HERE = os.path.dirname(os.path.abspath(__file__))
UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) ' \
     'Chrome/141.0.0.0 Safari/537.36 Edg/141.0.0.0'

DIR_ORDER = ['pointCloud', 'image0', 'image1', 'image2', 'image3', 'cameraConfig', 'position']


def auth_headers():
    auth = json.load(open(os.path.join(HERE, '_auth.json'), encoding='utf-8'))
    return {'Authorization': 'Bearer ' + auth['token'], 'User-Agent': UA,
            'Accept': 'application/json, text/plain, */*'}


def private_key():
    pem = io.open(os.path.join(HERE, 'rsa_private.pem'), 'rb').read()
    return serialization.load_pem_private_key(pem, password=None)


def api_get(path, params=None, tries=3):
    last = None
    for _ in range(tries):
        try:
            r = requests.get(BASE + path, headers=auth_headers(), params=params, timeout=60)
            r.raise_for_status()
            body = r.json()
            if body.get('code') not in (0, None):
                raise RuntimeError('api code %s: %s' % (body.get('code'), body.get('message')))
            return body['data']
        except Exception as exc:            # noqa: BLE001 - retry any transient failure
            last = exc
            time.sleep(1.0)
    raise RuntimeError('GET %s failed: %r' % (path, last))


def frames_of(record_id):
    return api_get('/annotationV2/data/findAllDataByRecordId/%s' % record_id)


def manifest_of(data_ids):
    out = []
    for i in range(0, len(data_ids), 10):
        out.extend(api_get('/annotationV2/data/listByIds',
                           {'dataIds': ','.join(str(x) for x in data_ids[i:i + 10])}))
    return out


def decrypt_blob(raw, key):
    """raw = b'<rsa-b64>\\n<aes-b64>'; returns plaintext bytes."""
    text = raw.decode('utf-8', 'replace') if isinstance(raw, bytes) else raw
    parts = text.split('\n')
    if len(parts) < 2:
        return raw
    try:
        aes_b64 = key.decrypt(base64.b64decode(parts[0]), padding.PKCS1v15())
        try:
            aes_key = base64.b64decode(aes_b64)
            if len(aes_key) not in (16, 24, 32):
                aes_key = aes_b64
        except Exception:
            aes_key = aes_b64
        data = base64.b64decode(''.join(parts[1:]))
        dec = Cipher(algorithms.AES(aes_key), modes.ECB()).decryptor()
        plain = dec.update(data) + dec.finalize()
        pad = plain[-1]
        if 1 <= pad <= 16 and plain[-pad:] == bytes([pad]) * pad:
            plain = plain[:-pad]
        return plain
    except Exception as exc:               # noqa: BLE001 - report and keep raw bytes
        print('    decrypt-fail %r' % (exc,))
        return raw


def safe(name):
    return ''.join(c if c not in '\\/:*?"<>|' else '_' for c in str(name))


def fetch_one(job, key, verify_sha):
    url, dst, encrypted = job
    for attempt in range(4):
        try:
            r = requests.get(url, timeout=300, headers={'User-Agent': UA})
            r.raise_for_status()
            raw = r.content
            plain = decrypt_blob(raw, key) if encrypted else raw
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            with open(dst, 'wb') as fh:
                fh.write(plain)
            return {'path': dst, 'bytes': len(plain), 'raw_bytes': len(raw),
                    'sha256': hashlib.sha256(plain).hexdigest() if verify_sha else None,
                    'status': 'ok'}
        except Exception as exc:           # noqa: BLE001
            if attempt == 3:
                return {'path': dst, 'status': 'failed', 'error': repr(exc)}
            time.sleep(1.5 * (attempt + 1))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('record_id')
    ap.add_argument('--out', default=os.path.join(HERE, 'raw'))
    ap.add_argument('--frames', type=int, default=0, help='limit frame count, 0 = all')
    ap.add_argument('--workers', type=int, default=8)
    ap.add_argument('--record-name', default=None)
    args = ap.parse_args()

    key = private_key()
    frames = frames_of(args.record_id)
    if args.frames:
        frames = frames[:args.frames]
    name = args.record_name or ('record_%s' % args.record_id)
    root = os.path.join(args.out, safe(name))
    print('record %s: %d frame(s) -> %s' % (args.record_id, len(frames), root))

    rows = manifest_of([f['dataId'] for f in frames])

    jobs = []
    index = {}
    for row in rows:
        fname = safe(row.get('name') or row['id'])
        for src in row.get('content') or []:
            dirname = safe(src.get('name') or 'misc')
            for entry in src.get('files') or []:
                f = entry.get('file') or {}
                if f.get('binary'):
                    f = f['binary']
                url = f.get('url')
                if not url:
                    continue
                dst = os.path.join(root, fname, dirname, safe(entry.get('name') or f.get('name')))
                jobs.append((url, dst, bool(f.get('isEncrypted'))))
                index[dst] = {'frame': fname, 'dir': dirname,
                              'name': entry.get('name'),
                              'size': f.get('size'),
                              'bucket': f.get('bucketName'),
                              'object': f.get('path'),
                              'encrypted': bool(f.get('isEncrypted'))}

    print('files to fetch: %d (%.1f MB declared)'
          % (len(jobs), sum((index[j[1]]['size'] or 0) for j in jobs) / 1048576.0))

    results = []
    t0 = time.time()
    with futures.ThreadPoolExecutor(max_workers=args.workers) as pool:
        futs = {pool.submit(fetch_one, j, key, True): j for j in jobs}
        done = 0
        for fut in futures.as_completed(futs):
            res = fut.result()
            results.append(res)
            done += 1
            flag = 'ok  ' if res['status'] == 'ok' else 'FAIL'
            print('  [%3d/%3d] %s %s %s' % (done, len(jobs), flag,
                                            '%.1f MB' % (res.get('bytes', 0) / 1048576.0),
                                            os.path.relpath(res['path'], root)))

    ok = [r for r in results if r['status'] == 'ok']
    print('\ndone in %.1fs: %d ok, %d failed, %.2f MB on disk'
          % (time.time() - t0, len(ok), len(results) - len(ok),
             sum(r.get('bytes', 0) for r in ok) / 1048576.0))

    for r in results:
        extra = index.get(r['path'], {})
        r.update({k: extra.get(k) for k in ('frame', 'dir', 'name', 'bucket', 'object', 'encrypted')})
    with open(os.path.join(root, '_download_manifest.json'), 'w', encoding='utf-8') as fh:
        json.dump({'recordId': args.record_id, 'frames': [f['dataId'] for f in frames],
                   'files': results}, fh, ensure_ascii=False, indent=1)
    print('manifest -> %s' % os.path.join(root, '_download_manifest.json'))
    return 0 if len(ok) == len(results) else 1


if __name__ == '__main__':
    sys.exit(main())

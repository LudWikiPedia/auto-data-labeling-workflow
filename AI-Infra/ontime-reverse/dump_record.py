# -*- coding: utf-8 -*-
"""Enumerate every frame of a record and dump the file manifest with presigned URLs."""
import json
import os

import requests

BASE = 'http://9.20.7.7:8070'
HERE = os.path.dirname(os.path.abspath(__file__))
auth = json.load(open(os.path.join(HERE, '_auth.json'), encoding='utf-8'))
H = {'Authorization': 'Bearer ' + auth['token'],
     'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) Edg/141'}

RECORD = os.environ.get('RECORD_ID', '18969')


def get_frames(record_id):
    r = requests.get('%s/annotationV2/data/findAllDataByRecordId/%s' % (BASE, record_id),
                     headers=H, timeout=60)
    r.raise_for_status()
    return r.json()['data']


def list_by_ids(ids):
    r = requests.get('%s/annotationV2/data/listByIds' % BASE, headers=H,
                     params={'dataIds': ','.join(str(i) for i in ids)}, timeout=120)
    r.raise_for_status()
    return r.json()['data']


def main():
    frames = get_frames(RECORD)
    ids = [f['dataId'] for f in frames]
    print('record %s: %d frames' % (RECORD, len(ids)))

    manifest = []
    for chunk_start in range(0, len(ids), 10):
        batch = ids[chunk_start:chunk_start + 10]
        manifest.extend(list_by_ids(batch))

    out = os.path.join(HERE, '_manifest_%s.json' % RECORD)
    with open(out, 'w', encoding='utf-8') as fh:
        json.dump(manifest, fh, ensure_ascii=False, indent=1)
    print('manifest -> %s (%d records)' % (out, len(manifest)))

    for row in manifest:
        dirs = {}
        enc = set()
        total = 0
        for src in row.get('content') or []:
            names = []
            for entry in src.get('files') or []:
                f = entry.get('file') or {}
                if f.get('binary'):
                    f = f['binary']
                names.append('%s(%s B)' % (f.get('name'), f.get('size')))
                enc.add(bool(f.get('isEncrypted')))
                total += f.get('size') or 0
            dirs[src.get('name')] = names
        print('\nframe %s  name=%s  size=%.2f MB  encrypted=%s'
              % (row['id'], row.get('name'), total / 1048576.0, sorted(enc)))
        for k, v in dirs.items():
            print('   %-16s %s' % (k, ', '.join(v)))


if __name__ == '__main__':
    main()

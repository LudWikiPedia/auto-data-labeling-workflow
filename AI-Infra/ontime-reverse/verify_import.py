# -*- coding: utf-8 -*-
"""校验：Xtreme1 里存的 PCD 与本地解密出的 PCD 是否逐字节一致。

    python verify_import.py --dataset 'Ontime_23230_原始点云' --local raw/dataset_23230
"""
import argparse
import hashlib
import json
import os
import secrets
import sys
from urllib.parse import urlencode
from urllib.request import ProxyHandler, Request, build_opener

HTTP = build_opener(ProxyHandler({}))
BASE = os.environ.get('XTREME1_BASE', 'http://127.0.0.1:18090')
TOKEN = ''
HERE = os.path.dirname(os.path.abspath(__file__))


def api(path, body=None):
    headers = {'Content-Type': 'application/json'}
    if TOKEN:
        headers['Authorization'] = 'Bearer ' + TOKEN
    req = Request(BASE + '/api' + path, headers=headers,
                  data=json.dumps(body).encode() if body is not None else None)
    with HTTP.open(req, timeout=300) as resp:
        data = json.load(resp)
    if data.get('code') != 'OK':
        raise RuntimeError('%s: %s' % (path, data.get('message')))
    return data.get('data')


def frames_of(dataset_id):
    roots = api('/data/findByPage?' + urlencode(
        dict(datasetId=dataset_id, pageNo=1, pageSize=500)))['list']
    frames = []
    for root in roots:
        if root.get('type') == 'SCENE' or root.get('itemType') == 'SCENE':
            kids = api('/data/findByPage?' + urlencode(
                dict(datasetId=dataset_id, parentId=root['id'], pageNo=1, pageSize=500)))['list']
            for k in kids:
                k['_scene'] = root.get('name')
            frames.extend(kids)
        else:
            frames.append(root)
    return frames


def main():
    global TOKEN
    ap = argparse.ArgumentParser()
    ap.add_argument('--dataset', required=True, help='Xtreme1 数据集名')
    ap.add_argument('--local', required=True, help='本地 raw 目录，如 raw/dataset_23230')
    ap.add_argument('--all', action='store_true', help='校验全部帧（默认抽查 4 帧）')
    args = ap.parse_args()

    TOKEN = api('/user/register', dict(
        username='verify-' + secrets.token_hex(4) + '@example.invalid',
        password=secrets.token_urlsafe(20)))['token']
    datasets = api('/dataset/findByPage?pageNo=1&pageSize=200')['list']
    ds = next(d for d in datasets if d['name'] == args.dataset)
    frames = frames_of(ds['id'])
    frames.sort(key=lambda f: f['name'])
    print('数据集: %s (id=%s, %s)  帧数=%d  场景=%d'
          % (ds['name'], ds['id'], ds['type'], len(frames),
             len({f.get('_scene') for f in frames})))

    picked = frames if args.all else (frames[:3] + frames[-1:])
    ok, checked = 0, []
    for frame in picked:
        info = api('/data/listByIds?' + urlencode(dict(dataIds=frame['id'])))[0]
        entry = next(n for n in info['content'] if 'lidar_point_cloud' in n['name'])['files'][0]['file']
        with HTTP.open(entry['url'], timeout=180) as resp:
            stored = resp.read()
        name = frame['name']
        local = os.path.join(HERE, args.local, name, 'pointCloud', name + '.pcd')
        with open(local, 'rb') as fh:
            mine = fh.read()
        same = hashlib.sha256(stored).hexdigest() == hashlib.sha256(mine).hexdigest()
        ok += 1 if same else 0
        checked.append(dict(frame=name, scene=frame.get('_scene'), stored=len(stored),
                            local=len(mine), same=same,
                            sha256=hashlib.sha256(stored).hexdigest()))
        print('  %-22s 平台 %d B / 本地 %d B  一致=%s' % (name, len(stored), len(mine), same))

    print('\n逐字节一致: %d / %d' % (ok, len(checked)))
    out = os.path.join(HERE, 'xtreme1-import', 'verify_%s.json' % ds['id'])
    with open(out, 'w', encoding='utf-8') as fh:
        json.dump({'dataset': ds['name'], 'datasetId': ds['id'], 'frames': len(frames),
                   'checked': checked}, fh, ensure_ascii=False, indent=1)
    print('结果 -> %s' % out)
    return 0 if ok == len(checked) else 1


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    sys.exit(main())

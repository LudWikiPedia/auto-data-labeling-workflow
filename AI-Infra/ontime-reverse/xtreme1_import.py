# -*- coding: utf-8 -*-
"""把原始提包 zip 自动导入本机 Xtreme1（走改造入口的 /api/data/upload）。

流程复刻自 remote-inference/smoke_sgm_local.py：
    注册/登录 → 找或建数据集 → 取预签名地址上传 zip 到 MinIO
    → POST /api/data/upload（nginx 转给适配器） → 轮询解析状态 → 统计帧

可作为模块调用：import_zip(zip_path, dataset_name, dtype) -> dict
"""
import argparse
import json
import os
import secrets
import sys
import time
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import ProxyHandler, Request, build_opener

HTTP = build_opener(ProxyHandler({}))
BASE = os.environ.get('XTREME1_BASE', 'http://127.0.0.1:18090')
TOKEN = ''


def api(path, body=None, timeout=600):
    headers = {'Content-Type': 'application/json'}
    if TOKEN:
        headers['Authorization'] = 'Bearer ' + TOKEN
    req = Request(BASE + '/api' + path, headers=headers,
                  data=json.dumps(body).encode() if body is not None else None)
    try:
        with HTTP.open(req, timeout=timeout) as resp:
            data = json.load(resp)
    except HTTPError as err:
        try:
            detail = json.load(err)
        except Exception:
            detail = {}
        raise RuntimeError('%s HTTP %s: %s'
                           % (path.split('?')[0], err.code, detail.get('message', 'request failed')))
    if data.get('code') != 'OK':
        raise RuntimeError('%s: %s' % (path.split('?')[0], data.get('message', data.get('code'))))
    return data.get('data')


def login(force=False):
    """建立一个本地 Xtreme1 会话。默认复用已有 token（批量导入时不要每次注册新账号）。"""
    global TOKEN
    if TOKEN and not force:
        return 'reused'
    account = 'ontime-import-' + secrets.token_hex(4) + '@example.invalid'
    TOKEN = api('/user/register',
                dict(username=account, password=secrets.token_urlsafe(24)))['token']
    print('  本地账号: %s' % account)
    return account


def ensure_dataset(name, dtype):
    page = api('/dataset/findByPage?pageNo=1&pageSize=200')
    for ds in page.get('list') or []:
        if ds.get('name') == name:
            return ds, False
    ds = api('/dataset/create', dict(
        name=name, type=dtype,
        description='Ontime 原始提包导入（自动生成，无 AI 预标注）'))
    return ds, True


def list_roots(dataset_id):
    return api('/data/findByPage?' + urlencode(
        dict(datasetId=dataset_id, pageNo=1, pageSize=500)))['list']


def collect_frames(dataset_id):
    frames = []
    for root in list_roots(dataset_id):
        if root.get('type') == 'SCENE' or root.get('itemType') == 'SCENE':
            kids = api('/data/findByPage?' + urlencode(
                dict(datasetId=dataset_id, parentId=root['id'], pageNo=1, pageSize=500)))['list']
            for k in kids:
                k['_scene'] = root.get('name')
            frames.extend(kids)
        else:
            frames.append(root)
    return frames


def upload_zip(zip_path, dataset_id):
    package = Path(zip_path)
    size = package.stat().st_size
    if size > 512 * 1024 * 1024:
        raise RuntimeError('单包超过改造入口 512 MiB 上限：%s' % package.name)
    signed = api('/data/generatePresignedUrl?' + urlencode(
        dict(datasetId=dataset_id, fileName=package.name)))
    print('  上传 %.1f MB …' % (size / 1048576.0))
    t0 = time.time()
    with package.open('rb') as stream:
        req = Request(signed['presignedUrl'], data=stream, method='PUT',
                      headers={'Content-Length': str(size), 'Content-Type': 'application/zip'})
        with HTTP.open(req, timeout=1800) as resp:
            resp.read()
    print('  上传完成 %.1fs，呼叫改造入口' % (time.time() - t0))
    serial = api('/data/upload', dict(datasetId=dataset_id, source='LOCAL',
                                      dataFormat='XTREME1', fileUrl=signed['accessUrl']))
    return serial


def wait_parse(serial, timeout_s=1800):
    last = None
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        item = api('/data/findUploadRecordBySerialNumbers?' +
                   urlencode(dict(serialNumbers=serial)), timeout=60)[0]
        status = item.get('status')
        if status != last:
            print('  解析: %s (%s/%s)' % (status, item.get('parsedDataNum'), item.get('totalDataNum')))
            last = status
        if status == 'FAILED' or item.get('errorMessage'):
            raise RuntimeError('导入失败: %s' % item.get('errorMessage'))
        if status == 'PARSE_COMPLETED':
            return item
        time.sleep(2)
    raise RuntimeError('解析超时，serial=%s' % serial)


def import_zip(zip_path, dataset_name, dtype='LIDAR_BASIC', reuse=True):
    """返回 {datasetId, datasetName, created, frames, scenes, serials}"""
    print('[Xtreme1] 目标数据集: %s (%s)' % (dataset_name, dtype))
    ds, created = ensure_dataset(dataset_name, dtype)
    dataset_id = ds['id']
    print('  数据集 id=%s%s' % (dataset_id, '（新建）' if created else '（已存在，复用）'))

    before = collect_frames(dataset_id)
    serial = upload_zip(zip_path, dataset_id)
    print('  导入任务 serial=%s' % serial)
    record = wait_parse(serial)

    frames = collect_frames(dataset_id)
    scenes = sorted({f.get('_scene') for f in frames if f.get('_scene')})
    added = len(frames) - len(before)
    print('  解析完成：新增 %d 帧，当前共 %d 帧，场景 %d 个' % (added, len(frames), len(scenes)))
    return {'datasetId': dataset_id, 'datasetName': dataset_name, 'created': created,
            'before': len(before), 'frames': len(frames), 'added': added,
            'scenes': scenes, 'serial': serial, 'record': record}


def main():
    global TOKEN
    ap = argparse.ArgumentParser()
    ap.add_argument('zips', nargs='+')
    ap.add_argument('--name', required=True, help='数据集名称')
    ap.add_argument('--type', default='LIDAR_BASIC',
                    choices=('LIDAR_BASIC', 'LIDAR_FUSION', 'IMAGE'))
    args = ap.parse_args()
    login()
    for z in args.zips:
        result = import_zip(z, args.name, args.type)
        print(json.dumps({k: result[k] for k in ('datasetId', 'frames', 'added', 'scenes', 'serial')},
                         ensure_ascii=False))
    return 0


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    sys.exit(main())

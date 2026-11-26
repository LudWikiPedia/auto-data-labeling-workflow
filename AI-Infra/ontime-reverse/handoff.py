# -*- coding: utf-8 -*-
"""本机交接服务：浏览器扩展只给编号，取数/解密/打包/导入全部由本机完成。

为什么要它：
    portal-link-helper 扩展的设计前提是"浏览器里会出现一个下载完成的 ZIP/PCD"。
    但甲方平台根本不产生浏览器下载——点云是页面用 XHR 从腾讯云 COS 取的加密块，
    在内存里解密渲染。扩展自带的诊断计数（editor-signal.js）就写着：
    其他站点 PCD 在涨、同站 PCD 恒为 0。所以扩展永远等不到文件。

    本服务把扩展的"等文件"改成"给编号"：
        扩展 POST /v1/handoff {packetId?, recordId?, datasetId?, frames?}
        本机解析 → 取清单 → 直连 COS 下载 → 用 rsa_private.pem 解密
        → 打包（≤512 MiB 分卷）→ 导入本机 Xtreme1 → 返回数据集与预览地址

鉴权：复用 bridge 的配对码（%LOCALAPPDATA%\\SGM-Xtreme1-Bridge\\pairing.key），
      扩展只需配对一次，两个服务共用同一个 token。

    python handoff.py                 # 默认 127.0.0.1:18768
    python handoff.py --port 18768 --no-auth
"""
import argparse
import json
import os
import re
import sys
import threading
import time
import traceback
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import ontime                       # noqa: E402
import pack_for_xtreme1 as packer   # noqa: E402
import xtreme1_import as x1         # noqa: E402

XTREME1 = os.environ.get('XTREME1_BASE', 'http://127.0.0.1:18090')
JOBS = {}
LOCK = threading.Lock()
TOKEN = ''
EXT_ORIGIN_PREFIX = 'chrome-extension://'
DIGITS = re.compile(r'\d{1,20}')


def pairing_token():
    env = os.environ.get('HANDOFF_TOKEN')
    if env:
        return env.strip()
    key = Path(os.environ.get('LOCALAPPDATA') or Path.home()) / 'SGM-Xtreme1-Bridge' / 'pairing.key'
    if key.exists():
        return key.read_text(encoding='ascii').strip()
    return ''


# ------------------------------------------------------------------ 解析编号
def resolve(packet_id=None, record_id=None, dataset_id=None):
    """把扩展给的任意编号补全成 (datasetId, recordId)。"""
    if dataset_id:
        rid = record_id or ontime.record_of_dataset(dataset_id)
        return int(dataset_id), rid
    if record_id:
        frames = ontime.frames_of_record(record_id)
        if not frames:
            raise ValueError('题包 %s 里没有帧（空包）' % record_id)
        return int(frames[0]['datasetId']), int(record_id)
    if packet_id:
        for proj in ontime.api('/annotationV2/project/findByUserCustom',
                               {'status': 'PROGRESS'}) or []:
            for batch in ontime.api('/annotationV2/project/batch/findByProjectId/%s'
                                    % proj['id']) or []:
                rows = ontime.api('/annotationV2/packet/batchQueryAcceptTasksAndPackets',
                                  method='POST',
                                  body={'batchIds': [batch['id']], 'projectId': proj['id'],
                                        'pageNo': 1, 'pageSize': 5000}) or []
                hit = next((r for r in rows if str(r.get('packetId')) == str(packet_id)), None)
                if hit and hit.get('datasetIds'):
                    ds = int(hit['datasetIds'][0])
                    return ds, ontime.record_of_dataset(ds)
        raise ValueError('没找到题包 %s 对应的数据集（可能不在当前账号可见范围）' % packet_id)
    raise ValueError('需要 packetId / recordId / datasetId 之一')


# ------------------------------------------------------------------ 导入任务
def run_job(job_id, dataset_id, record_id, frames_limit, name, chunk):
    job = JOBS[job_id]

    def step(state, message, **extra):
        job.update(state=state, message=message, updated=time.time(), **extra)

    try:
        step('downloading', '正在取帧清单并下载（%d 帧）' % (frames_limit or 0))
        ns = argparse.Namespace(dataset=dataset_id, record=record_id,
                                frames=frames_limit, workers=8,
                                out=os.path.join(str(HERE), 'raw'))
        t0 = time.time()
        if ontime.cmd_fetch(ns) != 0:
            raise RuntimeError('取包失败，见本机控制台输出')
        label = 'record_%s' % record_id
        root = os.path.join(str(HERE), 'raw', label)
        step('packing', '下载完成，正在打包并预验', seconds=round(time.time() - t0, 1))

        all_frames = sorted({os.path.splitext(fn)[0]
                             for _n, p in packer.frame_dirs(root)
                             for fn in os.listdir(os.path.join(p, 'pointCloud'))
                             if fn.lower().endswith('.pcd')})
        # --frames 只限制了下载：磁盘上可能还留着上次整包下载的帧。
        # 这里按"本次请求的前 N 帧"再裁一次，保证打包范围与请求一致。
        if frames_limit:
            wanted = [str(f.get('dataName') or '') for f in
                      ontime.frames_of_record(record_id)[:frames_limit]]
            wanted = {w for w in wanted if w}
            kept = [f for f in all_frames if f in wanted]
            if kept:
                all_frames = kept
        groups = ([all_frames[i:i + chunk] for i in range(0, len(all_frames), chunk)]
                  if chunk and len(all_frames) > chunk else [all_frames])
        out_dir = os.path.join(str(HERE), 'xtreme1-import')
        os.makedirs(out_dir, exist_ok=True)
        zips = []
        for gi, group in enumerate(groups, 1):
            suffix = '' if len(groups) == 1 else '_part%d' % gi
            zp = os.path.join(out_dir, '%s_raw%s.zip' % (label, suffix))
            packer.build_raw(root, zp, group)
            chk = packer.verify_with_adapter(zp)
            if not (chk and chk.get('ok')):
                raise RuntimeError('适配器预验失败：%s' % (chk or {}).get('error'))
            zips.append(zp)

        ds_name = name or ('Ontime_%s' % dataset_id)
        step('importing', '正在导入本机 Xtreme1（%d 卷）' % len(zips))
        x1.login()
        res = None
        for zp in zips:
            res = x1.import_zip(zp, ds_name, 'LIDAR_BASIC')

        viewer = ''
        try:
            frames = x1.collect_frames(res['datasetId'])
            frames.sort(key=lambda f: f.get('name') or '')
            if frames:
                viewer = ('%s/tool/pc/?datasetId=%s&dataId=%s&type=readOnly'
                          % (XTREME1, res['datasetId'], frames[0]['id']))
        except Exception:
            pass
        step('complete', '已导入 %d 帧' % res['frames'], datasetId=res['datasetId'],
             datasetName=ds_name, frames=res['frames'], scenes=len(set(res['scenes'])),
             viewerUrl=viewer, seconds=round(time.time() - t0, 1))
    except Exception as exc:                                  # noqa: BLE001
        step('failed', str(exc)[:300])
        JOBS[job_id]['trace'] = traceback.format_exc().splitlines()[-4:]


# ------------------------------------------------------------------ HTTP
class Handler(BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'

    def log_message(self, *args):
        pass

    def _cors(self):
        origin = self.headers.get('Origin') or ''
        if origin.startswith(EXT_ORIGIN_PREFIX):
            self.send_header('Access-Control-Allow-Origin', origin)
            self.send_header('Vary', 'Origin')
            self.send_header('Access-Control-Allow-Methods', 'GET, POST, OPTIONS')
            self.send_header('Access-Control-Allow-Headers', 'Authorization, Content-Type')
            if self.headers.get('Access-Control-Request-Private-Network') == 'true':
                self.send_header('Access-Control-Allow-Private-Network', 'true')

    def send_json(self, status, payload=None):
        body = json.dumps(payload, ensure_ascii=False).encode() if payload is not None else b''
        self.send_response(status)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self._cors()
        self.end_headers()
        if body:
            self.wfile.write(body)

    def authorized(self):
        if not TOKEN:
            return True
        got = (self.headers.get('Authorization') or '').strip()
        return got == 'Bearer ' + TOKEN

    def do_OPTIONS(self):
        self.send_json(204)

    def do_GET(self):
        if self.path == '/health':
            return self.send_json(200, {'ready': True, 'xtreme1': XTREME1,
                                        'auth': bool(TOKEN)})
        m = re.fullmatch(r'/v1/jobs/([0-9a-f]{32})', self.path)
        if m:
            if not self.authorized():
                return self.send_json(403, {'message': '配对码无效'})
            with LOCK:
                job = dict(JOBS.get(m.group(1)) or {})
            if not job:
                return self.send_json(404, {'message': '没有这个任务'})
            job.pop('trace', None)
            return self.send_json(200, job)
        self.send_json(404, {'message': '没有这个接口'})

    def do_POST(self):
        if self.path != '/v1/handoff':
            return self.send_json(404, {'message': '没有这个接口'})
        if not self.authorized():
            return self.send_json(403, {'message': '配对码无效'})
        try:
            size = int(self.headers.get('Content-Length') or 0)
        except ValueError:
            size = 0
        if not 0 < size <= 4096:
            return self.send_json(400, {'message': '请求体过大或为空'})
        try:
            body = json.loads(self.rfile.read(size) or b'{}')
        except ValueError:
            return self.send_json(400, {'message': '不是合法 JSON'})

        packet_id = str(body['packetId']) if body.get('packetId') else None
        record_id = str(body['recordId']) if body.get('recordId') else None
        dataset_id = str(body['datasetId']) if body.get('datasetId') else None
        for value in (packet_id, record_id, dataset_id):
            if value is not None and not DIGITS.fullmatch(value):
                return self.send_json(400, {'message': '编号格式无效'})
        dedup = json.dumps([packet_id, record_id, dataset_id], sort_keys=True)
        with LOCK:
            for job in JOBS.values():
                if job.get('dedup') == dedup and job['state'] not in ('failed',):
                    return self.send_json(200, {'jobId': job['id'], 'state': job['state'],
                                                'message': job['message'], 'reused': True})
        try:
            ds, rid = resolve(packet_id, record_id, dataset_id)
        except Exception as exc:                              # noqa: BLE001
            return self.send_json(422, {'message': str(exc)})

        job_id = uuid.uuid4().hex
        with LOCK:
            JOBS[job_id] = {'id': job_id, 'state': 'queued', 'message': '已排队',
                            'datasetId': ds, 'recordId': rid, 'dedup': dedup,
                            'created': time.time()}
        threading.Thread(target=run_job, daemon=True,
                         args=(job_id, ds, rid, int(body.get('frames') or 0),
                               body.get('name'), int(body.get('chunk') or 10))).start()
        return self.send_json(202, {'jobId': job_id, 'datasetId': ds, 'recordId': rid,
                                    'state': 'queued'})


def main():
    global TOKEN
    ap = argparse.ArgumentParser()
    ap.add_argument('--port', type=int, default=18768)
    ap.add_argument('--token', default=None)
    ap.add_argument('--no-auth', action='store_true')
    args = ap.parse_args()
    TOKEN = '' if args.no_auth else (args.token or pairing_token())
    print('交接服务: http://127.0.0.1:%d' % args.port)
    print('  Xtreme1 : %s' % XTREME1)
    print('  鉴权    : %s' % ('已开启（复用 bridge 配对码）' if TOKEN else '关闭'))
    ThreadingHTTPServer(('127.0.0.1', args.port), Handler).serve_forever()


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    main()

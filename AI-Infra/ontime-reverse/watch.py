# -*- coding: utf-8 -*-
"""自动流水线：VPN 连上、能读任务大厅时，把已分配的题包自动送进 Xtreme1。

设计要点
    发现   taskHallRunning（annotate）→ 只取 assignee 是自己的行
    去重   本地 SQLite 台账（watch-state.db），按 datasetId/recordId 记状态
    并发   下载+解密+打包 并行（--parallel），导入串行
           —— Xtreme1 的适配入口用一把全局锁，同一时刻只能有一个导入；
              所以并发放在"搬数据"这一段，导入排队，这是服务端决定的，不是我们偷懒
    对应   默认 fusion 模式：lidar_point_cloud_0/ + camera_image_0..3/ + camera_config/
           每帧四个方向与点云按同名配对，进 Xtreme1 后可做 2D-3D 联动
    磁盘   开始前检查剩余空间；成功后可按 --keep-raw 决定是否保留原始帧

用法
    python watch.py --once --dry-run           # 只看会处理什么
    python watch.py --once                     # 跑一轮
    python watch.py --interval 120             # 常驻，每 2 分钟扫一次
    python watch.py --once --limit 3 --parallel 3
"""
import argparse
import concurrent.futures as futures
import json
import os
import sqlite3
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import ontime                        # noqa: E402
import pack_for_xtreme1 as packer    # noqa: E402
import xtreme1_import as x1          # noqa: E402

DB_PATH = os.path.join(HERE, 'watch-state.db')
IMPORT_LOCK = threading.Lock()       # Xtreme1 侧一把锁，导入必须串行
PRINT_LOCK = threading.Lock()
MIN_FREE = 20 * 1024 ** 3            # 低于 20 GB 就不再启动新任务


def log(*parts):
    with PRINT_LOCK:
        print(time.strftime('[%H:%M:%S] '), *parts, flush=True)


# ------------------------------------------------------------------ 台账
def ledger():
    db = sqlite3.connect(DB_PATH, check_same_thread=False)
    db.execute('''create table if not exists jobs(
        key text primary key, dataset_id integer, record_id integer, name text,
        state text, frames integer, dataset_name text, error text, updated real)''')
    db.commit()
    return db


def known(db, key):
    row = db.execute('select state from jobs where key=?', (key,)).fetchone()
    return row[0] if row else None


def mark(db, key, **fields):
    fields['updated'] = time.time()
    row = db.execute('select key from jobs where key=?', (key,)).fetchone()
    with db:
        if row:
            sets = ','.join('%s=?' % k for k in fields)
            db.execute('update jobs set %s where key=?' % sets,
                       list(fields.values()) + [key])
        else:
            fields['key'] = key
            cols = ','.join(fields)
            db.execute('insert into jobs(%s) values(%s)'
                       % (cols, ','.join('?' * len(fields))), list(fields.values()))


# ------------------------------------------------------------------ 发现
def discover(projects, me):
    """返回 [{datasetId, recordId, name, batchName, claimTime}]，只取分配给我的。"""
    found = {}
    for pid in projects:
        page = 1
        while True:
            body = {'assignType': 'ALL', 'pageNo': page, 'pageSize': 100,
                    'activityId': 'annotate', 'projectId': pid,
                    'activityTimeRemaining': None}
            data = ontime.api('/annotationV2/newflow/taskHallRunning',
                              method='POST', body=body) or {}
            rows = data.get('list') or []
            for row in rows:
                if me and row.get('assigneeId') not in (None, me):
                    continue
                ds = row.get('datasetId')
                if not ds:
                    continue
                rid = row.get('dataAnnotationRecordId')
                if not rid:
                    try:
                        rid = ontime.record_of_dataset(ds)
                    except Exception:                       # noqa: BLE001
                        continue
                found[ds] = {'datasetId': int(ds), 'recordId': int(rid),
                             'batchId': row.get('batchId'),
                             'batchName': row.get('batchName') or '',
                             'claimTime': row.get('claimTime') or ''}
            if len(rows) < 100:
                break
            page += 1
    return list(found.values())


# ------------------------------------------------------------------ 单包处理
def prepare(item, mode, chunk):
    """下载 + 解密 + 打包；返回 zip 列表。这一段可以并行。"""
    ds, rid = item['datasetId'], item['recordId']
    label = 'record_%s' % rid
    root = os.path.join(HERE, 'raw', label)
    ns = argparse.Namespace(dataset=ds, record=rid, frames=0, workers=8,
                            out=os.path.join(HERE, 'raw'))
    t0 = time.time()
    if ontime.cmd_fetch(ns) != 0:
        raise RuntimeError('取包失败')
    frames = sorted({os.path.splitext(fn)[0]
                     for _n, p in packer.frame_dirs(root)
                     for fn in os.listdir(os.path.join(p, 'pointCloud'))
                     if fn.lower().endswith('.pcd')})
    if not frames:
        raise RuntimeError('没有解出任何帧')
    out_dir = os.path.join(HERE, 'xtreme1-import')
    os.makedirs(out_dir, exist_ok=True)
    if mode == 'fusion':
        # 官方 Fusion 格式：一包到底，不分卷（单包上限受 nginx/适配器影响，这里按 512 MiB 切）
        zips = []
        groups = ([frames[i:i + chunk] for i in range(0, len(frames), chunk)]
                  if len(frames) > chunk else [frames])
        for gi, group in enumerate(groups, 1):
            suffix = '' if len(groups) == 1 else '_part%d' % gi
            zp = os.path.join(out_dir, '%s_fusion%s.zip' % (label, suffix))
            _build_fusion_subset(root, zp, group)
            zips.append(zp)
    else:
        zips = []
        groups = ([frames[i:i + chunk] for i in range(0, len(frames), chunk)]
                  if len(frames) > chunk else [frames])
        for gi, group in enumerate(groups, 1):
            suffix = '' if len(groups) == 1 else '_part%d' % gi
            zp = os.path.join(out_dir, '%s_raw%s.zip' % (label, suffix))
            packer.build_raw(root, zp, group)
            chk = packer.verify_with_adapter(zp)
            if not (chk and chk.get('ok')):
                raise RuntimeError('适配器预验失败：%s' % (chk or {}).get('error'))
            zips.append(zp)
    return {'zips': zips, 'frames': len(frames), 'seconds': round(time.time() - t0, 1)}


def _build_fusion_subset(root, out_zip, frames):
    import zipfile
    keep = set(frames)
    with zipfile.ZipFile(out_zip, 'w', zipfile.ZIP_STORED, allowZip64=True) as zf:
        for name, path in packer.frame_dirs(root):
            if name not in keep:
                continue
            pc = os.path.join(path, 'pointCloud')
            for fn in os.listdir(pc):
                if fn.lower().endswith('.pcd'):
                    zf.write(os.path.join(pc, fn), 'lidar_point_cloud_0/%s' % fn)
            cfg = os.path.join(path, 'cameraConfig')
            if os.path.isdir(cfg):
                for fn in os.listdir(cfg):
                    if fn.lower().endswith('.json'):
                        zf.write(os.path.join(cfg, fn), 'camera_config/%s' % fn)
            import re as _re
            for sub in sorted(os.listdir(path)):
                if not _re.fullmatch(r'image\d+', sub):
                    continue
                d = os.path.join(path, sub)
                for fn in os.listdir(d):
                    if fn.lower().endswith(('.png', '.jpg', '.jpeg')):
                        zf.write(os.path.join(d, fn), 'camera_image_%s/%s' % (sub[5:], fn))


def import_zips(zips, name, mode):
    """串行导入（Xtreme1 适配入口一次只允许一个）。"""
    dtype = 'LIDAR_FUSION' if mode == 'fusion' else 'LIDAR_BASIC'
    with IMPORT_LOCK:
        x1.login()
        res = None
        for zp in zips:
            res = x1.import_zip(zp, name, dtype)
    return res


# ------------------------------------------------------------------ 主循环
def run_pass(db, args, me):
    items = discover(args.projects, me)
    if args.batch:
        wanted = set(args.batch)
        items = [i for i in items if i.get('batchId') in wanted]
    if args.dataset:
        wanted = set(args.dataset)
        items = [i for i in items if i['datasetId'] in wanted]
    if args.limit:
        items = items[:args.limit]
    todo = [i for i in items if known(db, 'ds%d' % i['datasetId']) != 'complete']
    skipped = len(items) - len(todo)
    log('发现 %d 个已分配题包，%d 个待处理，%d 个已导入过'
        % (len(items), len(todo), skipped))
    if args.dry_run:
        batches = {}
        for i in todo:
            batches[i.get('batchId')] = batches.get(i.get('batchId'), 0) + 1
        for i in todo[:args.limit or 20]:
            log('  计划: dataset=%s record=%s 批次=%s %s'
                % (i['datasetId'], i['recordId'], i.get('batchId'), i['batchName']))
        if len(todo) > (args.limit or 20):
            log('  ... 另有 %d 个未列出（--limit 可调整显示条数）' % (len(todo) - (args.limit or 20)))
        log('  按批次分布: %s' % batches)
        return 0
    if not args.limit and len(todo) > 20 and not args.allow_all and not args.interval:
        log('待处理 %d 个，超过安全阈值 20。请用 --limit N 限定数量，'
            '或用 --batch 指定批次，或加 --allow-all 明确表示全量。' % len(todo))
        log('本次未下载任何数据。')
        return 3
    if not todo:
        return 0

    ok = fail = 0
    with futures.ThreadPoolExecutor(max_workers=max(1, args.parallel)) as pool:
        jobs = {}
        for item in todo:
            if args.check_disk:
                import shutil
                if shutil.disk_usage('D:/').free < MIN_FREE:
                    log('磁盘不足 20 GB，暂停提交新任务')
                    break
            key = 'ds%d' % item['datasetId']
            mark(db, key, dataset_id=item['datasetId'], record_id=item['recordId'],
                 state='queued', name=item['batchName'])
            jobs[pool.submit(prepare, item, args.mode, args.chunk)] = item
        for fut in futures.as_completed(jobs):
            item = jobs[fut]
            key = 'ds%d' % item['datasetId']
            try:
                prep = fut.result()
                log('打包完成 dataset=%s %d 帧 %.1f 秒，排队导入'
                    % (item['datasetId'], prep['frames'], prep['seconds']))
                name = '%s_%s' % ('Fusion' if args.mode == 'fusion' else 'Ontime',
                                  item['datasetId'])
                res = import_zips(prep['zips'], name, args.mode)
                mark(db, key, state='complete', frames=res['frames'],
                     dataset_name=name, error=None)
                ok += 1
                log('✔ 导入完成 dataset=%s → 数据集「%s」%d 帧'
                    % (item['datasetId'], name, res['frames']))
                if not args.keep_raw:
                    import shutil
                    shutil.rmtree(os.path.join(HERE, 'raw', 'record_%s' % item['recordId']),
                                  ignore_errors=True)
                    for zp in prep['zips']:
                        try:
                            os.remove(zp)
                        except OSError:
                            pass
            except Exception as exc:                        # noqa: BLE001
                fail += 1
                mark(db, key, state='failed', error=str(exc)[:300])
                log('✖ 失败 dataset=%s: %s' % (item['datasetId'], str(exc)[:160]))
    log('本轮：成功 %d，失败 %d' % (ok, fail))
    return 0 if fail == 0 else 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--projects', type=int, nargs='*', default=None,
                    help='项目 id 列表，默认取当前账号可见的全部项目')
    ap.add_argument('--mode', choices=('fusion', 'basic'), default='fusion')
    ap.add_argument('--parallel', type=int, default=3,
                    help='并行下载的包数（导入始终串行）')
    ap.add_argument('--chunk', type=int, default=10, help='每卷帧数（basic 模式分卷用）')
    ap.add_argument('--interval', type=int, default=0, help='常驻轮询间隔秒；0=只跑一轮')
    ap.add_argument('--limit', type=int, default=0)
    ap.add_argument('--batch', type=int, nargs='*', default=None,
                    help='只处理指定批次 id')
    ap.add_argument('--allow-all', action='store_true',
                    help='待处理超过 20 个时也允许全量执行')
    ap.add_argument('--dataset', type=int, nargs='*', default=None,
                    help='只处理指定数据集 id')
    ap.add_argument('--once', action='store_true')
    ap.add_argument('--dry-run', action='store_true')
    ap.add_argument('--keep-raw', action='store_true', help='导入后保留原始帧目录')
    ap.add_argument('--check-disk', action='store_true', default=True)
    args = ap.parse_args()

    pre = ontime.probe()
    if pre['state'] != 'ok':
        log('平台不可达（%s）' % pre['state'])
        log(pre['hint'])
        log('本次未做任何下载或导入。')
        return 2

    me = (ontime.auth() or {}).get('userId')
    if not args.projects:
        args.projects = [p['id'] for p in
                         ontime.api('/annotationV2/project/findByUserCustom',
                                    {'status': 'PROGRESS'}) or []]
    log('账号 %s，项目 %s，模式 %s，并发 %d'
        % (me, args.projects, args.mode, args.parallel))
    db = ledger()
    while True:
        code = run_pass(db, args, me)
        if args.once or not args.interval:
            return code
        time.sleep(args.interval)


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    sys.exit(main())

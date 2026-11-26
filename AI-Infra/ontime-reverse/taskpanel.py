# -*- coding: utf-8 -*-
"""任务大厅 → Xtreme1 导入流程。

接口来自 REA 对 /#/task-panel/task-panel-list 页面的实测抓包：
    GET  /annotationV2/project/findByUserCustom?status=PROGRESS
    GET  /annotationV2/project/batch/findByProjectId/{projectId}
    GET  /annotationV2/newflow/queryActivityList?projectId={projectId}
    POST /annotationV2/newflow/taskHallRunning          <- 任务列表本体
    GET  /annotationV2/newflow/canClaimMoreTask/{projectId}?activityId=

taskHallRunning 的行里直接带 datasetId 和 dataAnnotationRecordId，
所以不需要再用 fetchRecordIdByDatasetId 反查。

用法：
    python taskpanel.py list --project 60                 # 看任务清单
    python taskpanel.py list --project 60 --activity annotate --limit 20
    python taskpanel.py pull --project 60 --limit 1       # 取一个包并导入 Xtreme1
    python taskpanel.py pull --project 60 --limit 3 --dry-run
"""
import argparse
import argparse as _ap
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import ontime                    # noqa: E402  取数/解密/登录态

HERE = os.path.dirname(os.path.abspath(__file__))


def projects(status='PROGRESS'):
    return ontime.api('/annotationV2/project/findByUserCustom',
                      {'status': status}) or []


def batches(project_id):
    return ontime.api('/annotationV2/project/batch/findByProjectId/%s' % project_id) or []


def activities(project_id):
    return ontime.api('/annotationV2/newflow/queryActivityList',
                      {'projectId': project_id}) or []


def can_claim(project_id, activity_id='annotate'):
    return ontime.api('/annotationV2/newflow/canClaimMoreTask/%s' % project_id,
                      {'activityId': activity_id})


def task_rows(project_id, activity_id='annotate', assign_type='ALL',
              page_size=100, limit=0, batch_id=None):
    """分页拉取任务大厅列表。"""
    rows = []
    page = 1
    while True:
        body = {'assignType': assign_type, 'pageNo': page, 'pageSize': page_size,
                'activityId': activity_id, 'projectId': project_id,
                'activityTimeRemaining': None}
        data = ontime.api('/annotationV2/newflow/taskHallRunning', method='POST', body=body) or {}
        chunk = data.get('list') or []
        total = data.get('total') or 0
        if batch_id:
            chunk = [r for r in chunk if r.get('batchId') == batch_id]
            total = len(chunk) if len(chunk) < page_size else total
        rows.extend(chunk)
        if limit and len(rows) >= limit:
            return rows[:limit]
        if len(chunk) < page_size or len(rows) >= total:
            return rows
        page += 1


def cmd_list(args):
    plist = projects()
    if args.project:
        plist = [p for p in plist if p['id'] == args.project]
    if not plist:
        print('没有可见项目')
        return 1

    for proj in plist:
        pid = proj['id']
        bl = {b['id']: b['name'] for b in batches(pid)}
        acts = activities(pid)
        print('\n项目 %s《%s》  类型=%s  批次 %d  活动 %s'
              % (pid, proj['name'], proj.get('annotationType'), len(bl), acts))
        rows = task_rows(pid, args.activity, args.assign, limit=args.limit,
                         batch_id=args.batch)
        if not rows:
            print('  （当前活动下没有任务）')
            continue
        print('  %-9s %-11s %-9s %-14s %-22s %s'
              % ('datasetId', 'recordId', 'batchId', 'batch', '领取时间', '领取人'))
        for r in rows:
            print('  %-9s %-11s %-9s %-14s %-22s %s'
                  % (r.get('datasetId'), r.get('dataAnnotationRecordId'),
                     r.get('batchId'), (r.get('batchName') or '')[:14],
                     r.get('claimTime') or '-', r.get('assignee') or '-'))
        print('  共 %d 行（pageSize=%d 内）' % (len(rows), args.limit or 100))
    return 0


def cmd_pull(args):
    plist = [p for p in projects() if p['id'] == args.project]
    if not plist:
        print('项目 %s 不可见' % args.project)
        return 1
    proj = plist[0]
    rows = task_rows(args.project, args.activity, args.assign,
                     limit=args.limit, batch_id=args.batch)
    if args.dataset:
        rows = [r for r in rows if r.get('datasetId') == args.dataset] or \
               [{'datasetId': args.dataset, 'batchName': 'manual'}]
    if not rows:
        print('没有可处理的任务')
        return 1

    print('项目《%s》：准备处理 %d 个任务（活动=%s）'
          % (proj['name'], len(rows), args.activity))
    results = []
    for i, row in enumerate(rows, 1):
        dataset_id = row.get('datasetId')
        record_id = row.get('dataAnnotationRecordId')
        if not record_id:
            # 未领取的任务行不带 recordId，用数据集反查（只读）
            record_id = ontime.record_of_dataset(dataset_id)
        name = args.name or ('Ontime_%s_%s' % (dataset_id, (row.get('batchName') or '').strip()))
        name = name[:60]
        print('\n' + '-' * 70)
        print('[%d/%d] dataset=%s record=%s batch=%s'
              % (i, len(rows), dataset_id, record_id, row.get('batchName')))
        if args.dry_run:
            print('  dry-run：将执行 fetch → pack(--chunk %d) → import「%s」' % (args.chunk, name))
            results.append({'dataset': dataset_id, 'record': record_id, 'status': 'dry-run'})
            continue
        t0 = time.time()
        try:
            ns = _ap.Namespace(dataset=dataset_id, record=record_id, frames=args.frames,
                               workers=args.workers, out=os.path.join(HERE, 'raw'))
            if ontime.cmd_fetch(ns) != 0:
                raise RuntimeError('取包失败')
            label = 'record_%s' % record_id
            root = os.path.join(HERE, 'raw', label)
            import pack_for_xtreme1 as packer
            frames = sorted({os.path.splitext(fn)[0]
                             for _n, p in packer.frame_dirs(root)
                             for fn in os.listdir(os.path.join(p, 'pointCloud'))
                             if fn.lower().endswith('.pcd')})
            groups = ([frames[i2:i2 + args.chunk] for i2 in range(0, len(frames), args.chunk)]
                      if args.chunk and len(frames) > args.chunk else [frames])
            out_dir = os.path.join(HERE, 'xtreme1-import')
            os.makedirs(out_dir, exist_ok=True)
            zips = []
            for gi, group in enumerate(groups, 1):
                suffix = '' if len(groups) == 1 else '_part%d' % gi
                z = os.path.join(out_dir, '%s_raw%s.zip' % (label, suffix))
                packer.build_raw(root, z, group)
                chk = packer.verify_with_adapter(z)
                if not (chk and chk.get('ok')):
                    raise RuntimeError('适配器校验失败：%s' % (chk or {}).get('error'))
                zips.append(z)
            import xtreme1_import as x1
            import verify_import
            x1.login()
            res = None
            for z in zips:
                res = x1.import_zip(z, name, args.type)
            results.append({'dataset': dataset_id, 'record': record_id, 'name': name,
                            'frames': res['frames'], 'scenes': len(set(res['scenes'])),
                            'seconds': round(time.time() - t0, 1), 'status': 'ok'})
            print('  ✔ 导入完成：%d 帧 / %d 场景 / %.0f 秒'
                  % (res['frames'], len(set(res['scenes'])), time.time() - t0))
        except Exception as exc:                              # noqa: BLE001
            results.append({'dataset': dataset_id, 'record': record_id, 'name': name,
                            'status': 'failed', 'error': str(exc)[:200],
                            'seconds': round(time.time() - t0, 1)})
            print('  ✖ 失败：%s' % exc)

    out = os.path.join(HERE, 'xtreme1-import', 'taskpanel_pull_%d.json' % int(time.time()))
    with open(out, 'w', encoding='utf-8') as fh:
        json.dump({'project': args.project, 'activity': args.activity,
                   'results': results}, fh, ensure_ascii=False, indent=1)
    ok = sum(1 for r in results if r['status'] in ('ok', 'dry-run'))
    print('\n汇总：%d/%d 成功' % (ok, len(results)))
    print('明细 -> %s' % out)
    return 0 if ok == len(results) else 1


def main():
    ap = argparse.ArgumentParser(description='任务大厅 → Xtreme1 导入流程')
    sub = ap.add_subparsers(dest='cmd', required=True)

    l = sub.add_parser('list', help='列出任务大厅的数据包')
    l.add_argument('--project', type=int)
    l.add_argument('--batch', type=int)
    l.add_argument('--activity', default='annotate')
    l.add_argument('--assign', default='ALL')
    l.add_argument('--limit', type=int, default=20)
    l.set_defaults(func=cmd_list)

    p = sub.add_parser('pull', help='下载并导入 Xtreme1')
    p.add_argument('--project', type=int, required=True)
    p.add_argument('--batch', type=int)
    p.add_argument('--activity', default='annotate')
    p.add_argument('--assign', default='ALL')
    p.add_argument('--limit', type=int, default=1)
    p.add_argument('--dataset', type=int, help='只处理指定数据集，跳过列表筛选')
    p.add_argument('--chunk', type=int, default=10)
    p.add_argument('--frames', type=int, default=0)
    p.add_argument('--workers', type=int, default=8)
    p.add_argument('--name')
    p.add_argument('--type', default='LIDAR_BASIC')
    p.add_argument('--dry-run', action='store_true')
    p.set_defaults(func=cmd_pull)

    args = ap.parse_args()
    return args.func(args)


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    sys.exit(main())

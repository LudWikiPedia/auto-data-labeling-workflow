# -*- coding: utf-8 -*-
"""只读盘点：项目 → 批次 → 数据包 → 数据集 → 帧数 / 估算容量。

只发查询请求：findByUserCustom、project/batch/findByProjectId、
packet/batchQueryAcceptTasksAndPackets、data/fetchRecordIdByDatasetId、
data/findAllDataByRecordId、data/listByIds（只取首帧读文件大小）。
不下载点云、不调用任何领取/提交/状态变更接口。

    python inventory.py                    # 当前账号可见的全部项目
    python inventory.py --project 43       # 指定项目
    python inventory.py --no-size          # 只看帧数，不估算容量
"""
import argparse
import collections
import json
import os
import sys
import time
from datetime import datetime, timezone

import ontime

HERE = os.path.dirname(os.path.abspath(__file__))


def packets_of(project_id, batch_ids):
    if not batch_ids:
        return []
    rows = ontime.api('/annotationV2/packet/batchQueryAcceptTasksAndPackets',
                      method='POST',
                      body={'batchIds': batch_ids, 'projectId': project_id,
                            'pageNo': 1, 'pageSize': 5000}, retries=2)
    return rows or []


def dataset_facts(dataset_id, with_size=True):
    facts = {'datasetId': dataset_id, 'recordId': None, 'frames': 0,
             'bytesPerFrame': None, 'firstFrame': None, 'lastFrame': None, 'error': None}
    try:
        record_id = ontime.record_of_dataset(dataset_id)
        facts['recordId'] = record_id
        if not record_id:
            return facts
        frames = ontime.frames_of_record(record_id)
        facts['frames'] = len(frames)
        if not frames:
            return facts
        names = sorted(str(f.get('dataName') or '') for f in frames)
        facts['firstFrame'], facts['lastFrame'] = names[0], names[-1]
        if with_size:
            rows = ontime.api('/annotationV2/data/listByIds',
                              {'dataIds': str(frames[0]['dataId'])}, retries=2) or []
            if rows:
                total = 0
                for src in rows[0].get('content') or []:
                    for entry in src.get('files') or []:
                        f = entry.get('file') or {}
                        if f.get('binary'):
                            f = f['binary']
                        total += f.get('size') or 0
                facts['bytesPerFrame'] = total
    except Exception as exc:                                  # noqa: BLE001
        facts['error'] = str(exc)[:120]
    return facts


def human(n):
    if not n:
        return '-'
    for unit in ('B', 'KB', 'MB', 'GB', 'TB'):
        if n < 1024 or unit == 'TB':
            return '%.1f %s' % (n, unit) if unit != 'B' else '%d B' % n
        n /= 1024.0


def ts_span(first, last):
    def parse(s):
        try:
            return datetime.fromtimestamp(float(s), tz=timezone.utc)
        except Exception:
            return None
    a, b = parse(first), parse(last)
    if not a or not b:
        return '-'
    return '%s → %s UTC (%.1f 小时)' % (a.strftime('%Y-%m-%d %H:%M'),
                                       b.strftime('%H:%M'),
                                       (b - a).total_seconds() / 3600.0)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--project', type=int, default=None)
    ap.add_argument('--no-size', action='store_true')
    ap.add_argument('--out', default=os.path.join(HERE, 'inventory.json'))
    args = ap.parse_args()

    projects = ontime.api('/annotationV2/project/findByUserCustom',
                          {'pageNo': 1, 'pageSize': 200}) or []
    if args.project:
        projects = [p for p in projects if p['id'] == args.project]
    print('项目 %d 个：%s' % (len(projects), [('%s:%s' % (p['id'], p['name'])) for p in projects]))

    report = {'generatedAt': datetime.now(timezone.utc).isoformat(timespec='seconds'),
              'readOnly': True, 'projects': []}
    t0 = time.time()

    for proj in projects:
        pid = proj['id']
        batches = ontime.api('/annotationV2/project/batch/findByProjectId/%s' % pid) or []
        batch_ids = [b['id'] for b in batches]
        print('\n[项目 %s] %s  类型=%s  批次=%d'
              % (pid, proj['name'], proj.get('annotationType'), len(batches)))
        packets = packets_of(pid, batch_ids)
        print('  数据包 %d 个' % len(packets))

        entries = []
        for i, packet in enumerate(packets, 1):
            ds_ids = packet.get('datasetIds') or []
            facts = [dataset_facts(d, with_size=not args.no_size) for d in ds_ids]
            frames = sum(f['frames'] for f in facts)
            per_frame = sum(f['bytesPerFrame'] or 0 for f in facts)
            estimate = sum((f['bytesPerFrame'] or 0) * f['frames'] for f in facts)
            entry = {'packetId': packet.get('packetId'), 'packetName': packet.get('packetName'),
                     'batchId': None, 'datasets': facts, 'frames': frames,
                     'bytesPerFrame': per_frame, 'estimateBytes': estimate,
                     'status': packet.get('sendRecordStatus')}
            entries.append(entry)
            print('  [%3d/%3d] %-46s 帧=%-3d 约 %s'
                  % (i, len(packets), (packet.get('packetName') or '')[:46],
                     frames, human(estimate)), flush=True)

        # 包归属哪个批次：反查数据集信息的 batchId 太贵，用批次接口的覆盖关系标注
        for b in batches:
            try:
                rows = ontime.api('/annotationV2/packet/batchQueryAcceptTasksAndPackets',
                                  method='POST',
                                  body={'batchIds': [b['id']], 'projectId': pid,
                                        'pageNo': 1, 'pageSize': 5000}, retries=2) or []
                ids = {r.get('packetId') for r in rows}
                for e in entries:
                    if e['packetId'] in ids and not e['batchId']:
                        e['batchId'] = b['id']
            except Exception:
                pass

        report['projects'].append({
            'projectId': pid, 'name': proj.get('name'),
            'annotationType': proj.get('annotationType'),
            'batches': [{'id': b['id'], 'name': b['name']} for b in batches],
            'packets': entries,
            'totalPackets': len(entries),
            'totalFrames': sum(e['frames'] for e in entries),
            'totalEstimateBytes': sum(e['estimateBytes'] for e in entries),
            'emptyPackets': sum(1 for e in entries if not e['frames']),
        })

    with open(args.out, 'w', encoding='utf-8') as fh:
        json.dump(report, fh, ensure_ascii=False, indent=1)

    print('\n' + '=' * 70)
    for p in report['projects']:
        print('项目 %s《%s》' % (p['projectId'], p['name']))
        print('  批次 %d / 数据包 %d / 空包 %d / 帧合计 %d / 估算 %s'
              % (len(p['batches']), p['totalPackets'], p['emptyPackets'],
                 p['totalFrames'], human(p['totalEstimateBytes'])))
        by_batch = collections.Counter(e['batchId'] for e in p['packets'])
        for bid, cnt in sorted(by_batch.items(), key=lambda x: -x[1]):
            name = next((b['name'] for b in p['batches'] if b['id'] == bid), '未标注')
            sub = [e for e in p['packets'] if e['batchId'] == bid]
            print('    - 批次 %-4s %-16s 包 %-4d 帧 %-6d 约 %s'
                  % (bid, name, cnt, sum(e['frames'] for e in sub),
                     human(sum(e['estimateBytes'] for e in sub))))
    print('\n明细 -> %s   用时 %.0f 秒' % (args.out, time.time() - t0))
    return 0


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    sys.exit(main())

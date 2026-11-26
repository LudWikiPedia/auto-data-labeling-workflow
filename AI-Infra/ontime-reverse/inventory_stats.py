# -*- coding: utf-8 -*-
"""从 inventory.json 汇总数据构成，供汇报使用。"""
import collections
import json
import os
import re

HERE = os.path.dirname(os.path.abspath(__file__))
report = json.load(open(os.path.join(HERE, 'inventory.json'), encoding='utf-8'))


def human(n):
    for unit in ('B', 'KB', 'MB', 'GB', 'TB'):
        if n < 1024 or unit == 'TB':
            return '%.1f %s' % (n, unit) if unit != 'B' else '%d B' % n
        n /= 1024.0


for proj in report['projects']:
    print('=' * 74)
    print('项目 %s《%s》  类型=%s' % (proj['projectId'], proj['name'], proj['annotationType']))
    print('数据包 %d 个，帧合计 %d，估算 %s，空包 %d'
          % (proj['totalPackets'], proj['totalFrames'],
             human(proj['totalEstimateBytes']), proj['emptyPackets']))

    by_batch = collections.defaultdict(list)
    for e in proj['packets']:
        by_batch[e['batchId']].append(e)
    print('\n-- 按批次 --')
    for bid, items in sorted(by_batch.items(), key=lambda x: -len(x[1])):
        name = next((b['name'] for b in proj['batches'] if b['id'] == bid), '未标注')
        frames = sum(i['frames'] for i in items)
        size = sum(i['estimateBytes'] for i in items)
        print('  批次 %-4s %-14s 包 %-4d 帧 %-6d %s  平均 %s/包'
              % (bid, name, len(items), frames, human(size), human(size / max(1, len(items)))))

    # 命名里的数据用途标记：3D-C1UL_00004C_202607160902_O_D_xxxx
    kinds = collections.Counter()
    kind_size = collections.Counter()
    for e in proj['packets']:
        m = re.match(r'3D-[A-Za-z0-9]+_\d+[A-Z]?_\d{12}_([A-Z])_([A-Z])_', e['packetName'] or '')
        key = ('%s_%s' % m.groups()) if m else '其他'
        kinds[key] += 1
        kind_size[key] += e['estimateBytes']
    print('\n-- 按命名标记（第 3、4 段）--')
    for k, c in kinds.most_common():
        print('  %-8s 包 %-4d 帧 %-6d 约 %s' % (k, c, c * 20, human(kind_size[k])))

    # 帧率与时长
    per = collections.Counter(e['frames'] for e in proj['packets'])
    print('\n-- 每包帧数分布 --')
    for f, c in sorted(per.items()):
        print('  %2d 帧/包 : %d 个包' % (f, c))

    # 首帧大小分布
    sizes = [d['bytesPerFrame'] for e in proj['packets'] for d in e['datasets'] if d['bytesPerFrame']]
    if sizes:
        sizes.sort()
        print('\n-- 单帧大小（含点云+4 路相机）--')
        print('  最小 %s / 中位 %s / 最大 %s'
              % (human(sizes[0]), human(sizes[len(sizes) // 2]), human(sizes[-1])))

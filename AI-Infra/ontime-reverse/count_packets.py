# -*- coding: utf-8 -*-
"""快速计数：只看每个批次有多少包（不逐包取帧数），用于确认数据是否在增长。"""
import json
import time

import ontime

projects = ontime.api('/annotationV2/project/findByUserCustom', {'pageNo': 1, 'pageSize': 200}) or []
stamp = time.strftime('%Y-%m-%d %H:%M:%S')
total = 0
for proj in projects:
    pid = proj['id']
    batches = ontime.api('/annotationV2/project/batch/findByProjectId/%s' % pid) or []
    print('项目 %s《%s》 批次 %d' % (pid, proj['name'], len(batches)))
    for b in batches:
        try:
            rows = ontime.api('/annotationV2/packet/batchQueryAcceptTasksAndPackets',
                              method='POST',
                              body={'batchIds': [b['id']], 'projectId': pid,
                                    'pageNo': 1, 'pageSize': 5000}, retries=2) or []
        except Exception as exc:                              # noqa: BLE001
            print('   批次 %-4s %-14s 查询失败 %s' % (b['id'], b['name'], str(exc)[:60]))
            continue
        total += len(rows)
        print('   批次 %-4s %-14s 包 %-4d' % (b['id'], b['name'], len(rows)))
print('\n%s  合计数据包 %d' % (stamp, total))

# -*- coding: utf-8 -*-
"""只读探针：找出「按项目/批次列数据集」的接口。只发 GET/POST 查询，不改任何状态。"""
import json

import ontime

CANDIDATES = [
    ('GET', '/annotationV2/project/info/43', None),
    ('GET', '/annotationV2/project/batch/findByProjectId/43', None),
    ('GET', '/annotationV2/dataset/findByBatchId/63', None),
    ('GET', '/annotationV2/dataset/listByBatchId', {'batchId': 63}),
    ('GET', '/annotationV2/dataset/findAll', {'batchId': 63}),
    ('GET', '/annotationV2/dataset/findByProjectId', {'projectId': 43}),
    ('GET', '/annotationV2/dataset/findAllByBatchId/63', None),
    ('GET', '/annotationV2/dataset/list', {'batchId': 63, 'pageNo': 1, 'pageSize': 5}),
    ('POST', '/annotationV2/sampleTask/multiDataset/taskHall',
     {'projectId': 43, 'batchId': 63, 'pageNo': 1, 'pageSize': 5}),
    ('POST', '/annotationV2/sampleTask/multiDataset/taskHallChildren',
     {'projectId': 43, 'batchId': 63, 'pageNo': 1, 'pageSize': 5}),
    ('POST', '/annotationV2/packet/batchQueryAcceptTasksAndPackets',
     {'projectId': 43, 'pageNo': 1, 'pageSize': 5}),
    ('GET', '/annotationV2/projectLabelMatter/findAll/43', None),
]

for method, path, body in CANDIDATES:
    try:
        data = ontime.api(path, params=(body if method == 'GET' else None),
                          method=method, body=(body if method == 'POST' else None),
                          retries=1, quiet=True)
        if isinstance(data, dict):
            shape = 'dict keys=%s' % list(data)[:6]
            head = json.dumps(data, ensure_ascii=False)[:160]
        elif isinstance(data, list):
            shape = 'list len=%d' % len(data)
            head = json.dumps(data[:1], ensure_ascii=False)[:160]
        else:
            shape, head = type(data).__name__, str(data)[:120]
        print('OK      %-6s %-58s %s | %s' % (method, path, shape, head))
    except Exception as exc:                                  # noqa: BLE001
        msg = str(exc)
        tag = '403' if '403' in msg else ('404' if '404' in msg else 'ERR')
        print('%-7s %-6s %-58s %s' % (tag, method, path, msg[:110].replace('\n', ' ')))

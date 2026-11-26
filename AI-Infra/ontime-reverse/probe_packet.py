# -*- coding: utf-8 -*-
"""探 packet 系列接口的参数形态：目标是「按批次列出所有数据包」。"""
import json

import ontime

TRIES = [
    {'batchId': 63},
    {'batchId': [63]},
    {'batchIds': [63]},
    {'batchId': '63', 'projectId': 43},
    {'batchIds': [63], 'projectId': 43, 'pageNo': 1, 'pageSize': 10},
    {'batchId': 63, 'pageNo': 1, 'pageSize': 10},
]

for body in TRIES:
    try:
        data = ontime.api('/annotationV2/packet/batchQueryAcceptTasksAndPackets',
                          method='POST', body=body, retries=1, quiet=True)
        if isinstance(data, dict):
            print('OK %-58s total=%s keys=%s' % (json.dumps(body, ensure_ascii=False)[:56],
                                                 data.get('total'), list(data)[:6]))
            lst = data.get('list') or []
            if lst:
                print('   sample:', json.dumps(lst[0], ensure_ascii=False)[:400])
        else:
            print('OK %-58s list len=%s' % (json.dumps(body, ensure_ascii=False)[:56], len(data or [])))
            if data:
                print('   sample:', json.dumps(data[0], ensure_ascii=False)[:400])
    except Exception as exc:                                  # noqa: BLE001
        print('NO %-58s %s' % (json.dumps(body, ensure_ascii=False)[:56],
                               str(exc)[:120].replace('\n', ' ')))

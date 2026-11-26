# -*- coding: utf-8 -*-
"""Dictionary probe: which listing endpoints exist for this account."""
import json

import requests

BASE = 'http://9.20.7.7:8070'
auth = json.load(open('_auth.json', encoding='utf-8'))
H = {'Authorization': 'Bearer ' + auth['token'], 'User-Agent': 'Mozilla/5.0 Edg/141'}

candidates = [
    '/annotationV2/sampleTask/findByPage',
    '/annotationV2/sampleTask/list',
    '/annotationV2/sampleTask/multiDataset/findByPage',
    '/annotationV2/dataAnnotationRecord/findByPage',
    '/annotationV2/dataAnnotationRecord/list',
    '/annotationV2/dataset/findByPageAndRule',
    '/annotationV2/dataset/findByPageAndRuleV2',
    '/annotationV2/dataset/findAllByUserId',
    '/annotationV2/dataset/myDataset',
    '/annotationV2/dataset/listByProjectId',
    '/annotationV2/dataset/findByProjectId',
    '/annotationV2/project/findByPage',
    '/annotationV2/project/list',
    '/annotationV2/project/findAll',
    '/annotationV2/projectMember/findByPageAndRule',
    '/annotationV2/record/findByPage',
    '/annotationV2/record/list',
    '/annotationV2/task/findByPage',
    '/annotationV2/taskPanel/findByPage',
    '/annotationV2/newflow/findByPage',
    '/annotationV2/operation/manual/nodeList',
    '/annotationV2/data/findByPage',
    '/api/task/list',
    '/api/project/list',
    '/api/dataset/list',
]

for p in candidates:
    try:
        r = requests.get(BASE + p, headers=H, params={'pageNo': 1, 'pageSize': 5}, timeout=20)
        body = r.text[:120].replace('\n', ' ')
        mark = 'EXISTS' if r.status_code != 404 else '404   '
        print('%-6s %-52s %s  %s' % (mark, p, r.status_code, body))
    except Exception as exc:
        print('ERR    %-52s %r' % (p, exc))

# -*- coding: utf-8 -*-
"""Probe a batch of annotationV2 endpoints and record status + body head."""
import json
import sys

import requests

BASE = 'http://9.20.7.7:8070'
auth = json.load(open('_auth.json', encoding='utf-8'))
H = {'Authorization': 'Bearer ' + auth['token'],
     'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) Edg/141',
     'Accept': 'application/json'}

DATASET = '23264'
RECORD = '18969'

gets = [
    '/annotationV2/dataset/getProjectIdByDatasetId/%s' % DATASET,
    '/annotationV2/dataset/info/%s' % DATASET,
    '/annotationV2/data/findAllDataByRecordId/%s' % RECORD,
    '/annotationV2/projectLabelData/findAll/%s' % DATASET,
    '/annotationV2/projectCommentConfig/findByProjectId?projectId=43',
    '/annotationV2/projectSwitchConfig/findByProjectId?projectId=43',
    '/annotationV2/projectLabelMatter/findAll/43',
    # guesses for the task panel
    '/annotationV2/taskPanel/list',
    '/annotationV2/task/list',
    '/annotationV2/data/list',
    '/annotationV2/dataset/list',
    '/annotationV2/dataset/findByPage',
    '/annotationV2/sampleTask/list',
    '/annotationV2/newflow/list',
    '/annotationV2/journal/list',
    '/annotationV2/flow/list',
]

posts = [
    ('/annotationV2/newflow/checkDatasetStatus', {'activityId': 'annotate', 'datasetId': int(DATASET)}),
    ('/annotationV2/sampleTask/findAllSampleData', {'datasetId': int(DATASET)}),
    ('/annotationV2/data/listByIds', {'ids': [int(RECORD)]}),
]

for p in gets:
    try:
        r = requests.get(BASE + p, headers=H, timeout=30)
        print('GET  %-58s %s  %s' % (p, r.status_code, r.text[:200].replace('\n', ' ')))
    except Exception as exc:
        print('GET  %-58s ERR %r' % (p, exc))

for p, body in posts:
    try:
        r = requests.post(BASE + p, headers=H, json=body, timeout=30)
        print('POST %-58s %s  %s' % (p, r.status_code, r.text[:200].replace('\n', ' ')))
    except Exception as exc:
        print('POST %-58s ERR %r' % (p, exc))

# -*- coding: utf-8 -*-
"""Ontime annotation platform client.

Auth is a Bearer JWT lifted from the tool page's localStorage store
(`usePermissionStore-prod` -> .token). Every call is a same-origin GET/POST
against the intranet host, so the VPN route is the only prerequisite.
"""
import argparse
import json
import os
import sys

import requests

BASE = os.environ.get('ONTIME_BASE', 'http://9.20.7.7:8070')
HERE = os.path.dirname(os.path.abspath(__file__))
AUTH_FILE = os.path.join(HERE, '_auth.json')
SHOT_DIR = os.path.join(HERE, 'api-shots')


def load_auth():
    with open(AUTH_FILE, 'r', encoding='utf-8') as fh:
        return json.load(fh)


def session():
    auth = load_auth()
    s = requests.Session()
    s.headers.update({
        'Authorization': 'Bearer ' + auth['token'],
        'Accept': 'application/json, text/plain, */*',
        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
                      '(KHTML, like Gecko) Chrome/141.0.0.0 Safari/537.36 Edg/141.0.0.0',
        'Origin': BASE,
        'Referer': BASE + '/tool/pc/',
    })
    return s


def call(method, path, **kwargs):
    s = session()
    url = BASE + path
    resp = s.request(method, url, timeout=60, **kwargs)
    return resp


def dump(name, resp):
    os.makedirs(SHOT_DIR, exist_ok=True)
    out = os.path.join(SHOT_DIR, name + '.json')
    try:
        payload = resp.json()
    except ValueError:
        payload = {'_raw': resp.text[:4000]}
    with open(out, 'w', encoding='utf-8') as fh:
        json.dump({'status': resp.status_code, 'body': payload}, fh, ensure_ascii=False, indent=2)
    head = json.dumps(payload, ensure_ascii=False)[:600]
    print('[%s] %s -> %s %s' % (name, resp.request.url, resp.status_code, head))
    return payload


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('what', nargs='?', default='verify')
    ap.add_argument('arg', nargs='?')
    ap.add_argument('--dataset', default=None)
    ap.add_argument('--project', default=None)
    ap.add_argument('--p', action='append', default=[], help='extra query param k=v')
    args = ap.parse_args()

    extra = {}
    for item in args.p:
        k, _, v = item.partition('=')
        extra[k] = v

    if args.what == 'verify':
        params = {'platformId': 1}
        params.update(extra)
        dump('user_getInfo', call('GET', '/account/user/getInfo', params=params))
    elif args.what == 'dataset':
        dump('dataset_info_%s' % args.arg, call('GET', '/annotationV2/dataset/info/%s' % args.arg))
    elif args.what == 'record':
        params = {}
        if args.dataset:
            params['associateDatasetId'] = args.dataset
        if args.project:
            params['associateProjectId'] = args.project
        dump('record_%s' % args.arg,
             call('GET', '/annotationV2/data/findAllDataByRecordId/%s' % args.arg, params=params))
    else:
        print('unknown command: %s' % args.what)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())

# -*- coding: utf-8 -*-
"""补丁：doctor 在设置了 ONTIME_PROXY 时以代理路径为准，同时报出直连状态。"""
import ast
import io
import time

P = r'D:\All Projects\AI-Infra\ontime-reverse\ontime.py'
s = io.open(P, encoding='utf-8').read()

old = """def cmd_doctor(_args):
    print('平台地址: %s' % BASE)
    result = probe()
    if result['state'] == 'unreachable':
        print('  连通性: 建连失败（%s，%.2fs）' % (result['error'], result['seconds']))
        print('  -> ' + result['hint'])
        return 1
    if result['state'] == 'half_open':
        print('  连通性: TCP 已建连但无响应（%.2fs）' % result['seconds'])
        print('  -> ' + result['hint'])
        return 1
    line = result['first_line'].decode('latin-1', 'replace')
    print('  连通性: OK %s（建连 %.2fs）' % (line, result['seconds']))
"""

new = """def cmd_doctor(_args):
    print('平台地址: %s' % BASE)
    proxy = os.environ.get('ONTIME_PROXY')
    if proxy:
        print('  代理: %s（直连探测仅供参考）' % proxy)
        result = probe()
        if result['state'] != 'ok':
            print('  直连: ✖ %s（%.2fs）' % (result['state'], result['seconds']))
        try:
            r = _session().get(BASE + '/', timeout=15)
            print('  连通性: OK HTTP %s（经代理）' % r.status_code)
        except Exception as exc:                          # noqa: BLE001
            print('  连通性: 经代理失败 %r' % (exc,))
            print('  -> 检查 ONTIME_PROXY 指向的代理是否可用；或改回直连（删除该环境变量）')
            return 1
    else:
        result = probe()
        if result['state'] == 'unreachable':
            print('  连通性: 建连失败（%s，%.2fs）' % (result['error'], result['seconds']))
            print('  -> ' + result['hint'])
            return 1
        if result['state'] == 'half_open':
            print('  连通性: TCP 已建连但无响应（%.2fs）' % result['seconds'])
            print('  -> ' + result['hint'])
            return 1
        line = result['first_line'].decode('latin-1', 'replace')
        print('  连通性: OK %s（建连 %.2fs）' % (line, result['seconds']))
"""

if '直连探测仅供参考' in s:
    print('already patched')
else:
    assert s.count(old) == 1, s.count(old)
    s2 = s.replace(old, new)
    ast.parse(s2)
    for _ in range(12):
        try:
            io.open(P, 'w', encoding='utf-8', newline='\n').write(s2)
            print('patched')
            break
        except PermissionError:
            time.sleep(1)
    else:
        print('FAILED: locked')

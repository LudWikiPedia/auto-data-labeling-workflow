# -*- coding: utf-8 -*-
"""一次性补丁：把 probe() 的拦截提示写得更具体（点到"别的 VPN 抢路由"）。"""
import ast
import io
import time

P = r'D:\All Projects\AI-Infra\ontime-reverse\ontime.py'
s = io.open(P, encoding='utf-8').read()

old = """        hint = ('VPN 客户端把连接全接管了：连未开放的 9 端口也秒连，实际没转发出去。'
                '请在 VPN 客户端断开并重新连接（或重启客户端），再重跑 python ontime.py doctor'
                if intercepted else"""
new = """        hint = ('有本地程序把到 9.20.x 的连接全接管了：连未开放的 9 端口也秒连，实际没转发出去。'
                '常见原因：还有别的 VPN/代理在跑（如 iKuuu、Clash 的 TUN 模式）抢了 9.20.0.0/16 的路由。'
                '先完全退出它们，再连公司 VPN，然后跑 .\\\\诊断网络.cmd 看 [4] 是否变成 refused'
                if intercepted else"""

if '抢了 9.20.0.0/16' in s:
    print('already patched')
else:
    assert s.count(old) == 1, s.count(old)
    s2 = s.replace(old, new)
    ast.parse(s2)
    for i in range(12):
        try:
            io.open(P, 'w', encoding='utf-8', newline='\n').write(s2)
            print('patched')
            break
        except PermissionError:
            time.sleep(1)
    else:
        print('FAILED: locked')

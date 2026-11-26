# -*- coding: utf-8 -*-
"""Ontime 标注平台 → 本地 Xtreme1 数据通道（命令行工具）。

子命令
    doctor                    连通性 / token / 依赖自检
    token                     从 Edge 本地存储重新提取登录态
    projects                  列出当前账号可见的项目
    sweep --from 23260 --to 23300
                              扫描数据集区间，标出哪些包真的有原始帧
    fetch 23264               按数据集下载整包（自动解密）
    fetch --record 18969      按题包下载
    pack raw/record_18969     生成 Xtreme1 可导入的 zip

设计要点：所有平台请求都是只读的（GET 元数据 + 对象存储直链 GET），
不调用 claim / submit / markAsValid 等会改变任务状态的接口。
"""
import argparse
import base64
import concurrent.futures as futures
import hashlib
import io
import json
import os
import re
import struct
import sys
import time

import requests

HERE = os.path.dirname(os.path.abspath(__file__))
BASE = os.environ.get('ONTIME_BASE', 'http://9.20.7.7:8070')
UA = ('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) '
      'Chrome/141.0.0.0 Safari/537.36 Edg/141.0.0.0')
AUTH_FILE = os.path.join(HERE, '_auth.json')
KEY_FILE = os.path.join(HERE, 'rsa_private.pem')

# 本机 Windows 系统代理指向 VPN 客户端（127.0.0.1:12000）时会读超时；
# 内网地址直连即可，所以显式忽略系统/环境代理。
_TLS = None


def _session():
    global _TLS
    if _TLS is None:
        import threading
        _TLS = threading.local()
    sess = getattr(_TLS, 'sess', None)
    if sess is None:
        sess = requests.Session()
        sess.trust_env = False
        sess.headers.update({'User-Agent': UA})
        # ONTIME_PROXY：显式指定代理（例：公司 VPN 客户端的本地端口，或另一台机器上的 SOCKS/HTTP 代理）。
        # 设置了就只走它，不再直连；不设置则完全绕过系统代理直连内网。
        proxy = os.environ.get('ONTIME_PROXY')
        if proxy:
            sess.proxies.update({'http': proxy, 'https': proxy})
        _TLS.sess = sess
    return sess


EDGE_LD = os.path.join(os.environ.get('LOCALAPPDATA', r'C:\Users\98060\AppData\Local'),
                       'Microsoft', 'Edge', 'User Data', 'Default',
                       'Local Storage', 'leveldb')

# ---------------------------------------------------------------- leveldb 读取
_MAGIC = 0xdb4775248b80fb57


def _varint(buf, pos):
    out = 0
    shift = 0
    while True:
        b = buf[pos]
        pos += 1
        out |= (b & 0x7F) << shift
        if not b & 0x80:
            return out, pos
        shift += 7


def _block(data, off, size):
    payload = data[off:off + size]
    ctype = data[off + size] if off + size < len(data) else 0
    if ctype == 1:
        try:
            import snappy
            return snappy.decompress(payload)
        except Exception:
            return None
    return payload if ctype == 0 else None


def _entries(blk):
    if not blk or len(blk) < 4:
        return
    n = len(blk)
    restarts = struct.unpack_from('<I', blk, n - 4)[0]
    limit = n - 4 - 4 * restarts
    if limit <= 0:
        return
    pos = 0
    prev = b''
    while pos < limit:
        shared, pos = _varint(blk, pos)
        nonshared, pos = _varint(blk, pos)
        vlen, pos = _varint(blk, pos)
        key = prev[:shared] + blk[pos:pos + nonshared]
        pos += nonshared
        val = blk[pos:pos + vlen]
        pos += vlen
        prev = key
        yield key, val


def _table(path):
    data = io.open(path, 'rb').read()
    if len(data) < 48 or struct.unpack_from('<Q', data, len(data) - 8)[0] != _MAGIC:
        return
    footer = data[len(data) - 48:]
    pos = 0
    _o, pos = _varint(footer, pos)
    _s, pos = _varint(footer, pos)
    io_, pos = _varint(footer, pos)
    is_, pos = _varint(footer, pos)
    for _k, handle in _entries(_block(data, io_, is_)):
        h = 0
        off, h = _varint(handle, h)
        size, h = _varint(handle, h)
        for k, v in _entries(_block(data, off, size)):
            yield k, v


def _decode(raw):
    if not raw:
        return ''
    if raw[0] == 0:
        return raw[1:].decode('utf-16-le', 'replace')
    if raw[0] == 1:
        return raw[1:].decode('latin-1', 'replace')
    return raw.decode('utf-8', 'replace')


def extract_token():
    """从 Edge 的 Local Storage 里把 usePermissionStore-<env> 读出来。"""
    if not os.path.isdir(EDGE_LD):
        raise SystemExit('找不到 Edge 的 Local Storage 目录：%s' % EDGE_LD)
    host = BASE.split('//')[-1].rstrip('/')
    for fn in sorted(os.listdir(EDGE_LD)):
        if not fn.endswith('.ldb'):
            continue
        for k, v in _table(os.path.join(EDGE_LD, fn)):
            ks = k.decode('utf-8', 'replace')
            if host not in ks or 'usePermissionStore' not in ks:
                continue
            try:
                store = json.loads(_decode(v))
            except Exception:
                continue
            token = store.get('token')
            if not token:
                continue
            info = {
                'token': token,
                'userId': store.get('userId'),
                'storageKey': ks.split('\x01')[-1],
                'storageOrigin': BASE,
            }
            user = store.get('userInfo') or {}
            info.update({k: user.get(k) for k in
                         ('account', 'username', 'roleNames', 'teamName', 'teamId', 'lastLoginAt')})
            with open(AUTH_FILE, 'w', encoding='utf-8') as fh:
                json.dump(info, fh, ensure_ascii=False, indent=2)
            print('token 已更新 -> %s（账号 %s，角色 %s）'
                  % (AUTH_FILE, info.get('account'), info.get('roleNames')))
            return info
    raise SystemExit('没在 Edge 配置里找到 %s 的登录态，请在浏览器里重新登录该站点。' % host)


def auth():
    """登录态来源优先级：环境变量 > _auth.json > 从 Edge 本地存储提取。

    容器里没有浏览器配置，所以容器化部署时用 ONTIME_TOKEN 注入；
    ONTIME_BASE 同理，可指向别处的平台。
    """
    env_token = os.environ.get('ONTIME_TOKEN')
    if env_token:
        info = {'token': env_token.strip(), 'source': 'env'}
        for key in ('ONTIME_USER', 'ONTIME_ACCOUNT'):
            if os.environ.get(key):
                info[key.lower().replace('ontime_', '')] = os.environ[key]
        return info
    if not os.path.exists(AUTH_FILE):
        return extract_token()
    with open(AUTH_FILE, encoding='utf-8') as fh:
        return json.load(fh)


def headers():
    return {'Authorization': 'Bearer ' + auth()['token'], 'User-Agent': UA,
            'Accept': 'application/json, text/plain, */*',
            'Content-Type': 'application/json'}


def api(path, params=None, method='GET', body=None, retries=3, quiet=False):
    last = None
    for attempt in range(retries):
        try:
            r = _session().request(method, BASE + path, headers=headers(), params=params,
                                   json=body, timeout=60)
            if r.status_code == 401:
                if not quiet:
                    print('!! 登录态失效，正在重新提取 …')
                extract_token()
                continue
            r.raise_for_status()
            payload = r.json()
            if payload.get('code') not in (0, None):
                raise RuntimeError('%s %s' % (payload.get('code'), payload.get('message')))
            return payload.get('data')
        except Exception as exc:                       # noqa: BLE001
            last = exc
            time.sleep(1.0 * (attempt + 1) * (2 if _is_dropped(exc) else 1))
    hint = diagnose_hint(last)
    raise RuntimeError('%s %s 失败：%r%s' % (method, path, last,
                                            ('\n  → ' + hint) if hint else ''))


def _is_dropped(exc):
    text = repr(exc)
    return 'RemoteDisconnected' in text or 'Connection aborted' in text \
        or 'ConnectionResetError' in text


def probe(timeout=6):
    """区分三种态：建连失败 / 连上无响应 / 正常。用于 doctor 与错误提示。"""
    import socket
    host = BASE.split('//')[-1].split(':')[0]
    port = int(BASE.rsplit(':', 1)[-1]) if BASE.rsplit(':', 1)[-1].isdigit() else 80
    t0 = time.time()
    try:
        sock = socket.create_connection((host, port), timeout=timeout)
    except Exception as exc:                            # noqa: BLE001
        return {'state': 'unreachable', 'seconds': round(time.time() - t0, 2),
                'error': type(exc).__name__,
                'hint': 'VPN 未连接或路由不通：先在客户端连上 VPN，再重跑本命令'}
    connect = time.time() - t0
    try:
        sock.settimeout(timeout)
        sock.sendall(b'GET / HTTP/1.1\r\nHost: %s:%d\r\nConnection: close\r\n'
                     b'User-Agent: ontime-probe\r\n\r\n' % (host.encode(), port))
        data = sock.recv(64)
    except Exception as exc:                            # noqa: BLE001
        data = b''
        err = type(exc).__name__
    else:
        err = None
    finally:
        try:
            sock.close()
        except OSError:
            pass
    if not data:
        # 判别：连一个几乎不可能开放的端口。若同样秒连，说明是本机 VPN 客户端接管了连接。
        intercepted = False
        # 两个几乎不可能有服务的落点，各试两次；任一秒连即可判定被接管
        for probe_host, probe_port in ((host, 9), (host.rsplit('.', 1)[0] + '.254', 6553)):
            for _ in range(2):
                try:
                    side = socket.create_connection((probe_host, probe_port), timeout=1.2)
                    side.close()
                    intercepted = True
                    break
                except Exception:                       # noqa: BLE001
                    continue
            if intercepted:
                break
        hint = ('有本地程序把到 9.20.x 的连接全接管了：连未开放的 9 端口也秒连，实际没转发出去。'
                '常见原因：还有别的 VPN/代理在跑（如 iKuuu、Clash 的 TUN 模式）抢了 9.20.0.0/16 的路由。'
                '先完全退出它们，再连公司 VPN，然后跑 .\\诊断网络.cmd 看 [4] 是否变成 refused'
                if intercepted else
                'TCP 建连成功但没有数据返回：VPN 隧道可能半死（本地接受连接却不转发）。'
                '请断开重连 VPN；若公网也打不开，说明是整条出口链路的问题')
        return {'state': 'half_open', 'seconds': round(connect, 2), 'error': err,
                'intercepted': intercepted, 'hint': hint}
    return {'state': 'ok', 'seconds': round(connect, 2), 'first_line': data.split(b'\r\n')[0][:40]}


def diagnose_hint(exc):
    text = repr(exc)
    if _is_dropped(exc):
        return ('连接被对端关闭：多为 VPN 隧道不稳定或平台限速。先跑 python ontime.py doctor 确认')
    if 'timed out' in text or 'Timeout' in text:
        return '读超时：VPN 隧道可能半死，或平台正在限流。断开重连 VPN 后重试'
    if 'Connection refused' in text or 'Max retries' in text:
        return '建连失败：VPN 未连接或目标端口不可达'
    if '401' in text:
        return '登录态失效：重跑 python ontime.py token'
    return ''



# ---------------------------------------------------------------- 平台动作
def frames_of_record(record_id):
    return api('/annotationV2/data/findAllDataByRecordId/%s' % record_id) or []


def record_of_dataset(dataset_id):
    return api('/annotationV2/data/fetchRecordIdByDatasetId/%s' % dataset_id)


def manifest(data_ids):
    out = []
    for i in range(0, len(data_ids), 10):
        out.extend(api('/annotationV2/data/listByIds',
                       {'dataIds': ','.join(str(x) for x in data_ids[i:i + 10])}) or [])
    return out


def private_key():
    """解密私钥来源：环境变量 ONTIME_RSA_PEM > rsa_private.pem 文件。

    密钥不进镜像（在 .dockerignore 里），容器化时用环境变量或只读挂载注入。
    """
    from cryptography.hazmat.primitives import serialization
    pem = os.environ.get('ONTIME_RSA_PEM')
    if pem:
        return serialization.load_pem_private_key(pem.replace('\\n', '\n').encode(), password=None)
    with open(KEY_FILE, 'rb') as fh:
        return serialization.load_pem_private_key(fh.read(), password=None)


def decrypt_blob(raw, key):
    """密文格式：第 1 行 RSA(PKCS1v15) 包住的 AES 密钥，第 2 行 AES-ECB/PKCS7 数据。"""
    from cryptography.hazmat.primitives.asymmetric import padding
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
    text = raw.decode('utf-8', 'replace') if isinstance(raw, bytes) else raw
    parts = text.split('\n')
    if len(parts) < 2:
        return raw
    aes_b64 = key.decrypt(base64.b64decode(parts[0]), padding.PKCS1v15())
    try:
        aes_key = base64.b64decode(aes_b64)
        if len(aes_key) not in (16, 24, 32):
            aes_key = aes_b64
    except Exception:
        aes_key = aes_b64
    data = base64.b64decode(''.join(parts[1:]))
    dec = Cipher(algorithms.AES(aes_key), modes.ECB()).decryptor()
    plain = dec.update(data) + dec.finalize()
    pad = plain[-1]
    if 1 <= pad <= 16 and plain[-pad:] == bytes([pad]) * pad:
        plain = plain[:-pad]
    return plain


def _safe(name):
    return ''.join(c if c not in '\\/:*?"<>|' else '_' for c in str(name))


def _fetch(job, key):
    url, dst, encrypted = job
    for attempt in range(4):
        try:
            r = _session().get(url, timeout=300)
            r.raise_for_status()
            plain = decrypt_blob(r.content, key) if encrypted else r.content
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            with open(dst, 'wb') as fh:
                fh.write(plain)
            return {'path': dst, 'bytes': len(plain),
                    'sha256': hashlib.sha256(plain).hexdigest(), 'status': 'ok'}
        except Exception as exc:                        # noqa: BLE001
            if attempt == 3:
                return {'path': dst, 'status': 'failed', 'error': repr(exc)}
            time.sleep(1.5 * (attempt + 1))
    return {'path': dst, 'status': 'failed'}


# ---------------------------------------------------------------- 子命令
def cmd_doctor(_args):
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
    info = auth()
    print('  账号: %s (%s) 角色=%s' % (info.get('account'), info.get('userId'), info.get('roleNames')))
    try:
        me = api('/account/user/getInfo', {'platformId': 1})
        print('  token: 有效，权限项 %d 个' % len((me or {}).get('permissions') or []))
    except Exception as exc:
        print('  token: 失效 %r' % (exc,))
        return 1
    print('  RSA 私钥: %s' % ('已就绪' if os.path.exists(KEY_FILE) else '缺失'))
    try:
        import snappy  # noqa: F401
        print('  依赖: cryptography/snappy/requests 可用')
    except Exception:
        print('  依赖: 缺 snappy（仅影响 token 自动重取）')
    return 0


def cmd_token(_args):
    extract_token()
    return 0


def cmd_projects(_args):
    rows = api('/annotationV2/project/findByUserCustom', {'pageNo': 1, 'pageSize': 200}) or []
    print('%-6s %-8s %-14s %-28s %s' % ('id', '父项目', '类型', '名称', '状态'))
    for p in rows:
        print('%-6s %-8s %-14s %-28s %s' % (p.get('id'), p.get('parentId') or '-',
                                            p.get('annotationType'), p.get('name'), p.get('status')))
    print('\n共 %d 个项目' % len(rows))
    return 0


def cmd_sweep(args):
    print('%-7s %-30s %-13s %-7s %-7s %s' % ('数据集', '名称', '类型', '批次', '题包', '帧数'))
    found = []
    for did in range(args.start, args.end + 1):
        try:
            info = api('/annotationV2/dataset/info/%d' % did, quiet=True)
        except Exception:
            continue
        if not info:
            continue
        rid = None
        n = 0
        try:
            rid = record_of_dataset(did)
            if rid:
                n = len(frames_of_record(rid))
        except Exception:
            pass
        flag = '' if n else '   <-- 空包'
        print('%-7s %-30s %-13s %-7s %-7s %d%s'
              % (did, (info.get('name') or '')[:30], info.get('type'),
                 info.get('batchId'), rid, n, flag))
        if n:
            found.append({'datasetId': did, 'name': info.get('name'),
                          'type': info.get('type'), 'recordId': rid, 'frames': n})
    if found:
        path = os.path.join(HERE, '_sweep_result.json')
        with open(path, 'w', encoding='utf-8') as fh:
            json.dump(found, fh, ensure_ascii=False, indent=1)
        print('\n有数据的包 %d 个 -> %s' % (len(found), path))
    return 0


def cmd_fetch(args):
    if args.record:
        record_id = args.record
        label = 'record_%s' % record_id
    else:
        record_id = record_of_dataset(args.dataset)
        label = 'dataset_%s' % args.dataset
        if not record_id:
            print('数据集 %s 没有对应的题包（空包）' % args.dataset)
            return 1
    frames = frames_of_record(record_id)
    if not frames:
        print('题包 %s 里没有帧（空包）' % record_id)
        return 1
    if args.frames:
        frames = frames[:args.frames]
    root = os.path.join(args.out, label)
    print('题包 %s：%d 帧 -> %s' % (record_id, len(frames), root))

    rows = manifest([f['dataId'] for f in frames])
    key = private_key()
    jobs, index = [], {}
    for row in rows:
        fname = _safe(row.get('name') or row['id'])
        for src in row.get('content') or []:
            for entry in src.get('files') or []:
                f = entry.get('file') or {}
                if f.get('binary'):
                    f = f['binary']
                if not f.get('url'):
                    continue
                dst = os.path.join(root, fname, _safe(src.get('name')), _safe(entry.get('name')))
                jobs.append((f['url'], dst, bool(f.get('isEncrypted'))))
                index[dst] = {'frame': fname, 'dir': src.get('name'), 'size': f.get('size'),
                              'bucket': f.get('bucketName'), 'object': f.get('path')}
    total = sum((index[j[1]]['size'] or 0) for j in jobs) / 1048576.0
    print('待下载 %d 个文件，合计 %.1f MB' % (len(jobs), total))

    results, t0 = [], time.time()
    with futures.ThreadPoolExecutor(max_workers=args.workers) as pool:
        futs = [pool.submit(_fetch, j, key) for j in jobs]
        for i, fut in enumerate(futures.as_completed(futs), 1):
            res = fut.result()
            results.append(res)
            print('  [%3d/%3d] %s %6.1f MB %s'
                  % (i, len(jobs), 'ok  ' if res['status'] == 'ok' else 'FAIL',
                     res.get('bytes', 0) / 1048576.0, os.path.relpath(res['path'], root)))
    ok = [r for r in results if r['status'] == 'ok']
    print('\n完成：%d 成功 / %d 失败，%.1f MB，%d 秒'
          % (len(ok), len(results) - len(ok), sum(r['bytes'] for r in ok) / 1048576.0,
             time.time() - t0))
    for r in results:
        r.update(index.get(r['path'], {}))
    with open(os.path.join(root, '_download_manifest.json'), 'w', encoding='utf-8') as fh:
        json.dump({'recordId': record_id, 'frames': [f['dataId'] for f in frames],
                   'files': results}, fh, ensure_ascii=False, indent=1)
    return 0 if len(ok) == len(results) else 1


def cmd_pack(args):
    import make_xtreme1_pack as packer
    os.makedirs(args.out, exist_ok=True)
    return packer.build(os.path.abspath(args.record_root), os.path.abspath(args.out),
                        args.split or 10 ** 6)


def main():
    ap = argparse.ArgumentParser(description='Ontime → 本地 Xtreme1 数据通道')
    sub = ap.add_subparsers(dest='cmd', required=True)

    sub.add_parser('doctor', help='自检').set_defaults(func=cmd_doctor)
    sub.add_parser('token', help='重新提取登录态').set_defaults(func=cmd_token)
    sub.add_parser('projects', help='列出可见项目').set_defaults(func=cmd_projects)

    s = sub.add_parser('sweep', help='扫描数据集区间，标出有数据的包')
    s.add_argument('--from', dest='start', type=int, required=True)
    s.add_argument('--to', dest='end', type=int, required=True)
    s.set_defaults(func=cmd_sweep)

    f = sub.add_parser('fetch', help='下载整包')
    f.add_argument('dataset', nargs='?', type=int)
    f.add_argument('--record', type=int)
    f.add_argument('--frames', type=int, default=0)
    f.add_argument('--workers', type=int, default=8)
    f.add_argument('--out', default=os.path.join(HERE, 'raw'))
    f.set_defaults(func=cmd_fetch)

    p = sub.add_parser('pack', help='生成 Xtreme1 导入 zip')
    p.add_argument('record_root')
    p.add_argument('--out', default=os.path.join(HERE, 'xtreme1-import'))
    p.add_argument('--split', type=int, default=0)
    p.set_defaults(func=cmd_pack)

    args = ap.parse_args()
    if args.cmd == 'fetch' and not args.dataset and not args.record:
        print('fetch 需要 dataset 或 --record')
        return 2
    return args.func(args)


if __name__ == '__main__':
    sys.exit(main())

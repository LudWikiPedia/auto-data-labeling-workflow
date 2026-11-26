# -*- coding: utf-8 -*-
"""本地控制台：把「取包 → 解密 → 打包 → 导入 → 校验」做成网页按钮。

只用 Python 标准库，不依赖 DSH、不依赖任何 Web 框架：
    python panel.py            # 然后打开 http://127.0.0.1:18091

需要的外部条件由页面顶部的状态灯显示：
    VPN 可达（能访问内网标注平台）、本地 Xtreme1 在跑（Docker）。
"""
import html
import importlib
import io
import json
import os
import sys
import threading
import time
import traceback
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
PORT = int(os.environ.get('PANEL_PORT', '18091'))
ONTIME = os.environ.get('ONTIME_BASE', 'http://9.20.7.7:8070')
XTREME1 = 'http://127.0.0.1:18090'

LOG = []
LOG_LOCK = threading.Lock()
JOB = {'running': False, 'action': None, 'started': None, 'result': None}
JOB_LOCK = threading.Lock()


class Tee(io.TextIOBase):
    """同时写日志缓冲和原 stdout。"""

    def __init__(self, original):
        self.original = original

    def write(self, text):
        if not text:
            return 0
        with LOG_LOCK:
            for line in text.splitlines():
                if line.strip():
                    LOG.append({'t': time.strftime('%H:%M:%S'), 'm': line})
            del LOG[:-3000]
        try:
            self.original.write(text)
        except Exception:
            pass
        return len(text)

    def flush(self):
        try:
            self.original.flush()
        except Exception:
            pass


def probe(url, timeout=3):
    req = urllib.request.Request(url, headers={'User-Agent': 'panel/1.0'})
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(req, timeout=timeout) as resp:
            return resp.status
    except Exception as exc:                                  # noqa: BLE001
        return str(exc)[:80]


def run_action(action, params):
    """在后台线程里跑，复用已有模块的 main()。"""
    argv_map = {
        'doctor': ('ontime', ['ontime.py', 'doctor']),
        'token': ('ontime', ['ontime.py', 'token']),
        'projects': ('ontime', ['ontime.py', 'projects']),
        'inventory': ('inventory', ['inventory.py']),
        'go': ('go', ['go.py']),
        'verify': ('verify_import', ['verify_import.py']),
        'pack': ('pack_for_xtreme1', ['pack_for_xtreme1.py']),
    }
    if action not in argv_map:
        raise SystemExit('未知动作: %s' % action)
    module_name, argv = argv_map[action]

    if action == 'inventory':
        if params.get('projectId'):
            argv += ['--project', str(params['projectId'])]
    elif action == 'go':
        if params.get('datasetId'):
            argv += ['--dataset', str(params['datasetId'])]
        elif params.get('recordId'):
            argv += ['--record', str(params['recordId'])]
        else:
            raise SystemExit('需要 datasetId 或 recordId')
        if params.get('chunk'):
            argv += ['--chunk', str(params['chunk'])]
        if params.get('name'):
            argv += ['--name', params['name']]
        if params.get('skipFetch'):
            argv.append('--skip-fetch')
        if params.get('skipImport'):
            argv.append('--skip-import')
    elif action == 'verify':
        argv += ['--dataset', params.get('name', ''), '--local', params.get('local', '')]
        if params.get('all'):
            argv.append('--all')
    elif action == 'pack':
        if not params.get('local'):
            raise SystemExit('需要本地目录')
        argv += [params['local'], '--mode', 'raw', '--chunk', str(params.get('chunk') or 10)]

    module = importlib.import_module(module_name)
    old_argv = sys.argv
    sys.argv = argv
    try:
        code = module.main()
    finally:
        sys.argv = old_argv
    return code


def worker(action, params):
    global JOB
    tee = Tee(sys.__stdout__ or sys.stdout)
    stdout = sys.stdout
    with JOB_LOCK:
        JOB.update(running=True, action=action, started=time.time(), result=None)
    try:
        sys.stdout = tee
        with LOG_LOCK:
            LOG.append({'t': time.strftime('%H:%M:%S'),
                        'm': '▶ 开始：%s %s' % (action, json.dumps(params, ensure_ascii=False))})
        code = run_action(action, params)
        with LOG_LOCK:
            LOG.append({'t': time.strftime('%H:%M:%S'), 'm': '✔ 结束：退出码 %s' % code})
        with JOB_LOCK:
            JOB['result'] = {'ok': code in (0, None), 'code': code}
    except SystemExit as exc:
        with LOG_LOCK:
            LOG.append({'t': time.strftime('%H:%M:%S'), 'm': '✖ 中止：%s' % exc})
        with JOB_LOCK:
            JOB['result'] = {'ok': False, 'code': None, 'error': str(exc)}
    except Exception as exc:                                  # noqa: BLE001
        with LOG_LOCK:
            LOG.append({'t': time.strftime('%H:%M:%S'),
                        'm': '✖ 异常：%r' % (exc,)})
            for line in traceback.format_exc().splitlines()[-6:]:
                LOG.append({'t': time.strftime('%H:%M:%S'), 'm': '   ' + line})
        with JOB_LOCK:
            JOB['result'] = {'ok': False, 'error': repr(exc)}
    finally:
        sys.stdout = stdout
        with JOB_LOCK:
            JOB['running'] = False


PAGE = """<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<title>点云数据通道控制台</title>
<style>
 body{font:14px/1.6 -apple-system,"Segoe UI","Microsoft YaHei",sans-serif;margin:0;background:#f5f6f8;color:#222}
 header{background:#1f2937;color:#fff;padding:14px 22px;font-size:16px}
 .wrap{display:grid;grid-template-columns:340px 1fr;gap:16px;padding:18px 22px}
 .card{background:#fff;border-radius:10px;padding:16px 18px;box-shadow:0 1px 3px rgba(0,0,0,.08)}
 h3{margin:0 0 10px;font-size:14px;color:#374151;letter-spacing:.5px}
 .lamp{display:flex;align-items:center;gap:8px;margin:6px 0;font-size:13px}
 .dot{width:9px;height:9px;border-radius:50%;background:#cbd5e1;flex:0 0 auto}
 .ok{background:#22c55e}.bad{background:#ef4444}.warn{background:#f59e0b}
 label{display:block;font-size:12px;color:#6b7280;margin:10px 0 4px}
 input,select{width:100%;padding:7px 9px;border:1px solid #d1d5db;border-radius:6px;font-size:13px;box-sizing:border-box}
 button{margin-top:10px;width:100%;padding:9px;border:0;border-radius:7px;background:#2563eb;color:#fff;font-size:13px;cursor:pointer}
 button.ghost{background:#eef2ff;color:#3730a3}
 button:disabled{background:#9ca3af;cursor:not-allowed}
 #log{background:#0b1020;color:#d1e7ff;border-radius:10px;padding:14px;height:calc(100vh - 190px);
      overflow:auto;font:12px/1.55 "Cascadia Mono",Consolas,monospace;white-space:pre-wrap}
 .muted{color:#9ca3af;font-size:12px}
</style></head><body>
<header>点云数据通道控制台　<span class="muted" style="color:#9ca3af">内网标注平台 → 本地 Xtreme1</span></header>
<div class="wrap">
  <div>
    <div class="card">
      <h3>环境状态</h3>
      <div class="lamp"><span id="d-vpn" class="dot"></span><span>内网标注平台（需 VPN）</span></div>
      <div class="lamp"><span id="d-x1" class="dot"></span><span>本地 Xtreme1（需 Docker）</span></div>
      <div class="lamp"><span id="d-job" class="dot"></span><span id="job-text">空闲</span></div>
      <button class="ghost" onclick="run('doctor')">自检</button>
    </div>
    <div class="card" style="margin-top:14px">
      <h3>盘点（只读，不下载）</h3>
      <label>项目 ID（留空=全部可见项目）</label>
      <input id="projectId" placeholder="43">
      <button onclick="run('inventory')">开始盘点</button>
    </div>
    <div class="card" style="margin-top:14px">
      <h3>取包 → 打包 → 导入</h3>
      <label>数据集 ID</label>
      <input id="datasetId" placeholder="23230">
      <label>或 题包 ID</label>
      <input id="recordId" placeholder="18969">
      <label>Xtreme1 数据集名（留空自动）</label>
      <input id="name" placeholder="Ontime_23230_原始点云">
      <label>每卷帧数</label>
      <input id="chunk" value="10">
      <button onclick="run('go')">一键执行</button>
      <button class="ghost" onclick="run('go',{skipImport:true})">只取包（不导入）</button>
      <button class="ghost" onclick="run('go',{skipFetch:true})">复用已下载，只打包导入</button>
    </div>
    <div class="card" style="margin-top:14px">
      <h3>校验导入结果</h3>
      <label>Xtreme1 数据集名</label>
      <input id="vName" placeholder="Ontime_23230_原始点云">
      <label>本地目录</label>
      <input id="vLocal" placeholder="raw/dataset_23230">
      <button onclick="run('verify')">逐字节比对</button>
    </div>
  </div>
  <div id="log">等待操作…</div>
</div>
<script>
let since = 0;
const $ = id => document.getElementById(id);
function params(){
  const p = {};
  for (const k of ['projectId','datasetId','recordId','name','chunk','local']) {
    const el = $(k) || $({local:'vLocal',name:'name'}[k]);
    if (el && el.value.trim()) p[k] = el.value.trim();
  }
  if ($('vName').value.trim()) p.name = $('vName').value.trim();
  if ($('vLocal').value.trim()) p.local = $('vLocal').value.trim();
  return p;
}
async function run(action, extra){
  const body = Object.assign(params(), extra || {});
  if (action === 'verify') { body.name = $('vName').value.trim(); body.local = $('vLocal').value.trim(); }
  else { delete body.local; if (action !== 'verify') delete body.name; if (action==='go' && $('name').value.trim()) body.name = $('name').value.trim(); }
  const r = await fetch('/api/run', {method:'POST', headers:{'Content-Type':'application/json'},
                                     body: JSON.stringify({action, params: body})});
  const j = await r.json();
  if (!j.ok) alert(j.message || '无法启动');
  poll();
}
async function poll(){
  const r = await fetch('/api/log?since=' + since);
  const j = await r.json();
  if (j.lines.length){
    const el = $('log');
    for (const l of j.lines) el.textContent += '\\n[' + l.t + '] ' + l.m;
    el.scrollTop = el.scrollHeight;
    since = j.next;
  }
  const s = await (await fetch('/api/status')).json();
  setLamp('d-vpn', s.ontime === 200, s.ontime);
  setLamp('d-x1', s.xtreme1 === 200, s.xtreme1);
  $('d-job').className = 'dot ' + (s.job.running ? 'warn' : (s.job.result ? (s.job.result.ok ? 'ok':'bad') : ''));
  $('job-text').textContent = s.job.running ? ('运行中：' + s.job.action) : (s.job.result ? (s.job.result.ok ? '上次成功' : '上次失败') : '空闲');
  document.querySelectorAll('button').forEach(b => b.disabled = s.job.running && b.textContent !== '自检');
}
function setLamp(id, ok, raw){
  const el = $(id);
  el.className = 'dot ' + (ok ? 'ok' : 'bad');
  el.title = ok ? '正常' : String(raw);
}
poll(); setInterval(poll, 2500);
</script></body></html>"""


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def _send(self, status, body, ctype='application/json; charset=utf-8'):
        data = body.encode('utf-8') if isinstance(body, str) else body
        self.send_response(status)
        self.send_header('Content-Type', ctype)
        self.send_header('Content-Length', str(len(data)))
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        url = urlparse(self.path)
        if url.path == '/':
            return self._send(200, PAGE, 'text/html; charset=utf-8')
        if url.path == '/api/status':
            with JOB_LOCK:
                job = dict(JOB)
            return self._send(200, json.dumps({
                'ontime': probe(ONTIME + '/'), 'xtreme1': probe(XTREME1 + '/'), 'job': job
            }, ensure_ascii=False))
        if url.path == '/api/log':
            q = parse_qs(url.query)
            since = int((q.get('since') or ['0'])[0])
            with LOG_LOCK:
                lines = LOG[since:]
                nxt = len(LOG)
            return self._send(200, json.dumps({'lines': lines, 'next': nxt}, ensure_ascii=False))
        return self._send(404, json.dumps({'error': 'not found'}))

    def do_POST(self):
        url = urlparse(self.path)
        if url.path != '/api/run':
            return self._send(404, json.dumps({'error': 'not found'}))
        length = int(self.headers.get('Content-Length') or 0)
        try:
            payload = json.loads(self.rfile.read(length) or b'{}')
        except Exception:
            payload = {}
        action = payload.get('action')
        params = payload.get('params') or {}
        with JOB_LOCK:
            busy = JOB['running']
        if busy:
            return self._send(409, json.dumps({'ok': False, 'message': '已有任务在跑，等它结束'},
                                              ensure_ascii=False))
        threading.Thread(target=worker, args=(action, params), daemon=True).start()
        return self._send(200, json.dumps({'ok': True}, ensure_ascii=False))


def main():
    if '--open' in sys.argv:
        import webbrowser
        threading.Timer(1.0, lambda: webbrowser.open('http://127.0.0.1:%d' % PORT)).start()
    print('控制台: http://127.0.0.1:%d' % PORT)
    print('  标注平台: %s' % ONTIME)
    print('  Xtreme1 : %s' % XTREME1)
    ThreadingHTTPServer(('127.0.0.1', PORT), Handler).serve_forever()


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    main()

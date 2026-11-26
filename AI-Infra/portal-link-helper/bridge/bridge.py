"""Loopback handoff of completed downloads to the local Xtreme1 installation."""
import argparse
import getpass
import hashlib
import hmac
import json
import os
import re
import secrets
import shutil
import sqlite3
import stat
import sys
import tempfile
import threading
import time
import uuid
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path, PureWindowsPath
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'xtreme1' / 'remote-inference'))
from sgm_import import ZIP_LIMIT, entries

X1_BASE = 'http://127.0.0.1:18090'
DEFAULT_ID = 'dhncfmlapifomfcfebihmmbpdmcmmenc'
TERMINAL = {'complete', 'failed', 'needs_review'}
DIGITS = re.compile(r'[0-9]{1,20}')


class Fault(Exception):
    def __init__(self, text, status=400):
        self.status = status
        super().__init__(text)


def source_ids(data):
    if not isinstance(data, dict):
        raise Fault('回执应为 JSON 对象')
    result = {}
    for name in ('packetId','recordId','projectId','sourceDatasetId'):
        value = data.get(name)
        if value is None:
            continue
        if not DIGITS.fullmatch(str(value)):
            raise Fault('回执编号格式无效')
        result[name] = str(value)
    if 'packetId' not in result and 'recordId' not in result:
        raise Fault('回执缺少题包或标注记录编号')
    return result


def receipt_file(root, data):
    relative = data.get('relativePath')
    if not isinstance(relative, str) or len(relative) > 255:
        raise Fault('需要下载目录中的 ZIP 相对路径')
    parts = relative.replace('\\', '/').split('/')
    if len(parts) not in (1,2) or len(parts) == 2 and parts[0] != 'SGM-packets':
        raise Fault('ZIP 必须位于下载目录或 SGM-packets 子目录')
    filename = parts[-1]
    kind = data.get('kind','zip')
    if kind not in ('zip','pcd') or kind == 'pcd' and (not data.get('recordId') or (len(parts) == 1 and
            not (filename == data.get('frameName') and data.get('downloadPath') and data.get('expectedBytes')))):
        raise Fault('分帧回执需要记录编号和助手专用目录，或可核实的原生下载原文件名、完整路径和大小')
    if (not re.fullmatch(r'[^<>:"/\\|?*\x00-\x1f]+\.'+kind,filename,re.I)
            or PureWindowsPath(filename).is_reserved() or data.get('fileName',filename) != filename):
        raise Fault('文件名不符合已完成下载回执')
    current = root
    for part in parts:
        current = current / part
        try:
            attributes = current.lstat()
        except FileNotFoundError:
            raise Fault('在桥配置的 Edge 下载目录没有找到文件',404) from None
        if stat.S_ISLNK(attributes.st_mode) or getattr(attributes,'st_file_attributes',0) & 1024:
            raise Fault('不接受链接或重解析点')
    if not stat.S_ISREG(attributes.st_mode) or attributes.st_nlink > 1 or not current.resolve().is_relative_to(root):
        raise Fault('不接受此文件路径')
    if not 0 < attributes.st_size <= ZIP_LIMIT:
        raise Fault('ZIP 为空或超过 512 MiB',413)
    if 'downloadPath' in data:
        actual = Path(str(data['downloadPath']))
        if not actual.is_absolute() or actual != current: raise Fault('下载记录路径与桥设置的下载目录不一致')
    if 'expectedBytes' in data and (type(data['expectedBytes']) is not int or data['expectedBytes'] != attributes.st_size):
        raise Fault('下载记录大小与磁盘文件不一致')
    return current


def check_pcd(source):
    with source.open('rb') as stream:
        head = {}
        while stream.tell() < 8192:
            line = stream.readline(2048)
            if not line or len(line)==2048: raise Fault('PCD 头不完整')
            words = line.strip().split()
            if not words or words[0].startswith(b'#'): continue
            if words[0] in head: raise Fault('PCD 头含重复定义')
            head[words[0]] = words[1:]
            if words[0] == b'DATA': break
        try:
            fields = head[b'FIELDS']
            sizes = list(map(int,head[b'SIZE']))
            counts = list(map(int,head.get(b'COUNT',[1]*len(fields))))
            types = head[b'TYPE']
            points, = map(int,head[b'POINTS'])
            width, = map(int,head[b'WIDTH'])
            height, = map(int,head[b'HEIGHT'])
            if (not 0 < width * height == points or not 0 < points <= 30_000_000 or not 0 < len(fields) <= 48
                    or len(set(fields)) != len(fields) or not {b'x',b'y',b'z'}.issubset(fields)
                    or not len(fields) == len(counts) == len(sizes) == len(types)
                    or any(c < 1 or c > 128 for c in counts)
                    or any(s not in (1,2,4,8) or t not in (b'I',b'U',b'F') or t==b'F' and s not in (4,8) for s,t in zip(sizes,types))
                    or any(counts[fields.index(axis)] != 1 or types[fields.index(axis)]!=b'F' for axis in (b'x',b'y',b'z'))):
                raise ValueError()
            remaining = source.stat().st_size - stream.tell()
            expected = points*sum(s*c for s,c in zip(sizes,counts))
            if head[b'DATA'] != [b'binary'] or remaining != expected:
                raise Fault('当前仅接收元信息与实际文件大小一致的 binary PCD')
        except (ValueError,KeyError):
            raise Fault('不是受支持的 XYZ 二进制 PCD') from None


def frame_count(path):
    try:
        with zipfile.ZipFile(path) as archive:
            items = entries(archive)
            raw = [name for name in items if re.fullmatch(r'pointCloud/[^/]+\.pcd',name)]
            if raw:
                if 'FILE_INDEX.json' not in items:
                    raise Fault('SGM ZIP 缺少 FILE_INDEX.json，不是已支持的原始提包')
                return len(raw)
            point_names = [n for n in items if re.fullmatch(r'(?:[^/]+/)?(?:lidar_point_cloud_0|point_cloud)/[^/]+\.pcd',n)]
            if not point_names:
                raise Fault('不是支持的 SGM 或 Xtreme1 点云 ZIP，未创建数据集')
            if any(any(part.casefold() in {'result','results','annotation','annotations'} for part in n.split('/')[:-1]) for n in items):
                raise Fault('本入口仅接受原始数据，未导入已有标注结果')
            if archive.testzip():
                raise Fault('ZIP 校验失败')
            return len(point_names)
    except (zipfile.BadZipFile, ValueError, NotImplementedError, RuntimeError, OSError):
        raise Fault('ZIP 损坏、加密或包含不支持的文件布局') from None


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class Xtreme:
    def __init__(self, token=''):
        self.token = token
        self.http = build_opener(ProxyHandler({}),NoRedirect())

    def api(self, path, body=None):
        headers = {'Content-Type':'application/json'}
        if self.token:
            headers['Authorization'] = 'Bearer ' + self.token
        req = Request(X1_BASE+'/api'+path, headers=headers, data=None if body is None else json.dumps(body).encode())
        try:
            with self.http.open(req,timeout=295) as response:
                value = json.load(response)
        except HTTPError as exc:
            if exc.code in (401,403):
                raise Fault('请用原来的本地 Xtreme1 账号重新登录桥',401) from None
            raise Fault(f'Xtreme1 请求 {path.split("?")[0]} 返回 HTTP {exc.code}',502) from None
        except (URLError, TimeoutError, OSError, ValueError):
            raise Fault('未收到本地 Xtreme1 的有效响应',503) from None
        if value.get('code') != 'OK':
            code = str(value.get('code','')).lower()
            if 'unauth' in code or 'token' in code or 'login' in code:
                raise Fault('请重新登录本地 Xtreme1 后重启桥',401)
            raise Fault('Xtreme1 未接受请求：'+path.split('?')[0],422)
        return value.get('data')

    def put(self, url, source):
        parsed = urlsplit(url)
        if (parsed.scheme != 'http' or parsed.hostname not in ('127.0.0.1','localhost') or parsed.port != 18090
                or parsed.username or parsed.password or not parsed.path.startswith('/minio/xtreme1/')):
            raise Fault('本地 Xtreme1 返回了意料之外的存储位置')
        with source.open('rb') as data:
            req = Request(url, data=data, method='PUT', headers={'Content-Length':str(source.stat().st_size),'Content-Type':'application/zip'})
            try:
                with self.http.open(req,timeout=250) as result:
                    result.read(256)
            except (URLError, OSError):
                raise Fault('上传到本机 Xtreme1 存储失败',503) from None


class Store:
    def __init__(self, home, downloads):
        self.home, self.downloads = Path(home), Path(downloads).resolve()
        self.home.mkdir(parents=True,exist_ok=True)
        self.spool = self.home / 'spool'
        self.spool.mkdir(exist_ok=True)
        self.lock = threading.RLock()
        self.db = sqlite3.connect(self.home/'jobs.db',check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.execute('create table if not exists jobs(id text primary key, identity text, sha text, state text, payload text, unique(identity,sha))')
        self.db.execute('create table if not exists datasets(groupkey text primary key, dataset text, owner text)')
        self.db.commit()

    def get(self, ident):
        with self.lock:
            row = self.db.execute('select payload from jobs where id=?',(ident,)).fetchone()
        if not row:
            raise Fault('任务不存在',404)
        return json.loads(row[0])

    def save(self, job, state=None, message=None, **updates):
        job.update(updates)
        if state: job.update(state=state,message=message)
        with self.lock, self.db:
            self.db.execute('update jobs set state=?,payload=? where id=?',(job['state'],json.dumps(job),job['id']))

    def ids(self):
        with self.lock:
            return [row[0] for row in self.db.execute("select id from jobs where state not in ('complete','failed','needs_review') order by rowid")]

    def accept(self, data):
        ids = source_ids(data)
        source = receipt_file(self.downloads,data)
        kind = data.get('kind','zip')
        if kind == 'pcd':
            frame = data.get('frameName')
            if not isinstance(frame,str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,115}\.pcd',frame,re.I):
                raise Fault('分帧需要合法的源 PCD 文件名')
            ids.update(frameName=frame)
        identity_fields = dict(ids)
        if 'recordId' in identity_fields: identity_fields.pop('packetId',None)
        identity = json.dumps(dict(kind=kind,**identity_fields),sort_keys=True)
        if shutil.disk_usage(self.spool).free < (source.stat().st_size * (2 if kind=='pcd' else 1) + 64*1024*1024):
            raise Fault('桥状态目录可用空间不足；请释放空间后重试',507)
        with tempfile.NamedTemporaryFile(dir=self.spool,delete=False,suffix='.part') as temporary:
            scratch = Path(temporary.name)
            try:
                size = 0
                digest = hashlib.sha256()
                with source.open('rb') as stream:
                    st = os.fstat(stream.fileno())
                    if not stat.S_ISREG(st.st_mode) or st.st_nlink > 1 or not os.path.samestat(st,source.lstat()):
                        raise Fault('下载文件在读取时已被替换')
                    for chunk in iter(lambda:stream.read(1024*1024),b''):
                        size += len(chunk)
                        if size > ZIP_LIMIT: raise Fault('文件超限',413)
                        digest.update(chunk)
                        temporary.write(chunk)
                    end = os.fstat(stream.fileno())
                    if size != st.st_size or end.st_mtime_ns != st.st_mtime_ns:
                        raise Fault('文件还在变化，请等下载完成')
                temporary.close()
                sha = digest.hexdigest()
                with self.lock, self.db:
                    row = self.db.execute('select id from jobs where identity=? and sha=?',(identity,sha)).fetchone()
                    if row: return self.get(row[0]), False
                    ident = uuid.uuid4().hex
                    job = dict(id=ident,jobId=ident,sha256=sha,kind=kind,state='queued',message='已收到下载文件，等待导入',**ids)
                    scratch.replace(self.spool/(ident+'.'+kind))
                    self.db.execute('insert into jobs values(?,?,?,?,?)',(ident,identity,sha,'queued',json.dumps(job)))
                    return job, True
            finally:
                temporary.close()
                scratch.unlink(missing_ok=True)

    def public(self, job):
        return {key:job[key] for key in ('id','jobId','state','message','packetId','recordId','projectId','sourceDatasetId',
                                          'datasetId','dataId','viewerUrl','frameCount','sha256','kind','frameName') if key in job}


class Worker:
    def __init__(self, store, x1):
        self.store, self.x1 = store,x1
        self.later = {}

    def process(self, ident):
        store, service = self.store,self.x1
        job = store.get(ident)
        if job['state'] in TERMINAL: return
        if self.later.get(ident,0) > time.monotonic(): return
        source = store.spool/(ident+'.zip')
        partial = job.get('kind') == 'pcd'
        pcd = store.spool/(ident+'.pcd')
        scene = 'scene_frame_'+str(job.get('frameName',''))[:-4]+'_'+ident[:8]
        try:
            if not job.get('frameCount'):
                store.save(job,'validating','正在检查原始提包格式')
                if partial:
                    check_pcd(pcd)
                    with zipfile.ZipFile(source,'w') as target:
                        target.write(pcd,scene+'/lidar_point_cloud_0/'+job['frameName'])
                store.save(job,frameCount=frame_count(source))
            if not service.token:
                raise Fault('请在本机启动桥时登录 Xtreme1，已保留提包',401)
            profile = service.api('/user/logged') or {}
            if not profile.get('id'):
                raise Fault('Xtreme1 登录已过期，请重新登录桥',401)
            local_owner = str(profile['id'])
            if job.get('owner',local_owner) != local_owner:
                raise Fault('请使用最初导入此题包的本地 Xtreme1 账号',401)
            store.save(job,owner=local_owner)
            label = '包'+job['packetId'] if job.get('packetId') else '记录'+job['recordId']
            if not job.get('datasetId'):
                group = json.dumps([local_owner,job.get('projectId'),job.get('recordId'),job.get('sourceDatasetId')]) if partial else ident
                with store.lock:
                    mapping = store.db.execute('select dataset from datasets where groupkey=?',(group,)).fetchone()
                if mapping and mapping[0]:
                    store.save(job,datasetId=mapping[0],creating=False)
                elif mapping:
                    raise Fault('数据集创建结果待核实，未重复创建',409)
            if not job.get('datasetId'):
                if job.get('creating'):
                    raise Fault('创建数据集时进程中断；请在 Xtreme1 核对，未重复创建',409)
                with store.lock, store.db:
                    store.db.execute('insert into datasets values(?,?,?)',(group,None,local_owner))
                store.save(job,'creating','正在为本次导入创建独立数据集',creating=True)
                name = 'SGM-'+('部分点云-记录'+job['recordId'] if partial else label)+'-'+ident[:12]
                dataset = service.api('/dataset/create',dict(name=name,type='LIDAR_BASIC',description='本地题包自动导入 '+ident))
                with store.lock, store.db:
                    store.db.execute('update datasets set dataset=? where groupkey=?',(str(dataset['id']),group))
                store.save(job,'uploading','正在将原包送入本机 Xtreme1',datasetId=str(dataset['id']),creating=False)
            dataset_id = job['datasetId']
            if not job.get('serial'):
                if job.get('submitting'):
                    raise Fault('可能已提交给 Xtreme1；请核对该数据集的导入记录，未重复提交',409)
                signed = service.api('/data/generatePresignedUrl?'+urlencode(dict(datasetId=dataset_id,fileName='bridge-'+ident+'.zip')))
                service.put(signed['presignedUrl'],source)
                store.save(job,'uploading','Xtreme1 正在接收提包',submitting=True)
                serial = service.api('/data/upload',dict(datasetId=dataset_id,source='LOCAL',dataFormat='XTREME1',fileUrl=signed['accessUrl']))
                if not serial or not str(serial).isdigit():
                    raise Fault('平台未返回可核对的导入编号',409)
                store.save(job,'parsing','Xtreme1 已接收，正在解析点云',serial=str(serial),submitting=False)
                return
            records = service.api('/data/findUploadRecordBySerialNumbers?'+urlencode(dict(serialNumbers=job['serial'])))
            if not records: raise Fault('暂时未查到 Xtreme1 导入记录',503)
            result = records[0]
            if result.get('errorMessage') or result['status'] == 'FAILED':
                raise Fault('Xtreme1 导入失败，请在独立数据集内查看解析记录',422)
            if result['status'] != 'PARSE_COMPLETED':
                store.save(job,'parsing','Xtreme1 正在解析题包'); return
            expected = job['frameCount']
            if result.get('parsedDataNum') is not None and int(result['parsedDataNum']) != expected:
                raise Fault('平台解析帧数和原始点云数量不一致，请核对',409)
            def frame_page(page=1,take=1,**params):
                query = urlencode(dict(datasetId=dataset_id,pageSize=take,pageNo=page,**params))
                return service.api('/data/findByPage?'+query)['list']
            roots = frame_page()
            first = roots[0] if roots else None
            if partial:
                first = None
                page = 1
                while True:
                    rows = frame_page(page,100)
                    first = next((row for row in rows if row['name']==scene and 'SCENE' in (row.get('type'),row.get('itemType'))),None)
                    if first or len(rows)<100: break
                    page+=1
            if first and 'SCENE' in (first.get('type'),first.get('itemType')):
                children = frame_page(parentId=first['id'])
                first = children[0] if children else None
            if not first or not str(first.get('id','')).isdigit():
                raise Fault('解析结束但没有找到能打开的点云帧',409)
            info = service.api('/data/listByIds?'+urlencode(dict(dataIds=first['id'])))
            if not info or not any(n.get('name','').startswith('lidar_point_cloud') and n.get('files') for n in info[0].get('content',[])):
                raise Fault('首帧缺少本地可视化的点云资源',409)
            viewer = X1_BASE+'/tool/pc/?'+urlencode(dict(datasetId=dataset_id,dataId=first['id'],type='readOnly'))
            store.save(job,'complete','已导入单帧点云（部分数据，不含相机或整包）' if partial else f'已导入 {expected} 帧，可在本地 Xtreme1 打开',viewerUrl=viewer,dataId=str(first['id']))
            for artifact in (source,pcd) if partial else (source,):
                try: artifact.unlink(missing_ok=True)
                except OSError: pass
        except Fault as exc:
            state = ('needs_review' if exc.status==409 or (job.get('creating') or job.get('submitting')) and exc.status!=401
                     else 'waiting_login' if exc.status==401 else 'waiting_x1' if exc.status in (502,503) else 'failed')
            store.save(job,state,str(exc))
            if state in ('waiting_x1','waiting_login'):
                self.later[ident] = time.monotonic() + (30 if state=='waiting_x1' else 60)
        except (OSError,ValueError,IndexError,KeyError,TypeError):
            store.save(job,'needs_review','本机文件或平台响应不符合预期，请检查该任务；未自动重复提交')


def handler(store, x1, token, origin):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*args): pass

        def send_json(self, status, payload=None):
            body = json.dumps(payload,ensure_ascii=False).encode() if payload is not None else b''
            self.send_response(status)
            self.send_header('Cache-Control','no-store')
            self.send_header('Content-Type','application/json; charset=utf-8')
            self.send_header('Content-Length',str(len(body)))
            if self.headers.get('Origin') == origin:
                self.send_header('Access-Control-Allow-Origin',origin)
                self.send_header('Vary','Origin')
                self.send_header('Access-Control-Allow-Methods','POST, GET, OPTIONS')
                self.send_header('Access-Control-Allow-Headers','Authorization, Content-Type')
                if self.headers.get('Access-Control-Request-Private-Network')=='true':
                    self.send_header('Access-Control-Allow-Private-Network','true')
            self.end_headers()
            self.wfile.write(body)

        def dispatch(self):
            try:
                if self.headers.get('Host') != '127.0.0.1:'+str(self.server.server_port):
                    raise Fault('此桥仅处理本机请求',403)
                if self.path=='/health' and self.command=='GET':
                    self.send_json(200,{'ready':True}); return
                if self.headers.get('Origin') != origin:
                    raise Fault('来源不是已配对扩展',403)
                if self.command=='OPTIONS':
                    self.send_json(204); return
                if not hmac.compare_digest(self.headers.get('Authorization','').encode(),'Bearer '.encode()+token.encode()):
                    raise Fault('桥配对码无效',403)
                payload = None
                if self.command == 'POST':
                    try: size = int(self.headers.get('Content-Length','-1'))
                    except ValueError: size = -1
                    if not 0 <= size <= 4096 or self.headers.get_content_type() != 'application/json':
                        raise Fault('桥只接受小型 JSON 下载回执',400)
                    payload = json.loads(self.rfile.read(size) or b'{}')
                if self.path=='/v1/ping':
                    self.send_json(200,dict(ready=True,xtreme1Ready=bool(x1.token))); return
                if self.path=='/v1/jobs' and self.command=='POST':
                    job,fresh = store.accept(payload)
                    self.send_json(202 if fresh else 200,store.public(job)); return
                match = re.fullmatch('/v1/jobs/([a-f0-9]{32})'+('/status' if self.command=='POST' else ''),self.path)
                if match:
                    self.send_json(200,store.public(store.get(match[1]))); return
                raise Fault('没有这个本地桥接口',404)
            except Fault as error: self.send_json(error.status,{'message':str(error)})
            except (ValueError, UnicodeError): self.send_json(400,{'message':'回执不是合法 JSON'})
            except (PermissionError,OSError,sqlite3.Error): self.send_json(500,{'message':'无法读取本地下载文件或桥状态目录'})

        do_GET = do_POST = do_OPTIONS = dispatch
    return Handler


def win_downloads():
    if os.name=='nt':
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER,r'SOFTWARE\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders') as registry:
                value,_ = winreg.QueryValueEx(registry,'{374DE290-123F-4565-9164-39C4925E467B}')
                return Path(os.path.expandvars(value))
        except OSError: pass
    return Path.home()/'Downloads'


def pairing(home):
    token = os.environ.get('SGM_BRIDGE_TOKEN')
    if not token:
        path = home/'pairing.key'
        if not path.exists():
            try:
                with path.open('x',encoding='ascii') as stream:
                    if os.name != 'nt': path.chmod(0o600)
                    stream.write(secrets.token_urlsafe(40))
            except FileExistsError: pass
        token = path.read_text(encoding='ascii').strip()
    if not re.fullmatch(r'[A-Za-z0-9._~-]{32,160}',token): raise Fault('桥配对码无效，需要至少 32 位的随机字符串')
    return token


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port',type=int,default=18767)
    parser.add_argument('--state-dir',type=Path,default=Path(os.environ.get('LOCALAPPDATA') or Path.home())/'SGM-Xtreme1-Bridge')
    parser.add_argument('--downloads',type=Path,default=win_downloads())
    parser.add_argument('--extension-id',default=DEFAULT_ID)
    parser.add_argument('--pair',action='store_true',help='only display the pairing code')
    parser.add_argument('--no-prompt',action='store_true',help='use SGM_XTREME1_TOKEN, or accept jobs without submitting until restarted with a login')
    args = parser.parse_args()
    if not re.fullmatch('[a-p]{32}',args.extension_id) or not 1 <= args.port <= 65535: parser.error('invalid port or extension id')
    args.state_dir.mkdir(parents=True,exist_ok=True)
    token = pairing(args.state_dir)
    if args.pair:
        print(token); return
    root = args.downloads
    if not root.is_dir() or str(root.absolute()).startswith('\\\\'): parser.error('请选择同一 Windows 用户的本地实际 Edge 下载目录')
    x1 = Xtreme(os.environ.get('SGM_XTREME1_TOKEN','').strip())
    if x1.token.startswith('Bearer '): x1.token = x1.token[7:].strip()
    if not x1.token and not args.no_prompt:
        email = input('本地 Xtreme1 登录邮箱（回车只启动接收，不导入）：').strip()
        if email:
            x1.token = x1.api('/user/login',dict(username=email,password=getpass.getpass('本地 Xtreme1 密码（不保存）：')))['token']
    if x1.token and not (x1.api('/user/logged') or {}).get('id'):
        raise Fault('本地 Xtreme1 没有确认登录')
    store = Store(args.state_dir,root)
    worker = Worker(store,x1)
    with ThreadingHTTPServer(('127.0.0.1',args.port),handler(store,x1,token,'chrome-extension://'+args.extension_id)) as server:
        end = threading.Event()
        def process_jobs():
            while not end.is_set():
                for ident in store.ids():
                    if end.is_set(): break
                    if not x1.token and store.get(ident)['state']=='waiting_login': continue
                    worker.process(ident)
                end.wait(2 if x1.token else 4)
        threading.Thread(target=process_jobs,daemon=True).start()
        print('桥已启动：127.0.0.1:'+str(args.port)+'；下载目录：'+str(root),flush=True)
        print('配对码可用 --pair 单独显示。Xtreme1：'+('已登录' if x1.token else '未登录，仅接收'),flush=True)
        try: server.serve_forever()
        except KeyboardInterrupt: pass
        finally: end.set()


if __name__=='__main__':
    try: main()
    except Fault as error: raise SystemExit(str(error)) from None

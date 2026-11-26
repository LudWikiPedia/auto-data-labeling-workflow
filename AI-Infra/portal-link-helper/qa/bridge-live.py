"""Local-only live test: import one real frame from package 23230 into a NEW Xtreme1 dataset."""
import argparse
import base64
import hashlib
import json
import os
import secrets
import socket
import subprocess
import sys
import tempfile
import time
import zipfile
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

ROOT = Path(__file__).resolve().parents[2]
X1 = 'http://127.0.0.1:18090'
EXTENSION = 'a' * 32


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        raise ValueError('Local QA does not follow redirects')


HTTP = build_opener(ProxyHandler({}), NoRedirect())


def request(url, body=None, headers=None, raw=False, timeout=30):
    parts = urlsplit(url)
    if parts.scheme != 'http' or parts.hostname not in ('localhost', '127.0.0.1') or parts.username or parts.password:
        raise ValueError('Unexpected non-loopback destination')
    req = Request(url, data=json.dumps(body).encode() if body is not None else None,
                  headers={'Content-Type':'application/json', **(headers or {})})
    try:
        with HTTP.open(req, timeout=timeout) as response:
            return response.read() if raw else json.load(response)
    except HTTPError as error:
        raise RuntimeError(f'{parts.path}: HTTP {error.code}') from None


def api(path, token='', body=None):
    value = request(X1 + '/api' + path, body, {'Authorization':'Bearer ' + token} if token else {})
    if value.get('code') != 'OK':
        raise RuntimeError(f'{path.split("?")[0]} returned {value.get("code")}')
    return value['data']


def one_frame(source, target):
    with zipfile.ZipFile(source) as archive, zipfile.ZipFile(target, 'w', zipfile.ZIP_STORED) as frame_zip:
        frame = sorted(Path(name).stem for name in archive.namelist() if name.startswith('pointCloud/') and name.endswith('.pcd'))[0]
        manifest = json.loads(archive.read('FILE_INDEX.json'))
        entries = [item for item in manifest['files'] if Path(item['file']).stem == frame]
        if len(entries) != 7:
            raise ValueError('Expected real SGM frame with four cameras, calibration, pose, and point cloud')
        expected = {}
        for entry in entries:
            name = entry['file']
            payload = archive.read(name)
            digest = hashlib.sha256(payload).hexdigest()
            if digest != entry['sha256'] or len(payload) != entry['bytes']:
                raise ValueError('Source ZIP does not match its manifest')
            frame_zip.writestr(name, payload)
            expected[name.split('/')[0]] = digest
            if name.startswith('cameraConfig/'):
                expected['frontConfig'] = {**json.loads(payload)[1], 'sgmSourceCamera':1}
        frame_zip.writestr('FILE_INDEX.json', json.dumps({'files':entries}))
    return frame, expected


def wait_job(base, headers, receipt):
    job = request(base+'/v1/jobs', receipt, headers, timeout=120)
    states = []
    for attempt in range(210):
        job = request(base+'/v1/jobs/'+job['jobId'], headers=headers)
        if not states or states[-1] != job['state']:
            states.append(job['state'])
            print('bridge:', job['state'], flush=True)
        if job['state'] == 'complete':
            break
        if job['state'] in ('failed','needs_review'):
            raise RuntimeError('Temporary bridge returned ' + job['state'] + ': ' + str(job.get('message',''))[:200])
        time.sleep(2)
    else:
        raise RuntimeError('Temporary bridge job timed out')
    repeated = request(base+'/v1/jobs', receipt, headers, timeout=120)
    if repeated['jobId'] != job['jobId'] or repeated.get('datasetId') != job.get('datasetId'):
        raise RuntimeError('Repeated receipt was not idempotent')
    return job, states


def split_frames(source, downloads, base, headers, xtoken):
    folder = downloads/'SGM-packets'
    folder.mkdir()
    datasets, data_ids, stamps = set(), [], []
    with zipfile.ZipFile(source) as archive:
        frames = sorted(name for name in archive.namelist() if name.startswith('pointCloud/') and name.endswith('.pcd'))[:2]
        for src in frames:
            filename = Path(src).name
            content = archive.read(src)
            (folder/filename).write_bytes(content)
            receipt = dict(kind='pcd', relativePath='SGM-packets/'+filename, recordId='923230', projectId='60', frameName=filename)
            job, _ = wait_job(base, headers, receipt)
            dataset_id, data_id = int(job['datasetId']), int(job['dataId'])
            datasets.add(dataset_id)
            data_ids.append(data_id)
            stamps.append(Path(src).stem)
            row = api('/data/listByIds?dataIds='+str(data_id), xtoken)[0]
            nodes = {node.get('name'):node.get('files') for node in row['content']}
            if row['name'] != stamps[-1] or 'camera_image_0' in nodes or 'camera_config' in nodes:
                raise RuntimeError('Partial-frame import mismatch')
            point_url = nodes['lidar_point_cloud_0'][0]['file']['url']
            if request(point_url, raw=True) != content:
                raise RuntimeError('Point bytes changed')
    if len(datasets) != 1 or len(set(data_ids)) != 2:
        raise RuntimeError('Partial frames did not append to one isolated dataset')
    dataset = datasets.pop()
    endpoint = f'/data/findByPage?datasetId={dataset}&pageNo=1&pageSize=100'
    roots = api(endpoint, xtoken)['list']
    loaded = []
    for root in roots:
        if 'SCENE' in (root.get('type'), root.get('itemType')):
            loaded.extend(api(endpoint+'&parentId='+str(root['id']), xtoken)['list'])
        else:
            loaded.append(root)
    if sorted(int(row['id']) for row in loaded) != sorted(data_ids):
        raise RuntimeError('Unexpected frames after replay')
    return dict(kind='partial PCD only', status='complete', source='existing 23230 part1 (two distinct real frames)',
                frames=stamps, datasetId=dataset, dataIds=data_ids, frameCount=len(loaded),deduplicated=True,
                sourcePcdBytesVerified=True, noCamerasOrCalibration=True,
                viewerUrl=f'{X1}/tool/pc/?datasetId={dataset}&dataId={data_ids[0]}&type=readOnly')


def full_edge(source, directory, downloads, base, headers, xtoken, extension_key):
    with zipfile.ZipFile(source) as archive:
        first = sorted(n for n in archive.namelist() if n.startswith('pointCloud/') and n.endswith('.pcd'))[0]
        pcd = directory/Path(first).name
        content = archive.read(first)
        pcd.write_bytes(content)
    spec = dict(bridge=base, token=headers['Authorization'].split(' ',1)[1], downloads=str(downloads),
                sourcePcd=str(pcd), extension=str(directory/'extension'), extensionKey=extension_key,
                recordId='923230', projectId='60', sourceDatasetId='923231', result=str(directory/'browser-result.json'))
    config = directory/'fixture.json'
    config.write_text(json.dumps(spec), encoding='utf-8')
    subprocess.run(['node', str(ROOT/'portal-link-helper/qa/editor-frame-e2e.cjs'),'--live-spec',str(config)], check=True,timeout=170)
    result = json.loads(Path(spec['result']).read_text(encoding='utf-8'))
    job_id = result['jobId']
    for attempt in range(120):
        job = request(base+'/v1/jobs/'+job_id, headers=headers)
        if job['state']=='complete': break
        if job['state'] in ('failed','needs_review'):
            raise RuntimeError('Bridge: '+job['state']+': '+str(job.get('message',''))[:180])
        time.sleep(1)
    else:
        raise RuntimeError('Real Xtreme1 did not finish the browser job')
    dataset_id, data_id = int(job['datasetId']), int(job['dataId'])
    if not (job['kind']=='pcd' and job['frameName']==pcd.name and job['recordId']==spec['recordId'] and int(job['frameCount'])==1):
        raise RuntimeError('Unmatched job/expected real frame')
    frame = api('/data/listByIds?dataIds='+str(data_id), xtoken)[0]
    nodes = {node.get('name'):node.get('files') for node in frame['content']}
    if frame['name'] != pcd.stem or request(nodes['lidar_point_cloud_0'][0]['file']['url'],raw=True) != content:
        raise RuntimeError('Source data does not match imported Xtreme1 frame')
    return dict(kind='actual Edge + extension + bridge + local Xtreme1', status='complete', 
                source='simulated localhost editor; one real PCD from 23230 part1', frame=frame['name'], datasetId=dataset_id, dataId=data_id,
                sourcePcdBytesVerified=True, verifiedBytes=len(content), browserResult={key:result[key] for key in
                    ('files','editorLoads','pageAndDownloadGets','receipts','matchedOrigin','deduplicated') if key in result},
                viewerUrl=f'{X1}/tool/pc/?datasetId={dataset_id}&dataId={data_id}&type=readOnly')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, default=ROOT/'ontime-reverse/xtreme1-import/dataset_23230_raw_part1.zip')
    parser.add_argument('--report', type=Path)
    parser.add_argument('--split-only', action='store_true', help='exercise two separate raw PCD receipts for one synthetic source record')
    parser.add_argument('--real-edge', action='store_true', help='drive an isolated Edge profile on a loopback editor serving real PCD data')
    args = parser.parse_args()
    args.report = args.report or ROOT/'xtreme1/remote-results'/('bridge-23230-edge-qa.json' if args.real_edge else 'bridge-23230-split-qa.json' if args.split_only else 'bridge-23230-qa.json')
    worker = ROOT/'portal-link-helper/bridge/bridge.py'
    if not worker.is_file():
        raise RuntimeError('Bridge implementation not found')
    health = api('/actuator/health')
    if health['status'] != 'UP':
        raise RuntimeError('Local Xtreme1 is not healthy')
    started = time.monotonic()
    with tempfile.TemporaryDirectory(prefix='sgm-bridge-qa-') as tmp:
        directory = Path(tmp)
        downloads = directory/'downloads'
        downloads.mkdir()
        archive = downloads/'real-one-frame.zip'
        if not args.split_only and not args.real_edge:
            frame, expected = one_frame(args.source, archive)
        extension_key = None
        extension_id = EXTENSION
        if args.real_edge:
            source_js = "process.stdout.write(require('node:crypto').generateKeyPairSync('rsa',{modulusLength:2048}).publicKey.export({type:'spki',format:'der'}).toString('base64'))"
            extension_key = subprocess.check_output(['node','-e',source_js],text=True).strip()
            hex_prefix = hashlib.sha256(base64.b64decode(extension_key)).hexdigest()[:32]
            extension_id = ''.join(chr(97+int(bit,16)) for bit in hex_prefix)
        existing = api('/user/register', body={'username':'bridge-qa-'+secrets.token_hex(8)+'@example.invalid',
                                              'password':secrets.token_urlsafe(24)})
        xtoken = existing['token']
        with socket.socket() as reserve:
            reserve.bind(('127.0.0.1', 0))
            port = reserve.getsockname()[1]
        btoken = secrets.token_urlsafe(36)
        process = subprocess.Popen([sys.executable, '-B', str(worker),'--port',str(port),'--state-dir',str(directory/'state'),
                                    '--downloads',str(downloads),'--no-prompt','--extension-id',extension_id],
                                   env={**os.environ,'SGM_XTREME1_TOKEN':xtoken, 'SGM_BRIDGE_TOKEN':btoken},
                                   stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
                                   creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        bridge = 'http://127.0.0.1:' + str(port)
        headers = {'Origin':'chrome-extension://' + extension_id, 'Authorization':'Bearer ' + btoken}
        try:
            for attempt in range(60):
                if process.poll() is not None:
                    raise RuntimeError('Temporary bridge exited before readiness')
                try:
                    request(bridge+'/health', timeout=1)
                    break
                except URLError:
                    time.sleep(.2)
            else:
                raise RuntimeError('Temporary bridge did not start')
            if args.split_only or args.real_edge:
                report = full_edge(args.source, directory, downloads, bridge, headers, xtoken, extension_key) if args.real_edge else split_frames(args.source, downloads, bridge, headers, xtoken)
                report['elapsedSeconds'] = round(time.monotonic()-started,1)
                args.report.parent.mkdir(parents=True, exist_ok=True)
                args.report.write_text(json.dumps(report, indent=2), encoding='utf-8')
                print(json.dumps(report), flush=True)
                return
            job, states = wait_job(bridge, headers, {'relativePath':archive.name, 'packetId':'23230'})
            dataset_id, data_id = int(job['datasetId']), int(job['dataId'])
            if int(job['frameCount']) != 1:
                raise RuntimeError('Unexpected verification dataset or frame count')
            def frame_page(parent=''):
                query = f'?datasetId={dataset_id}&pageNo=1&pageSize=100'
                return api('/data/findByPage'+query+(f'&parentId={int(parent)}' if parent else ''), xtoken)['list']
            rows = []
            for root in frame_page():
                if 'SCENE' in (root.get('type'), root.get('itemType')):
                    rows.extend(frame_page(root['id']))
                else:
                    rows.append(root)
            if [int(row['id']) for row in rows] != [data_id]:
                raise RuntimeError('Dataset must contain exactly the one expected raw frame including after replay')
            info = api('/data/listByIds?dataIds='+str(data_id), xtoken)[0]
            if info['name'] != frame:
                raise RuntimeError('Imported frame identity mismatch')
            original = {node['name']:node['files'][0]['file']['url'] for node in info['content'] if node.get('files') and node['files'][0].get('file')}
            for folder, key in [('lidar_point_cloud_0','pointCloud'),('camera_image_0','image1')]:
                actual = request(original[folder], raw=True)
                if hashlib.sha256(actual).hexdigest() != expected[key]:
                    raise RuntimeError('Imported file changed: '+key)
            camera = request(original['camera_config'])
            if camera != [expected['frontConfig']]:
                raise RuntimeError('Front camera calibration mismatch')
            report = dict(status='complete', source='existing 23230 part1 (one real frame)', frame=frame, datasetId=dataset_id,
                          dataId=data_id, frameCount=1, deduplicated=True, sourcePcdHashVerified=True, sourceFrontImageHashVerified=True,
                          frontCalibrationVerified=True, stateSequence=states, elapsedSeconds=round(time.monotonic()-started,1),
                          viewerUrl=f'{X1}/tool/pc/?datasetId={dataset_id}&dataId={data_id}&type=readOnly')
            args.report.parent.mkdir(parents=True, exist_ok=True)
            args.report.write_text(json.dumps(report,indent=2), encoding='utf-8')
            print(json.dumps(report, ensure_ascii=True),flush=True)
        finally:
            process.terminate()
            try:
                process.wait(timeout=15)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()


if __name__ == '__main__':
    main()

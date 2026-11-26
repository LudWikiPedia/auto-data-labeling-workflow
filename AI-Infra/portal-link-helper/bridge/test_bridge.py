import io
import json
import tempfile
import unittest
import zipfile
from email.message import Message
from pathlib import Path
from types import SimpleNamespace

from bridge import Fault, Store, Worker, frame_count, receipt_file, handler


PCD = b'# .PCD\nVERSION .7\nFIELDS x y z intensity\nSIZE 4 4 4 4\nTYPE F F F F\nCOUNT 1 1 1 1\nWIDTH 1\nHEIGHT 1\nPOINTS 1\nDATA binary\n' + bytes(16)


class Platform:
    token = 'test'
    def __init__(self):
        self.datasets = 0
        self.imports = 0
        self.scenes = []
        self.content = None

    def api(self, path, body=None):
        if path == '/user/logged': return {'id':1}
        if path == '/dataset/create':
            self.datasets+=1
            return {'id':self.datasets}
        if path.startswith('/data/generatePresignedUrl'): return {'presignedUrl':'fake','accessUrl':'fake'}
        if path == '/data/upload':
            self.imports+=1
            return str(self.imports)
        if path.startswith('/data/findUploadRecord'): return [{'status':'PARSE_COMPLETED','parsedDataNum':1}]
        if path.startswith('/data/listByIds'): return [{'content':[{'name':'lidar_point_cloud_0','files':[{}]}]}]
        if path.startswith('/data/findByPage'):
            rows = ([{'id':'33','name':'frame'}] if 'parentId' in path else
                    [{'id':str(index+1),'name':scene,'type':'SCENE'} for index,scene in enumerate(self.scenes)])
            return {'list':rows}
        raise AssertionError(path)

    def put(self, url, path):
        with zipfile.ZipFile(path) as archive:
            name = next(n for n in archive.namelist() if n.endswith('.pcd'))
            self.scenes.append(name.split('/')[0]); self.content = archive.read(name)


class BridgeTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)/'downloads'
        (self.root/'SGM-packets').mkdir(parents=True)
        self.store = Store(Path(self.temp.name)/'state',self.root)
        self.addCleanup(self.store.db.close)
        self.x1 = Platform()
        self.worker = Worker(self.store,self.x1)

    def pcd(self, frame, contents=PCD):
        target = self.root/'SGM-packets'/frame
        target.write_bytes(contents)
        return dict(kind='pcd',recordId='33841',projectId='60',sourceDatasetId='61902',frameName=frame,
                    relativePath='SGM-packets/'+frame,downloadPath=str(target),expectedBytes=len(contents),packetId=None)

    def test_filesystem_scope_and_size(self):
        data = self.pcd('001.pcd')
        for patch in [{'expectedBytes':4},{'downloadPath':str(self.root/'elsewhere.pcd')},
                      {'relativePath':'../outside.zip'},{'relativePath':'SGM-packets/../../a.pcd'},
                      {'kind':'zip'},{'relativePath':'//server/share/x.pcd'}]:
            with self.subTest(patch=patch),self.assertRaises(Fault):
                receipt_file(self.root,dict(data,**patch))

    def test_malformed_pcd_no_dataset(self):
        data = self.pcd('001.pcd', PCD[:-1])
        job,_ = self.store.accept(data)
        self.worker.process(job['id'])
        self.assertEqual('failed',self.store.get(job['id'])['state'])
        self.assertEqual(0,self.x1.datasets)

    def test_root_native_pcd_requires_exact_name_size_absolute_path(self):
        data = self.pcd('001.pcd')
        target = self.root/'001.pcd'
        target.write_bytes(PCD)
        receipt = dict(data,relativePath=target.name,downloadPath=str(target))
        self.assertEqual(target,receipt_file(self.root,receipt))
        for field in ('expectedBytes','downloadPath','frameName'):
            with self.subTest(field=field), self.assertRaises(Fault):
                receipt_file(self.root,{key:val for key,val in receipt.items() if key != field})

    def test_partial_grouping_hash_idempotency_and_worker_restart(self):
        for frame in ('001.pcd','002.pcd'):
            receipt = self.pcd(frame)
            job,created = self.store.accept(receipt)
            self.assertTrue(created)
            self.worker.process(job['id'])
            self.assertEqual('parsing',self.store.get(job['id'])['state'])
            Worker(self.store,self.x1).process(job['id'])
            done = self.store.get(job['id'])
            self.assertEqual(('complete','pcd',1),(done['state'],done['kind'],done['frameCount']))
            self.assertEqual(PCD,self.x1.content)
            duplicate,fresh = self.store.accept(dict(receipt,packetId='202'))
            self.assertFalse(fresh)
            self.assertEqual((job['id'],'complete'),(duplicate['id'],duplicate['state']))
        self.assertEqual((1,2),(self.x1.datasets,self.x1.imports))

    def test_ambiguous_submission_does_not_submit_again(self):
        job,_ = self.store.accept(self.pcd('001.pcd'))
        self.store.save(job,datasetId='77',submitting=True)
        self.worker.process(job['id'])
        self.assertEqual('needs_review',self.store.get(job['id'])['state'])
        self.assertEqual(0,self.x1.imports)

    def test_bad_archive_rejected_and_zip_slip_rejected(self):
        raw = self.root/'a.zip'
        for filename in ('note.txt','../scene/lidar_point_cloud_0/00.pcd'):
            with zipfile.ZipFile(raw,'w') as archive: archive.writestr(filename,PCD)
            with self.assertRaises(Fault): frame_count(raw)

    def test_http_receipts_require_loopback_host_extension_origin_and_pairing(self):
        origin = 'chrome-extension://'+'a'*32
        token = 't'*40
        dispatcher = handler(self.store,self.x1,token,origin)
        def post(path,payload,host='127.0.0.1:18767',site=origin,credential=token):
            request = dispatcher.__new__(dispatcher)
            raw = json.dumps(payload).encode()
            request.command = 'POST'
            request.path = path
            request.headers = Message()
            for name,value in {'Host':host,'Origin':site,'Authorization':'Bearer '+credential,
                               'Content-Type':'application/json','Content-Length':str(len(raw))}.items():
                request.headers[name]=value
            request.rfile = io.BytesIO(raw)
            request.server = SimpleNamespace(server_port=18767)
            out = []
            request.send_json = lambda status,payload:out.extend((status,payload))
            request.dispatch()
            return out
        data = self.pcd('100.pcd')
        for settings in [{'site':'http://company.example'},{'site':''},{'credential':'xxx'},{'host':'untrusted.local:18767'}]:
            with self.subTest(settings=settings):
                self.assertEqual(403,post('/v1/jobs',data,**settings)[0])
        state = post('/v1/jobs',data)
        self.assertEqual(202,state[0])
        self.assertEqual(state[1],post('/v1/jobs/'+state[1]['jobId']+'/status',{})[1])
        self.assertEqual(200,post('/v1/jobs',data)[0])


if __name__=='__main__': unittest.main()

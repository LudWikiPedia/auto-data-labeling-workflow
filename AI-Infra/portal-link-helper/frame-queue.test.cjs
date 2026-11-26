const {test} = require('node:test');
const assert = require('node:assert/strict');
const {create} = require('./frame-queue.js');

const site = 'http://9.20.7.7:8070', url = site+'/frames/one.pcd';
const editor = {recordId:'33841',projectId:'60',datasetId:'61902'};
const page = editorTab => ({editor,editorTab,documentId:'doc-'+editorTab});
const event = tabId => ({type:'xmlhttprequest',frameId:0,tabId,initiator:site,documentId:'doc-'+tabId,url});
const row = editorTab => ({editorTab,editor,phase:'starting',frameName:'one.pcd',url,at:100,startedAt:110});
function fixture(initialRows, items = [], tabs = [1,2,3,4]) {
  const key = 'observedPcdTransferQueue';
  let rows=structuredClone(initialRows);
  const queue = create({
    storage:{session:{get:async()=>({[key]:structuredClone(rows)}),set:async values=>{rows=structuredClone(values[key]);}}},
    runtime:{id:'test-ext'}, tabs:{query:async()=>tabs.map(id=>({id}))},
    downloads:{search:async()=>items,download:async()=>1234}
  }, {enabled:async()=>true},()=>120);
  return {queue,rows:()=>rows};
}

test('recovery after a worker restart never adopts a download owned by another annotation tab',async()=>{
  const first = {...row(1),phase:'submitted',url:undefined,downloadId:8,result:{jobId:'local-8',state:'complete'}};
  const app = fixture([first,row(2)],[{id:8,byExtensionId:'test-ext',url}]);
  assert.equal((await app.queue.refresh(page(2))).failed,1);
  assert.equal(app.rows()[1].downloadId,undefined);
  assert.equal((await app.queue.refresh(page(1))).imported,1);
});

test('two interrupted launches with the same URL do not claim one another’s unidentified download',async()=>{
  const app=fixture([row(1),row(2)],[{id:9,byExtensionId:'test-ext',url}]);
  for (const id of [1,2]) assert.equal((await app.queue.refresh(page(id))).failed,1);
  assert.ok(app.rows().every(r=>r.downloadId===undefined));
});

test('the shared queue budget preserves open tabs and can reclaim a closed tab’s transferred frame',async()=>{
  const pending = Array.from({length:256},(_,i)=>({
    ...row(i<128 ? 1 : 2),frameName:i+'.pcd',phase:'submitted',result:{state:'complete',jobId:'local-'+i}
  }));
  const app=fixture(pending);
  assert.equal(await app.queue.offer(page(3),event(3)),'limit');
  assert.equal((await app.queue.refresh({...page(3),frameLimit:true})).limited,true);
  assert.equal((await app.queue.refresh(page(1))).imported,128);
  const afterClose=fixture(pending,[],[1,3]);
  assert.equal(await afterClose.queue.offer(page(3),event(3)),true);
  assert.equal((await afterClose.queue.refresh(page(1))).imported,128);
  assert.equal((await afterClose.queue.refresh(page(3))).seen,1);
});

test('legacy rows lacking a trustworthy source tab are not attributed to a matching record',async()=>{
  const app=fixture([{...row(undefined),phase:'submitted',result:{state:'complete',jobId:'local-7'}}]);
  assert.equal(await app.queue.refresh(page(1)),null);
  assert.equal(await app.queue.offer(page(1),event(1)),true);
  assert.equal((await app.queue.refresh(page(1))).imported,0);
});

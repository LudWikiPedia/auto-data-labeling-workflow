const test = require('node:test');
const assert = require('node:assert/strict');
const {archive,install,editorContext} = require('./background.js');
const site = 'http://9.20.7.7:8070';
const hall = site + '/#/task-panel/task-panel-list';
const signed = site + '/package/23264.zip?signature=a%2Bb';
function event(fields = {}) {
  return {url:signed,requestId:'request',timeStamp:1000,tabId:1,initiator:site,type:'xmlhttprequest',
    method:'GET',statusCode:200,responseHeaders:[{name:'Content-Type',value:'application/zip'}],...fields};
}
function fake(transfer) {
  const listener = () => ({addListener(fn){this.send = fn;}});
  const items = [], requests = [], ext = 'chrome-extension://id/';
  let now = 1000;
  function store() {
    const data = {};
    return {
      get:async keys=>structuredClone(keys == null ? data : Object.fromEntries([].concat(keys).filter(k=>k in data).map(k=>[k,data[k]]))),
      set:async values=>Object.assign(data,structuredClone(values)),
      remove:async keys=>{for(const key of [].concat(keys)) delete data[key];}
    };
  }
  let currentWindow=1;
  const activeByWindow=new Map([[1,1]]), tabs=new Map([[1,{id:1,windowId:1,url:hall}]]);
  function observeTab(tab,url) {
    const props={windowId:1,...tabs.get(tab.id),...tab};
    if(url!==undefined) props.url=url;
    tabs.set(tab.id,props);
  }
  function activate(id) {
    const tab=tabs.get(id);
    if(!tab) throw Error('Unknown fixture tab '+id);
    currentWindow=tab.windowId; activeByWindow.set(currentWindow,id);
  }
  const api = {storage:{local:store(),session:store()},
    runtime:{id:'id',getURL:file=>ext+file,onMessage:listener()},
    tabs:{onCreated:listener(),onRemoved:listener(),onUpdated:listener(),
      get:async id=>{if(!tabs.has(id)) throw Error('Tab not found');const tab=tabs.get(id);return {...tab,active:activeByWindow.get(tab.windowId)===id};},
      query:async ({active,currentWindow:current,lastFocusedWindow,windowId})=>[...tabs.values()].filter(t=>(!active || activeByWindow.get(t.windowId)===t.id) &&
        (!(current || lastFocusedWindow) || t.windowId===currentWindow) && (windowId==null || windowId===t.windowId))},
    webRequest:{onBeforeRequest:listener(),onHeadersReceived:listener(),onCompleted:listener(),onErrorOccurred:listener()},
    downloads:{onCreated:listener(),onChanged:listener(),search:async opts=>structuredClone(items.filter(item=>opts.id !== undefined ? item.id === opts.id : item.url === opts.url)),
      download:async req=>{requests.push(req);const id=7+requests.length-1; items.push({id,url:req.url,startTime:new Date(now).toISOString(),state:'in_progress'}); return id;}}};
  let flush = install(api,()=>now,transfer);
  const send = (msg,sender)=>new Promise(resolve=>{if (!api.runtime.onMessage.send({tool:'sgm-pack',...msg},{id:'id',...sender},resolve)) resolve(null);});
  const arm = (override={},extra={})=>send({action:'arm',packetId:'23264',...extra},{frameId:0,url:hall,tab:{id:1},...override});
  const openEditor = async sender=>{observeTab(sender.tab,sender.url);activate(sender.tab.id);return send({action:'editorReady'},sender);};
  const popup = (action,tabId=activeByWindow.get(currentWindow),sender={url:ext+'popup.html'})=>send({action,tabId},sender);
  const status = id=>{if(id!==undefined && tabs.has(id)) activate(id);return popup('status',id);};
  const emit = async (channel,data)=>{
    if(channel===api.tabs.onCreated) {observeTab(data);activate(data.id);}
    if(channel===api.tabs.onRemoved) tabs.delete(data);
    if(channel===api.webRequest.onHeadersReceived) api.webRequest.onBeforeRequest.send(data);
    channel.send(data);await flush();
  };
  return {api,arm,status,popup,openEditor,activate,send,emit,items,requests,clock:value=>{now=value;},restart:()=>{flush=install(api,()=>now,transfer);}};
}
test('accepts observed archive metadata and rejects nonarchives, partial or error replies, unrelated origins and submissions',()=>{
  assert.equal(archive(event()),'zip');
  assert.equal(archive(event({url:site+'/file',responseHeaders:[{name:'content-disposition',value:"attachment; filename*=UTF-8''%E9%A2%98%E5%8C%85.7z"}]})),'7z');
  for(const details of [{url:'http://9.20.7.7:999/'+ 'a.zip'},{method:'POST'},{statusCode:206},{statusCode:302},{statusCode:403},{url:site+'/static/assets.zip'},
    {url:site+'/p/0.pcd',responseHeaders:[]},{responseHeaders:[{name:'content-type',value:'text/html; charset=UTF-8'}]}]) assert.equal(archive(event(details)),'');
});
test('expiry, explicit binding and protected popup only',async()=>{
  const app = fake();
  assert.equal(await app.arm({frameId:2}),null);
  assert.equal(await app.arm({url:site+'/#/login'}),null);
  await app.api.storage.local.set({boundPage:''});
  assert.equal(await app.arm(),null);
  await app.api.storage.local.set({boundPage:'#/task-panel/task-panel-list'});
  assert.equal((await app.arm()).state,'armed');
  assert.equal(await app.popup('status',1,{url:hall,tab:{id:1}}),null);
  await app.emit(app.api.webRequest.onCompleted,event({url:site+'/frame/1.pcd'}));
  await app.emit(app.api.webRequest.onCompleted,event({type:'image',url:site+'/frame/1.jpg'}));
  app.clock(121001);assert.equal((await app.status()).state,'timeout');
  assert.equal((await app.status()).pointRequests,1);
  assert.equal((await app.status()).imageRequests,1);
});
test('only a successful XHR in armed tabs starts one download across worker restarts; validates completed browser record',async()=>{
  const app = fake(), network = app.api.webRequest;
  await app.arm();
  await app.emit(network.onHeadersReceived,event({tabId:13}));
  await app.emit(network.onCompleted,event({tabId:13}));
  await app.emit(network.onHeadersReceived,event({initiator:'https://other.example'}));
  assert.equal((await app.status()).state,'armed');
  await app.emit(app.api.tabs.onCreated,{openerTabId:1,id:4});
  await app.openEditor(doc);
  const child = event({tabId:4});
  await app.emit(network.onHeadersReceived,child);
  assert.equal((await app.status()).state,'loading');
  app.restart();
  await app.emit(network.onCompleted,child);await app.emit(network.onCompleted,child);
  assert.equal(app.requests.length,1);
  assert.equal(app.requests[0].url,signed);
  assert.equal((await app.status()).state,'saving');
  Object.assign(app.items[0],{state:'complete',filename:'C:/Downloads/task-23264.zip',mime:'text/html',fileSize:123,exists:true});
  await app.emit(app.api.downloads.onChanged,{id:7,state:{current:'complete'}});
  assert.equal((await app.status()).state,'unverified');
  app.items[0].mime = 'application/zip';
  await app.emit(app.api.downloads.onChanged,{id:7,state:{current:'complete'}});
  assert.equal((await app.status()).state,'complete');
});
test('direct navigation observes native download without replaying the request; an interrupted XHR is never replayed',async()=>{
  const app = fake(), network = app.api.webRequest;
  await app.arm();
  const direct = event({type:'main_frame'});
  await app.emit(network.onHeadersReceived,direct);await app.emit(network.onCompleted,direct);
  assert.equal((await app.status()).state,'native');
  app.items.push({id:30,url:signed,state:'complete',filename:'23264.zip',mime:'application/zip',exists:true,fileSize:500,startTime:new Date(1050).toISOString()});
  await app.emit(app.api.downloads.onCreated,app.items[0]);
  assert.equal((await app.status()).state,'complete');assert.equal(app.requests.length,0);
  await app.arm();await app.emit(network.onHeadersReceived,event());await app.emit(network.onErrorOccurred,event());
  assert.equal((await app.status()).state,'failed');assert.equal(app.requests.length,0);
});
test('another packet clicked in the same tab before any archive is identified stops the ambiguous capture',async()=>{
  const app = fake();
  await app.arm();
  const response = await new Promise(resolve => app.api.runtime.onMessage.send({tool:'sgm-pack',action:'arm',packetId:'4477'},
      {id:'id',frameId:0,url:hall,tab:{id:1}},resolve));
  assert.equal(response,null);
  assert.equal((await app.status()).state,'ambiguous');
  await app.emit(app.api.webRequest.onHeadersReceived,event());await app.emit(app.api.webRequest.onCompleted,event());
  assert.equal(app.requests.length,0);
});
test('click time precedes service worker message dispatch and storage reads, but replay cannot predate the click',async()=>{
  const app = fake(), network = app.api.webRequest;
  app.clock(9000);
  assert.equal(await app.arm({}, {clickAt:3999}),null);
  assert.equal(await app.arm({}, {clickAt:9001}),null);
  const original = app.api.storage.local.get;
  app.api.storage.local.get = async key => {app.clock(9500); return original(key);};
  assert.equal((await app.arm({}, {clickAt:8900})).state,'armed');
  await app.emit(network.onHeadersReceived,event({timeStamp:8899}));
  assert.equal((await app.status()).state,'armed');
  const fast = event({timeStamp:8901,requestId:'fast'});
  await app.emit(network.onHeadersReceived,fast); await app.emit(network.onCompleted,fast);
  assert.equal(app.requests.length,1);
});

const editor=site+'/tool/pc/?cHJvamVjdElkJTNENjAmcmVjb3JkSWQlM0QzMzg0MSZzdGF0dXMlM0RBbm5vdGF0ZSZwcm9jZXNzSW5zdGFuY2VJZCUzRHVuZGVmaW5lZCZ0YXNrRGVmaW5pdGlvbktleSUzRGFubm90YXRlJmRhdGFzZXRJZCUzRDYxOTAy';
const context={projectId:'60',recordId:'33841',datasetId:'61902'};
const doc = {url:editor,frameId:0,tab:{id:4},documentId:'current'};
test('strictly parses real editor URL locally and distinguishes job record from unobserved hall packet',async()=>{
  assert.deepEqual(editorContext(editor),context);
  for(const bad of [editor.replace('8070','8071'),editor.replace('/tool/pc/','/tool/other/'),editor+'%26xxx',site+'/tool/pc/?'+btoa('projectId%3D60&recordId%3D1&recordId%3D2&datasetId%3D3&status%3DAnnotate&taskDefinitionKey%3Dannotate')]) assert.equal(editorContext(bad),null);
  const app=fake();
  assert.equal(await app.send({action:'editorReady'},{...doc,frameId:1}),null);
  await app.openEditor(doc);
  assert.equal((await app.status()).packetId,null);
  assert.deepEqual((await app.status()).editor,context);
  const req=event({tabId:4,documentId:'current'});
  await app.emit(app.api.webRequest.onHeadersReceived,req);await app.emit(app.api.webRequest.onCompleted,req);
  assert.equal(app.requests[0].filename,'SGM-packets/project-60-record-33841-dataset-61902.zip');
});
test('only fresh hall clicks are linked to confirmed editor in that tab or its directly opened tab',async()=>{
  const fresh=fake();await fresh.arm();await fresh.emit(fresh.api.tabs.onCreated,{id:4,openerTabId:1});await fresh.openEditor(doc);
  assert.equal((await fresh.status()).packetId,'23264');assert.deepEqual((await fresh.status()).editor,context);
  const wrongDoc=event({tabId:4,documentId:'other'});await fresh.emit(fresh.api.webRequest.onHeadersReceived,wrongDoc);assert.equal((await fresh.status()).state,'armed');
  const stale=fake();await stale.arm();stale.clock(20000);await stale.openEditor({...doc,tab:{id:1}});
  assert.equal((await stale.status()).packetId,null);assert.deepEqual((await stale.status()).editor,context);
});
test('verified download ticket contains only local file metadata, is submitted once, and reports local job completion',async()=>{
  const tickets=[];
  const app=fake({submit:async ticket=>{tickets.push(ticket);return {jobId:'local-123',state:'queued'};},status:async()=>({state:'complete'})});
  await app.openEditor(doc);
  const req=event({tabId:4,documentId:'current'});
  await app.emit(app.api.webRequest.onHeadersReceived,req);await app.emit(app.api.webRequest.onCompleted,req);
  Object.assign(app.items[0],{state:'complete',filename:'C:/Downloads/SGM-packets/example.zip',mime:'application/zip',fileSize:982,exists:true});
  await app.emit(app.api.downloads.onChanged,{id:7,state:{current:'complete'}});await app.emit(app.api.downloads.onChanged,{id:7,state:{current:'complete'}});
  assert.deepEqual(tickets,[{kind:'archive',packetId:null,...context,downloadId:7,filename:'C:/Downloads/SGM-packets/example.zip',fileSize:982,expectedBytes:982,ext:'zip'}]);
  assert.equal((await app.status()).transfer.state,'complete');
});
test('PCD fallback is opt-in, only follows successful full top-level editor-origin PCD GETs and excludes pictures, HTML, scope mismatch, failures and duplicates',async()=>{
  let on=false;const tickets=[];
  const app=fake({enabled:async()=>on,submit:async ticket=>{tickets.push(ticket);return {jobId:'partial-1',state:'queued'};},status:async()=>({state:'complete'})});
  await app.openEditor(doc);
  const req=event({tabId:4,frameId:0,documentId:'current',url:site+'/pointCloud/1785750051.200.pcd?sig=example',responseHeaders:[{name:'Content-Type',value:'application/octet-stream'}]});
  async function offer(overrides={}) {
    const item={...req,...overrides};await app.emit(app.api.webRequest.onBeforeRequest,item);await app.emit(app.api.webRequest.onCompleted,item);
  }
  await offer();assert.equal(app.requests.length,0);
  on=true;
  for (const bad of [{frameId:1},{documentId:'another'},{tabId:6},{initiator:'https://other.example'},{statusCode:206},{method:'POST'},{url:site+'/photo.jpg'},{responseHeaders:[{name:'content-type',value:'text/html'}]}]) await offer(bad);
  assert.equal(app.requests.length,0);
  await offer();await offer({url:req.url.replace('example','renewed')});
  assert.equal(app.requests.length,1);assert.equal(app.requests[0].filename,'SGM-packets/frame-60-33841-61902-1785750051.200.pcd');
  Object.assign(app.items[0],{state:'complete',filename:'C:/Downloads/'+app.requests[0].filename,mime:'application/octet-stream',fileSize:742,exists:true});
  await app.emit(app.api.downloads.onChanged,{id:7,state:{current:'complete'}});
  const info=await app.status();
  assert.equal(tickets.length,1);assert.equal(tickets[0].kind,'pcd');assert.equal(tickets[0].frameName,'1785750051.200.pcd');
  assert.equal(tickets[0].recordId,'33841');assert.equal(tickets[0].packetId,null);assert.equal(tickets[0].url,undefined);
  assert.equal(info.partialFrames.imported,1);assert.equal(info.partialFrames.seen,1);assert.equal(info.state,'armed');assert.equal(info.downloadId,undefined);
});
test('archive observation expiration still allows later frames of the active editor document; closing tab stops subsequent capture',async()=>{
  const app=fake({enabled:async()=>true}),network=app.api.webRequest;
  await app.openEditor(doc);
  app.clock(181000);
  assert.equal((await app.status()).state,'timeout');
  const late=event({timeStamp:181000,frameId:0,tabId:4,documentId:'current',url:site+'/data/21.pcd',responseHeaders:[]});
  await app.emit(network.onBeforeRequest,late);await app.emit(network.onCompleted,late);
  assert.equal(app.requests.length,1);
  await app.emit(app.api.tabs.onRemoved,4);
  assert.equal(await app.status(4),null);
  const next={...late,url:site+'/data/22.pcd'};
  await app.emit(network.onBeforeRequest,next);await app.emit(network.onCompleted,next);
  assert.equal(app.requests.length,1);
});

function otherEditor(tabId=5,windowId=1) {
  const params=atob(editor.split('?')[1]).replace('recordId%3D33841','recordId%3D18969');
  return {url:site+'/tool/pc/?'+btoa(params),frameId:0,tab:{id:tabId,windowId},documentId:'doc-18969'};
}

function frameRequest(sender,name) {
  return event({tabId:sender.tab.id,frameId:0,documentId:sender.documentId,url:site+'/frames/'+name+'.pcd',
    requestId:sender.documentId+'-'+name,responseHeaders:[{name:'content-type',value:'application/octet-stream'}]});
}

async function observeFrame(app,sender,name) {
  const request=frameRequest(sender,name);
  await app.emit(app.api.webRequest.onBeforeRequest,request);
  await app.emit(app.api.webRequest.onCompleted,request);
}

async function finishDownload(app,index,mime) {
  const item=app.items[index];
  Object.assign(item,{state:'complete',filename:'C:/Downloads/'+app.requests[index].filename,mime,fileSize:742,exists:true});
  await app.emit(app.api.downloads.onChanged,{id:item.id,state:{current:'complete'}});
}

for(const otherWindow of [1,2]) {
  test('parallel editor tabs keep record, frame counters and retries separate (second window '+otherWindow+')',async()=>{
    const tickets=[];
    let accept=false;
    const app=fake({enabled:async()=>true,submit:async ticket=>{
      tickets.push(ticket);
      if(!accept) throw Error('fixture bridge temporarily unavailable');
      return {jobId:'job-'+ticket.recordId,state:'complete'};
    }});
    const second=otherEditor(5,otherWindow);
    await app.openEditor(second);await app.openEditor(doc);
    await observeFrame(app,doc,'shared-name');await observeFrame(app,second,'shared-name');
    assert.equal(app.requests.length,2);
    await finishDownload(app,1,'application/octet-stream');await finishDownload(app,0,'application/octet-stream');
    assert.deepEqual(tickets.map(t=>t.recordId),['18969','33841']);
    app.restart();
    app.activate(4);
    const first=await app.status();
    assert.equal(first.editor.recordId,'33841');assert.equal(first.partialFrames.failed,1);assert.equal(first.partialFrames.seen,1);
    accept=true;
    assert.equal((await app.popup('retryImport')).partialFrames.imported,1);
    assert.deepEqual(tickets.map(t=>t.recordId),['18969','33841','33841']);
    app.activate(5);
    const other=await app.status();
    assert.equal(other.editor.recordId,'18969');assert.equal(other.partialFrames.failed,1);assert.equal(other.partialFrames.imported,0);
    await app.emit(app.api.tabs.onRemoved,4);
    assert.equal(await app.status(4),null);assert.equal((await app.status(5)).editor.recordId,'18969');
    assert.equal(await app.send({action:'status'},{url:'chrome-extension://id/popup.html'}),null);
  });
}

test('same record in two tabs reports only frames observed there; repeat observations in one tab are deduplicated',async()=>{
  const app=fake({enabled:async()=>true,submit:async t=>({jobId:'job-'+t.frameName,state:'complete'})});
  const second={...doc,tab:{id:5},documentId:'another-copy'};
  await app.openEditor(doc);await app.openEditor(second);
  await observeFrame(app,doc,'left');await observeFrame(app,doc,'both');
  await finishDownload(app,0,'application/octet-stream');await finishDownload(app,1,'application/octet-stream');
  assert.equal((await app.status(5)).partialFrames?.seen || 0,0);
  await observeFrame(app,second,'both');await observeFrame(app,second,'both');await observeFrame(app,second,'right');
  assert.equal(app.requests.length,4);
  await finishDownload(app,2,'application/octet-stream');await finishDownload(app,3,'application/octet-stream');
  for(const id of [4,5]) {
    const state=await app.status(id);
    assert.equal(state.partialFrames.seen,2);assert.equal(state.partialFrames.imported,2);
  }
});

test('a tab navigating to a new record ignores late responses from the previous document',async()=>{
  const app=fake({enabled:async()=>true}),network=app.api.webRequest;
  await app.openEditor(doc);
  const old=frameRequest(doc,'old');await app.emit(network.onBeforeRequest,old);
  const replacement=otherEditor(4);
  await app.openEditor(replacement);
  await app.emit(network.onCompleted,old);
  assert.equal(app.requests.length,0);
  await observeFrame(app,replacement,'new');
  assert.equal(app.requests.length,1);assert.match(app.requests[0].filename,/18969/);
  assert.equal((await app.status(4)).editor.recordId,'18969');
});

test('simultaneous editor ZIP fetches at identical URLs assign completed downloads by their browser IDs',async()=>{
  const tickets=[];
  const app=fake({submit:async t=>{tickets.push(t);return {jobId:'job-'+t.recordId,state:'complete'};}});
  const second=otherEditor(),network=app.api.webRequest;
  await app.openEditor(doc);await app.openEditor(second);
  const left=event({tabId:4,documentId:doc.documentId,requestId:'zip-a'});
  const right=event({tabId:5,documentId:second.documentId,requestId:'zip-b'});
  await app.emit(network.onHeadersReceived,left);await app.emit(network.onHeadersReceived,right);
  await app.emit(network.onCompleted,left);await app.emit(network.onCompleted,right);
  assert.equal(app.requests.length,2);
  app.restart();await finishDownload(app,1,'application/zip');await finishDownload(app,0,'application/zip');
  assert.deepEqual(tickets.map(t=>[t.recordId,t.downloadId]),[['18969',8],['33841',7]]);
  assert.equal((await app.status(4)).downloadId,7);assert.equal((await app.status(5)).downloadId,8);
});

test('upgrading a live singleton capture attaches it to its owning tab only',async()=>{
  const app=fake();
  await app.api.storage.session.set({taskPackageCapture:{editor:context,state:'armed',start:1000,deadline:121000,
    editorTab:4,tabId:4,documentId:doc.documentId,pointRequests:3,message:'fixture capture'}});
  await app.emit(app.api.tabs.onCreated,{id:4,url:editor});
  await app.emit(app.api.tabs.onCreated,{id:5,url:otherEditor().url});
  assert.equal(await app.status(5),null);
  const previous=await app.status(4);assert.deepEqual(previous.editor,context);assert.equal(previous.pointRequests,3);
});

test('a stale popup cannot display or retry the inactive tab or a previous page URL',async()=>{
  const app=fake();
  const second=otherEditor(),popupSender={url:'chrome-extension://id/popup.html'};
  await app.openEditor(doc);await app.openEditor(second);
  for(const action of ['status','retryImport']) {
    assert.equal(await app.send({action,tabId:4,pageUrl:doc.url},popupSender),null);
    assert.equal(await app.send({action,tabId:5,pageUrl:doc.url},popupSender),null);
    const current=await app.send({action,tabId:5,pageUrl:second.url},popupSender);
    assert.equal(current.editor.recordId,'18969');
  }
});

test('completing a queued download after its tab changed record preserves the original archive ownership',async()=>{
  const tickets=[],app=fake({submit:async t=>{tickets.push(t);return {jobId:'j',state:'complete'};}});
  const network=app.api.webRequest;
  await app.openEditor(doc);
  const old=event({tabId:4,documentId:doc.documentId,requestId:'previous-archive'});
  await app.emit(network.onHeadersReceived,old);await app.emit(network.onCompleted,old);
  await app.openEditor(otherEditor(4));app.restart();
  await finishDownload(app,0,'application/zip');
  assert.deepEqual(tickets.map(t=>t.recordId),['33841']);
  const current=await app.status(4);
  assert.equal(current.editor.recordId,'18969');assert.equal(current.downloadId,undefined);assert.equal(current.transfer,undefined);
});

test('identical native downloads without an identifying tab are not assigned to either record',async()=>{
  const tickets=[],app=fake({submit:async t=>{tickets.push(t);return {jobId:'j',state:'complete'};}});
  const second=otherEditor(),network=app.api.webRequest;
  await app.openEditor(doc);await app.openEditor(second);
  for(const sender of [doc,second]) {
    const native=event({type:'main_frame',tabId:sender.tab.id,documentId:sender.documentId,requestId:sender.documentId});
    await app.emit(network.onHeadersReceived,native);await app.emit(network.onCompleted,native);
  }
  app.items.push({id:30,url:signed,state:'complete',filename:'23264.zip',mime:'application/zip',exists:true,fileSize:500,startTime:new Date(1050).toISOString()});
  await app.emit(app.api.downloads.onCreated,app.items[0]);
  assert.equal((await app.status(4)).downloadId,undefined);assert.equal((await app.status(5)).downloadId,undefined);assert.equal(tickets.length,0);
  await app.emit(app.api.tabs.onRemoved,5);
  await app.emit(app.api.downloads.onCreated,app.items[0]);
  assert.equal((await app.status(4)).downloadId,undefined);assert.equal(tickets.length,0);
});

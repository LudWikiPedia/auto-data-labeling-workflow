const assert = require('node:assert/strict');
const fs = require('node:fs/promises');
const http = require('node:http');
const os = require('node:os');
const path = require('node:path');
const {setTimeout: delay} = require('node:timers/promises');
const {chromium} = require(process.env.PLAYWRIGHT_PATH || 'C:/Users/98060/AppData/Local/npm-cache/_npx/e41f203b7505f1fb/node_modules/playwright');
const points = Buffer.from('VERSION .7\nFIELDS x y z\nSIZE 4 4 4\nTYPE F F F\nCOUNT 1 1 1\nWIDTH 1\nHEIGHT 1\nVIEWPOINT 0 0 0 1 0 0 0\nPOINTS 1\nDATA binary\n','ascii');
const sample = Buffer.concat([points, Buffer.from(new Float32Array([1,2,3]).buffer)]);
async function listen(server) {
  await new Promise((resolve,reject)=>server.once('error',reject).listen(0,'127.0.0.1',resolve));
  return 'http://127.0.0.1:'+server.address().port;
}
async function until(check, label) {
  const deadline = Date.now()+20000;
  do {if (await check()) return; await delay(150);} while(Date.now()<deadline);
  throw Error('Timed out: '+label);
}
async function run() {
  const live = process.argv[2]==='--live-spec' ? JSON.parse(await fs.readFile(process.argv[3],'utf8')) : null;
  if (live) {
    assert.match(live.bridge,/^http:\/\/127\.0\.0\.1:\d+$/);
    for(const key of ['downloads','sourcePcd','extension','result']) assert.ok(path.isAbsolute(live[key]),key);
    assert.match(live.extensionKey,/^[A-Za-z0-9+/=]+$/);
    assert.ok(typeof live.token==='string' && live.token.length>8);
  }
  const record=String(live?.recordId || '33841'),project=String(live?.projectId || '60'), data=String(live?.sourceDatasetId || '61902');
  for (const id of [record,project,data]) assert.match(id,/^[1-9]\d{0,19}$/);
  const frame=live ? await fs.readFile(live.sourcePcd) : sample;
  assert.ok(frame.length<=128*1024*1024);
  const editorRoute=id=>'/tool/pc/?'+Buffer.from('projectId%3D'+project+'&recordId%3D'+id+'&status%3DAnnotate&taskDefinitionKey%3Dannotate&datasetId%3D'+data).toString('base64');
  const rawRoute=editorRoute(record), secondRecord='18969',secondFrame='18969-first.pcd';
  let gets=0, context, worker, extOrigin, launches=0;
  const receipts=[], denied=[], tmp=await fs.mkdtemp(path.join(os.tmpdir(),'sgm-frame-e2e-'));
  const frameName = live ? path.basename(live.sourcePcd) : '1785750051.200.pcd';
  assert.match(frameName,/^[A-Za-z0-9][A-Za-z0-9_.-]{0,100}\.pcd$/i);
  const pcd='/frames/'+frameName+'?temporary=fixture-only';
  const otherPcd='/frames/'+secondFrame+'?temporary=fixture-only';
  const fixture=http.createServer((req,res)=>{
    if(req.url===pcd || (!live && req.url===otherPcd)) {gets++;res.writeHead(200,{'Content-Type':'application/octet-stream','Content-Length':frame.length,'Cache-Control':'no-store'});res.end(frame);}
    else if(req.url===rawRoute || (!live && req.url===editorRoute(secondRecord))) {
      launches++;res.writeHead(200,{'Content-Type':'text/html','Cache-Control':'no-store'});
      const resource=req.url===rawRoute ? pcd : otherPcd;
      res.end('<!doctype html><title>Synthetic editor</title><script>fetch("'+resource+'").then(r=>r.arrayBuffer()).then(b=>document.documentElement.dataset.bytes=b.byteLength)</script>');
    }
    else {res.writeHead(404);res.end();}
  });
  const bridge=http.createServer(async(req,res)=>{
    if(req.headers.origin!==extOrigin || req.headers.authorization!=='Bearer loopback-fixture' || req.method!=='POST' || req.url!=='/v1/jobs') {
      denied.push({method:req.method,url:req.url,originMatched:req.headers.origin===extOrigin});
      res.writeHead(403);res.end();return;
    }
    const chunks=[]; for await(const chunk of req) chunks.push(chunk);
    receipts.push(JSON.parse(Buffer.concat(chunks)));
    res.writeHead(200,{'Content-Type':'application/json'});res.end(JSON.stringify({jobId:'a'.repeat(32),state:'complete'}));
  });
  try {
    const site=await listen(fixture), local=live ? live.bridge : await listen(bridge);
    const dir=live?.extension || path.join(tmp,'extension'),downloads=live?.downloads || path.join(tmp,'downloads'), source=path.resolve(__dirname,'..');
    await fs.mkdir(dir,{recursive:true});await fs.mkdir(downloads,{recursive:true});
    assert.deepEqual(await fs.readdir(dir),[],'extension staging directory must be empty');
    assert.deepEqual(await fs.readdir(downloads),[],'download staging directory must be empty');
    for(const file of await fs.readdir(source,{withFileTypes:true})) {
      if(!file.isFile() || !/\.(js|html|json)$/.test(file.name)) continue;
      let text=await fs.readFile(path.join(source,file.name),'utf8');
      if (live && file.name==='manifest.json') text=JSON.stringify({...JSON.parse(text),key:live.extensionKey});
      await fs.writeFile(path.join(dir,file.name),text.replaceAll('http://127.0.0.1:18767',local).replaceAll('9.20.7.7:8070',site.slice(7)).replaceAll('9.20.7.7','127.0.0.1'));
    }
    context=await chromium.launchPersistentContext(path.join(tmp,'profile'),{
      headless:true,executablePath:process.env.EDGE_PATH || 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe',acceptDownloads:true,downloadsPath:downloads,
      args:['--headless=new','--no-first-run','--disable-background-networking','--disable-sync','--no-proxy-server','--disable-extensions-except='+dir,'--load-extension='+dir,'--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1']
    });
    await context.route(/^https?:\/\//,route=>[site,local].includes(new URL(route.request().url()).origin)?route.continue():route.abort());
    worker=context.serviceWorkers()[0] || await context.waitForEvent('serviceworker',{timeout:15000});
    extOrigin=worker.url().split('/').slice(0,3).join('/');
    await worker.evaluate(token=>chrome.storage.local.set({x1BridgePairing:token}),live?.token || 'loopback-fixture');
    const page=context.pages()[0], cdp=await context.newCDPSession(page);
    await cdp.send('Browser.setDownloadBehavior',{behavior:'allow',downloadPath:downloads,eventsEnabled:true});
    await page.goto(site+rawRoute);
    const liveRow=()=>worker.evaluate(async()=> (await chrome.storage.session.get('observedPcdTransferQueue')).observedPcdTransferQueue?.[0]);
    await until(async()=>live ? /^[0-9a-f]{32}$/.test((await liveRow())?.result?.jobId) : receipts.length>0, 'extension-to-bridge POST');
    const answer=await liveRow();
    const item=await worker.evaluate(async()=> (await chrome.downloads.search({}))[0]);
    const result=live ? {packetId:answer.packetId,recordId:answer.editor.recordId,projectId:answer.editor.projectId,sourceDatasetId:answer.editor.datasetId,
      kind:'pcd',frameName:answer.frameName,expectedBytes:item.fileSize,downloadPath:item.filename}:receipts[0];
    assert.equal(result.packetId,null);assert.equal(result.recordId,record);assert.equal(result.projectId,project);assert.equal(result.sourceDatasetId,data);
    assert.equal(result.kind,'pcd');assert.equal(result.frameName,frameName);assert.equal(result.expectedBytes,frame.length);
    assert.ok(!JSON.stringify(result).includes('fixture-only') && !JSON.stringify(result).includes('http://'));
    assert.ok(path.resolve(result.downloadPath).startsWith(path.resolve(downloads)+path.sep));
    assert.deepEqual(await fs.readFile(result.downloadPath),frame);
    const relative=path.relative(downloads,result.downloadPath).split(path.sep).join('/');
    if(!live) assert.equal(relative, result.relativePath);
    assert.ok(relative===frameName || relative==='SGM-packets/frame-'+project+'-'+record+'-'+data+'-'+frameName);
    assert.equal(gets,2);
    if(!live) {
      const secondPage=await context.newPage();
      await secondPage.goto(site+editorRoute(secondRecord));
      await until(()=>receipts.length===2,'second tab submitting its own point cloud');
      assert.deepEqual(receipts.map(r=>[r.recordId,r.frameName]),[[record,frameName],[secondRecord,secondFrame]]);
      assert.deepEqual(await fs.readFile(receipts[1].downloadPath),frame);
      assert.equal(gets,4);
    }
    await page.reload();
    await until(async()=>Number(await page.locator('html').getAttribute('data-bytes'))===frame.length,'reload original frame');
    await delay(1200);assert.equal(gets,live?3:5);assert.equal(launches,live?2:3);if(!live) assert.equal(receipts.length,2);assert.equal(denied.length,0);
    const files=await worker.evaluate(async()=> (await chrome.downloads.search({})).filter(item=>item.state==='complete').length);
    assert.equal(files,live?1:2);
    const count=await worker.evaluate(async()=> Object.keys(await chrome.storage.local.get(null)).filter(k=>k.startsWith('x1Receipt:')).length);
    assert.equal(count,live?1:2);
    const report={verifiedBytes:frame.length,editorLoads:launches,pageAndDownloadGets:gets,files,receipts:count,matchedOrigin:true,sourceRecord:result.recordId,packetId:result.packetId,jobId:answer?.result?.jobId,relative};
    if(live) await fs.writeFile(live.result,JSON.stringify(report),{flag:'wx'});
    console.log(JSON.stringify(report));
  } catch(error) {
    const observed=worker ? await worker.evaluate(async()=>({capture:(await chrome.storage.session.get('taskPackageCapturesByTab')).taskPackageCapturesByTab,
      frames:(await chrome.storage.session.get('observedPcdTransferQueue')).observedPcdTransferQueue})).catch(()=>null) : null;
    console.error(JSON.stringify({gets,launches,denied,receipts:receipts.length,observed}));throw error;
  } finally {
    if(context) await context.close();
    await Promise.all([fixture,bridge].filter(s=>s.listening).map(s=>new Promise(resolve=>s.close(resolve))));
    if(path.dirname(path.resolve(tmp))===path.resolve(os.tmpdir()) && /^sgm-frame-e2e-[A-Za-z0-9]+$/.test(path.basename(tmp))) await fs.rm(tmp,{recursive:true,force:true,maxRetries:3,retryDelay:250});
  }
}
run().catch(err=>{console.error(err.message);process.exitCode=1;});

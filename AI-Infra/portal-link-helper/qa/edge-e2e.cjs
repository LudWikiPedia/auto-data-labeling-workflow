const assert = require('node:assert/strict');
const fs = require('node:fs/promises');
const path = require('node:path');
const os = require('node:os');
const http = require('node:http');
const {setTimeout: delay} = require('node:timers/promises');
const playwright = require(process.env.PLAYWRIGHT_PATH || 'C:/Users/98060/AppData/Local/npm-cache/_npx/e41f203b7505f1fb/node_modules/playwright');

const zip = Buffer.from('UEsDBBQAAAAAACy2dl3vEkSGGQAAABkAAAAOAAAAYW5ub3RhdGlvbi50eHRsb2NhbC1vbmx5IHBhY2tldCBmaXh0dXJlUEsBAhQAFAAAAAAALLZ2Xe8SRIYZAAAAGQAAAA4AAAAAAAAAAAAAAIABAAAAAGFubm90YXRpb24udHh0UEsFBgAAAAABAAEAPAAAAEUAAAAAAA==','base64');
async function until(check, duration = 18000) {
  const end = Date.now() + duration;
  do {
    const result = await check();
    if (result) return result;
    await delay(180);
  } while (Date.now() < end);
  throw Error('Timed out waiting for the local fixture');
}
async function run() {
  const inputs = path.resolve(__dirname, '..');
  const tmp = await fs.mkdtemp(path.join(os.tmpdir(), 'sgm-edge-test-'));
  const downloads = path.join(tmp, 'downloads');
  const extension = path.join(tmp, 'extension');
  const collisions = new Map();
  let context, diagnose, stage = 'launch';
  const server = http.createServer((req,res) => {
    const requested = new URL(req.url, 'http://localhost');
    if (/^\/samples\/(xhr|native)\.zip$/.test(requested.pathname)) {
      collisions.set(requested.pathname, 1 + (collisions.get(requested.pathname) || 0));
      res.writeHead(200, {'Content-Type':'application/zip','Content-Disposition':'attachment; filename="'+path.basename(requested.pathname)+'"', 'Cache-Control':'no-store','Content-Length':zip.length});
      res.end(zip);
    } else if (requested.pathname === '/') {
      const mode = requested.searchParams.get('mode') === 'native' ? 'native' : 'xhr';
      const packetId = mode === 'native' ? 23265 : 23264;
      res.writeHead(200,{'Content-Type':'text/html; charset=utf-8','Cache-Control':'no-store'});
      res.end('<!doctype html><meta charset="utf-8"><table><thead><tr><th>题包ID</th><th>操作</th></tr></thead><tbody><tr><td>'+packetId+'</td><td><button>去标注</button></td></tr></tbody></table><script>document.querySelector("button").onclick=()=>{const url="/samples/'+mode+'.zip?sample=1";'+(mode==='xhr'?'fetch(url).then(r=>r.arrayBuffer()).then(b=>document.body.dataset.bytes=b.byteLength)':'location.assign(url)')+'}</script>');
    } else { res.writeHead(404); res.end(); }
  });
  try {
    await new Promise((resolve,reject)=>server.once('error', reject).listen(0,'127.0.0.1',resolve));
    const origin = 'http://127.0.0.1:'+server.address().port;
    await Promise.all([fs.mkdir(downloads), fs.mkdir(extension)]);
    const manifest = JSON.parse(await fs.readFile(path.join(inputs,'manifest.json'),'utf8'));
    assert.ok(manifest.background?.service_worker, 'Production worker not ready');
    for (const entry of await fs.readdir(inputs,{withFileTypes:true})) {
      if (!entry.isFile() || !/\.(js|html|json)$/.test(entry.name)) continue;
      const source = await fs.readFile(path.join(inputs,entry.name),'utf8');
      await fs.writeFile(path.join(extension,entry.name),source.replaceAll('9.20.7.7:8070', origin.slice(7)).replaceAll('9.20.7.7','127.0.0.1'));
    }
    context = await playwright.chromium.launchPersistentContext(path.join(tmp,'profile'), {
      executablePath:process.env.EDGE_PATH || 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe',
      headless:true, acceptDownloads:true, downloadsPath:downloads,
      args:['--headless=new','--disable-background-networking','--no-first-run','--no-proxy-server','--disable-sync',
        '--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1','--disable-extensions-except='+extension,'--load-extension='+extension]
    });
    await context.route(/^https?:\/\//, (route) => new URL(route.request().url()).origin === origin ? route.continue() : route.abort());
    const page = context.pages()[0] || await context.newPage();
    const session = await context.newCDPSession(page);
    await session.send('Browser.setDownloadBehavior',{behavior:'allow', downloadPath:downloads, eventsEnabled:true});
    const worker = context.serviceWorkers()[0] || await context.waitForEvent('serviceworker',{timeout:14000});
    const saved = () => worker.evaluate(async () => (await chrome.downloads.search({})).map(({url,state,filename,error,byExtensionId})=>({url,state,filename,error,byExtensionId})));
    await worker.evaluate(() => {
      globalThis.fixtureEvents = [];
      const note = (label, event) => {
        if (new URL(event.url).hostname === '127.0.0.1' && new URL(event.url).pathname.startsWith('/samples/')) {
          globalThis.fixtureEvents.push({label,start:event.timeStamp,kind:event.type,id:event.requestId});
        }
      };
      for (const label of ['onBeforeRequest','onHeadersReceived','onCompleted'])
        chrome.webRequest[label].addListener(event=>note(label,event), {urls:['http://127.0.0.1/*']});
    });
    diagnose = async () => ({stage, gets:Object.fromEntries(collisions), saved:await saved(),
      worker:await worker.evaluate(async()=>({events:globalThis.fixtureEvents, session:await chrome.storage.session.get('taskPackageCapturesByTab')})),
      bodyBytes:await page.locator('body').getAttribute('data-bytes')});
    for(const mode of ['xhr','native']){
      stage = mode + ':page';
      await page.goto(origin+'/?mode='+mode+'#/task-panel/task-panel-list');
      await page.getByText('题包下载助手已就绪', {exact:true}).waitFor({timeout:8000});
      await page.getByRole('button',{name:'去标注'}).click();
      const filePath = '/samples/'+mode+'.zip';
      stage = mode + ':download-record';
      const item = await until(async()=> (await saved()).find(row => new URL(row.url).pathname === filePath && row.state==='complete'));
      stage = mode + ':read-bytes';
      await until(async()=> {try { return zip.equals(await fs.readFile(item.filename)); } catch {return false;} });
      await delay(1200);
      assert.equal((await saved()).filter(row=>new URL(row.url).pathname===filePath).length,1,mode+' duplicate download');
      if(mode==='native') assert.equal(collisions.get(filePath),1,'native download was requested twice');
      if(mode==='xhr') assert.equal(await page.locator('body').getAttribute('data-bytes'),String(zip.length));
      console.log(JSON.stringify({mode,saved:1,length:zip.length,localServerGets:collisions.get(filePath)}));
    }
  } catch (error) {
    if (diagnose) console.error(JSON.stringify(await diagnose().catch(()=>({stage}))));
    throw error;
  } finally {
    try { if(context) await context.close(); }
    finally {
      await new Promise(resolve=>server.close(resolve));
      if(path.dirname(path.resolve(tmp)) === path.resolve(os.tmpdir()) && /^sgm-edge-test-[\w-]+$/.test(path.basename(tmp))) {
        await fs.rm(tmp,{recursive:true,force:true,maxRetries:3,retryDelay:250});
      }
    }
  }
}
run().catch(error=>{console.error(error.message);process.exitCode=1;});

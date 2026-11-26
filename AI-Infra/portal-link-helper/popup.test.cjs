const {test} = require('node:test');
const assert = require('node:assert/strict');
const {readFileSync} = require('node:fs');
const {join} = require('node:path');
const vm = require('node:vm');

const source = readFileSync(join(__dirname,'popup.js'),'utf8');
const pageA = {id:4,url:'http://example.test/tool/pc/?recordA'};
const pageB = {id:8,url:'http://example.test/tool/pc/?recordB'};

function popup() {
  let active = pageA;
  let onStatus;
  const elements = new Map();
  const messages = [];
  function element(id) {
    if (!elements.has(id)) elements.set(id,{value:'',textContent:'',removeAttribute(name){delete this[name];}});
    return elements.get(id);
  }
  const chrome = {
    tabs:{
      query:async() => [active],
      sendMessage:async(tabId) => {
        const page = tabId === pageA.id ? pageA : pageB;
        return {pageUrl:page.url,localPcd:tabId,localZip:0,otherPcd:0,otherZip:0,opaqueFetch:0};
      }
    },
    runtime:{sendMessage:async message => {
      if (message.tool === 'sgm-bridge') return {ok:true,paired:true};
      messages.push(message);
      if (message.action === 'status' && onStatus) onStatus();
      const id = message.tabId;
      return {
        editor:{recordId:id===pageA.id?'33841':'18969'},state:'complete',message:'已加载',
        url:'http://example.test/samples/'+id+'.zip',downloadId:id,
        transfer:{message:'文件 '+id,viewerUrl:'http://127.0.0.1:18090/tool/pc/?datasetId=1&dataId='+id+'&type=readOnly'}
      };
    }}
  };
  const context = vm.createContext({document:{getElementById:element},chrome,URL,setInterval:()=>{}});
  vm.runInContext(source,context);
  return {element,messages,report:()=>vm.runInContext('reportCapture()',context),
    activate:page=>{active=page;},duringStatus:fn=>{onStatus=fn;}};
}

test('popup uses one tab for the record, counters, import, preview and retry',async()=>{
  const p=popup();
  await new Promise(setImmediate);
  for (const [tab,record] of [[pageA,'33841'],[pageB,'18969']]) {
    p.activate(tab);
    await p.report();
    assert.match(p.element('capture').textContent,new RegExp(record));
    assert.match(p.element('evidence').textContent,new RegExp('同站 PCD '+tab.id));
    assert.equal(p.element('importState').textContent,'文件 '+tab.id);
    assert.equal(new URL(p.element('viewer').href).searchParams.get('dataId'),String(tab.id));
    await p.element('retry').onclick();
    const retry = p.messages.filter(message=>message.action==='retryImport').at(-1);
    assert.equal(retry.tabId,tab.id);
    assert.equal(retry.pageUrl,tab.url);
  }
});

test('an in-flight result for the previous tab or document cannot leave a stale link or trigger a retry',async()=>{
  const p=popup();
  await new Promise(setImmediate);
  p.duringStatus(()=>p.activate(pageB));
  await p.report();
  assert.doesNotMatch(p.element('capture').textContent,/33841/);
  assert.equal(p.element('evidence').hidden,true);
  assert.equal(p.element('viewer').href,undefined);
  assert.equal(p.element('show').hidden,true);
  await p.element('retry').onclick();
  assert.equal(p.messages.filter(message=>message.action==='retryImport').length,0);

  p.duringStatus(null);
  p.activate({...pageB,url:pageA.url});
  await p.report();
  assert.equal(p.element('viewer').href,undefined);
  assert.equal(p.element('retry').hidden,true);
  assert.doesNotMatch(p.element('capture').textContent,/18969/);
});

const {test} = require('node:test');
const assert = require('node:assert/strict');
const vm = require('node:vm');
const fs = require('node:fs');
const path = require('node:path');

test('a popup opened immediately after in-tab navigation cannot report old resource counts under a new URL',()=>{
  const origin='http://9.20.7.7:8070', extension='chrome-extension://id/';
  const location={origin,pathname:'/tool/pc/',href:origin+'/tool/pc/?old'};
  let onResources, onMessage, announced=0;
  const window={};window.top=window;
  const runtime={id:'id',getURL:name=>extension+name,
    sendMessage:()=>{announced++;return Promise.resolve();},onMessage:{addListener:fn=>{onMessage=fn;}}};
  class PerformanceObserver {
    constructor(fn){onResources=fn;}
    observe(){}
  }
  vm.runInNewContext(fs.readFileSync(path.join(__dirname,'editor-signal.js'),'utf8'),{
    chrome:{runtime},window,location,URL,PerformanceObserver,performance:{now:()=>50},addEventListener(){},setInterval(){}
  });
  const observe=startTime=>onResources({getEntries:()=>[{name:origin+'/old.pcd',startTime}]});
  function counts() {
    let result;
    onMessage({tool:'sgm-resource-counts'},{id:'id',url:extension+'popup.html'},value=>{result=value;});
    return result;
  }
  observe(10);
  assert.equal(counts().localPcd,1);
  location.href=origin+'/tool/pc/?new';
  const newPage=counts();
  assert.equal(announced,2);
  assert.equal(newPage.pageUrl,location.href);
  assert.equal(newPage.localPcd,0);
  observe(49);
  assert.equal(counts().localPcd,0);
  observe(51);
  assert.equal(counts().localPcd,1);
});

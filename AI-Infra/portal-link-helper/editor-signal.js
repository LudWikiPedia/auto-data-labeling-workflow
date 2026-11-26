'use strict';
(() => {
  if (window.top !== window || location.origin !== 'http://9.20.7.7:8070' || location.pathname !== '/tool/pc/') return;
  let lastUrl, entered = 0;
  const counts = {localPcd:0, otherPcd:0, localZip:0, otherZip:0, opaqueFetch:0};
  function enter() {
    if (location.href === lastUrl) return;
    if (lastUrl) {
      entered = performance.now();
      for (const field of Object.keys(counts)) counts[field] = 0;
    }
    lastUrl = location.href;
    chrome.runtime.sendMessage({tool:'sgm-pack',action:'editorReady'}).catch(() => {});
  }
  enter();
  addEventListener('pageshow', event => { if (event.persisted) chrome.runtime.sendMessage({tool:'sgm-pack',action:'editorReady'}).catch(()=>{}); });
  addEventListener('popstate', enter);
  setInterval(enter,1000);
  if (typeof PerformanceObserver !== 'undefined') {
    const observer = new PerformanceObserver(items => {
      for (const item of items.getEntries()) {
        if (item.startTime < entered) continue;
        let url;
        try {url = new URL(item.name);} catch {continue;}
        if (!/^https?:$/.test(url.protocol)) continue;
        const same = url.origin === location.origin;
        const field = /\.pcd$/i.test(url.pathname) ? (same?'localPcd':'otherPcd')
          : /\.zip$/i.test(url.pathname) ? (same?'localZip':'otherZip')
          : ['fetch','xmlhttprequest'].includes(item.initiatorType) ? 'opaqueFetch' : '';
        if (field) counts[field]++;
      }
    });
    observer.observe({type:'resource',buffered:true});
  }
  chrome.runtime.onMessage.addListener((message,sender,reply) => {
    if (message?.tool === 'sgm-resource-counts' && sender.id === chrome.runtime.id && sender.url === chrome.runtime.getURL('popup.html')) {
      enter();
      reply({...counts,pageUrl:lastUrl});
    }
  });
})();

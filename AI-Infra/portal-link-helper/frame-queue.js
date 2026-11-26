'use strict';
(() => {
  const storageKey = 'observedPcdTransferQueue';
  const portal = 'http://9.20.7.7:8070';
  const group = editor => editor && [editor.projectId,editor.recordId,editor.datasetId].join('-');
  const belongsToPage = (row,state) => Number.isInteger(state.editorTab) && row.editorTab === state.editorTab && group(row.editor) === group(state.editor);
  const finished = value => ['complete','failed','needs_review'].includes(value);
  const failures = value => ['failed','needs_review'].includes(value);
  function create(api, transfer, clock) {
    const load = async () => (await api.storage.session.get(storageKey))[storageKey] || [];
    const save = rows => api.storage.session.set({[storageKey]:rows});
    const enabled = async () => transfer?.enabled && await transfer.enabled() === true;
    const fail = (row,message) => Object.assign(row,{phase:'failed',message});
    async function submit(row,item,rows) {
      const remote = new URL(item.finalUrl || item.url);
      if (remote.origin !== portal || (item.mime && /(?:json|html|image|javascript|xml)/i.test(item.mime)) ||
          item.state !== 'complete' || item.exists === false || !/\.pcd$/i.test(item.filename || '') ||
          !(item.fileSize > 0 && item.fileSize <= 128*1024*1024)) {
        fail(row,'未确认本地 PCD 文件，或单帧大于 128 MiB。'); return;
      }
      row.phase='submitting';
      await save(rows);
      try {
        const answer = await transfer.submit({kind:'pcd',ext:'pcd',frameName:row.frameName,...row.editor,packetId:row.packetId,
          filename:item.filename,downloadId:item.id,fileSize:item.fileSize,expectedBytes:item.fileSize});
        row.result = answer;
        row.phase = answer?.jobId ? 'submitted' : 'failed';
        row.message = answer?.message || '本机导入服务未返回作业编号。';
      } catch {fail(row,'本帧已下载，提交本机导入服务失败。');}
    }
    async function pump(rows, candidates = rows) {
      if (!await enabled()) return;
      let active = rows.filter(row => ['starting','saving'].includes(row.phase)).length;
      for (const row of candidates) {
        if (active >= 2) break;
        if (row.phase !== 'queued') continue;
        row.phase='starting'; row.startedAt=clock(); await save(rows);
        try {
          row.downloadId = await api.downloads.download({url:row.url,filename:'SGM-packets/frame-'+group(row.editor)+'-'+row.frameName,saveAs:false,conflictAction:'uniquify'});
          row.phase='saving'; delete row.url; active++;
          const item = (await api.downloads.search({id:row.downloadId}))[0];
          if (item?.state === 'complete') {await submit(row,item,rows); active--;}
          else if (item?.state === 'interrupted') {fail(row,'浏览器下载中断。'); active--;}
        } catch {fail(row,'浏览器未能保存本帧。');}
        await save(rows);
      }
    }
    async function offer(state,event) {
      if (!await enabled()) return false;
      if (event.type !== 'xmlhttprequest' || event.frameId !== 0 || !state?.editor ||
          !Number.isInteger(state.editorTab) || state.editorTab < 0 || event.tabId !== state.editorTab ||
          event.initiator !== portal || !state.documentId || event.documentId !== state.documentId ||
          event.responseHeaders?.some(h=>(h.name.toLowerCase()==='content-type' && /(?:html|json|xml|javascript|image)/i.test(h.value)) ||
            (h.name.toLowerCase()==='content-length' && Number(h.value)>128*1024*1024))) return false;
      const addr = new URL(event.url);
      if (addr.origin !== portal || /\/(?:assets|static|node_modules)\//i.test(addr.pathname)) return false;
      let frameName;
      try {frameName = decodeURIComponent(addr.pathname.split('/').pop());} catch {return false;}
      if (!/^[A-Za-z0-9][A-Za-z0-9_.-]{0,100}\.pcd$/i.test(frameName)) return false;
      const rows = await load(), here = rows.filter(row => belongsToPage(row,state));
      const existing = here.find(row => row.frameName === frameName);
      if (existing) {
        if (existing.path !== addr.pathname && !existing.conflict) {existing.conflict = true; await save(rows);}
        return false;
      }
      if (here.length >= 128) return 'limit';
      if (rows.length >= 256) {
        const openTabs = new Set((await api.tabs.query({})).map(tab=>tab.id));
        const old = rows.findIndex(row=> (!openTabs.has(row.editorTab) || (row.editorTab===state.editorTab && !belongsToPage(row,state))) &&
          (row.phase==='failed' || (row.phase==='submitted' && row.result?.jobId)));
        if (old < 0) return 'limit';
        rows.splice(old,1);
      }
      rows.push({frameName,path:addr.pathname,url:event.url,editorTab:state.editorTab,editor:state.editor,packetId:state.packetId ?? null,phase:'queued',at:clock()});
      await save(rows); await pump(rows); return true;
    }
    async function changed(id) {
      const rows = await load(), row = rows.find(r => r.downloadId === id && r.phase === 'saving');
      if (!row) return;
      const item = (await api.downloads.search({id}))[0];
      if (item?.state === 'interrupted' || !item) fail(row,'Edge 下载中断或文件已清除。');
      else if (item.state === 'complete' && await enabled()) await submit(row,item,rows);
      await save(rows); await pump(rows);
    }
    async function refresh(state,retry) {
      if (!state?.editor) return null;
      const rows = await load(), here = rows.filter(row=>belongsToPage(row,state));
      if (!here.length && !state.frameLimit) return null;
      let dirty=false;
      if (await enabled()) {
        for (const row of here) {
          if (row.phase==='saving' || (row.phase==='submitting' && row.downloadId!==undefined) ||
              (retry && row.phase==='failed' && row.downloadId!==undefined && !row.result?.jobId)) {
            const item = (await api.downloads.search({id:row.downloadId}))[0];
            if (item?.state === 'complete') {await submit(row,item,rows); dirty=true;}
            else if (!item || item.state==='interrupted') {fail(row,'Edge 下载中断或文件已清除。'); dirty=true;}
          } else if (row.phase==='starting' && row.downloadId===undefined) {
            const candidates = (await api.downloads.search({url:row.url,startedAfter:new Date(row.startedAt ?? row.at).toISOString()}))
              .filter(file=>file.byExtensionId===api.runtime.id && file.url===row.url && !rows.some(other=>other.downloadId===file.id));
            const ambiguous = rows.some(other=>other!==row && other.url===row.url && other.downloadId===undefined && ['starting','failed'].includes(other.phase));
            if (candidates.length===1 && !ambiguous) {row.downloadId=candidates[0].id;row.phase='saving';delete row.url;} else {fail(row,'上次浏览器交接中断，未能确认本帧保存。');}
            dirty=true;
          }
        }
        const pending=here.filter(r=>r.phase==='submitted' && r.result?.jobId && !finished(r.result.state))
          .sort((a,b)=>(a.checked || 0)-(b.checked || 0)).slice(0,2);
        for (const row of pending) {
          if (!transfer.status) break;
          row.checked=clock(); dirty=true;
          try {const answer=await transfer.status(row.result.jobId); if(answer) row.result={...row.result,...answer};} catch {}
        }
        if(dirty) await save(rows);
        if(here.some(row=>row.phase==='queued')) await pump(rows,here);
      }
      const newest = [...here].reverse().find(r=>r.result);
      return {seen:here.length,submitted:here.filter(r=>r.result?.jobId).length,
        imported:here.filter(r=>finished(r.result?.state)&&!failures(r.result.state)).length,
        failed:here.filter(r=>r.phase==='failed'||failures(r.result?.state)).length,
        conflicts:here.filter(r=>r.conflict).length,limited:Boolean(state.frameLimit),last:newest?.result || null};
    }
    return {offer,changed,refresh};
  }
  globalThis.SgmFrameQueue = {create};
  if (typeof module!=='undefined') module.exports = globalThis.SgmFrameQueue;
})();

'use strict';
(() => {
  const endpoint = 'http://127.0.0.1:18767';
  const pairing = 'x1BridgePairing';
  const prefix = 'x1Receipt:';
  const alarm = 'sgm-receipt-retry';
  const recordId = /^[a-f0-9]{32}$/;
  const receiptKey = /^local-(\d+)$/;
  const inFlight = new Map();
  const area = () => chrome.storage.local;
  const get = async key => (await area().get(key))[key];
  const enabled = async () => Boolean(await get(pairing));

  function receipt(ticket) {
    const sourcePath = String(ticket.filename || '');
    const parts = sourcePath.split(/[\\/]/);
    const fileName = parts.at(-1);
    const kind = ticket.kind === 'pcd' ? 'pcd' : 'zip';
    if (!fileName || /[\x00-\x1f*:?"<>|]/.test(fileName) || !(kind === 'pcd' ? /\.pcd$/i : /\.zip$/i).test(fileName))
      throw Error('本机入口仅支持点云 PCD 或 ZIP 题包。');
    if (!/^(?:[A-Za-z]:[\\/]|\/(?!\/))/.test(sourcePath) || parts.includes('..')) throw Error('Edge 未返回明确的本机文件位置。');
    const fields = {kind, fileName, downloadPath:sourcePath, expectedBytes:ticket.expectedBytes ?? ticket.fileSize,
      relativePath:(parts.at(-2)?.toLowerCase() === 'sgm-packets' ? 'SGM-packets/' : '') + fileName,
      packetId:ticket.packetId ?? null, projectId:ticket.projectId, recordId:ticket.recordId,
      sourceDatasetId:ticket.datasetId, frameName:kind === 'pcd' ? ticket.frameName : undefined};
    if (!Number.isSafeInteger(fields.expectedBytes) || fields.expectedBytes <= 0) throw Error('下载文件尚未确认完整。');
    return fields;
  }
  function safeResult(data, fallback) {
    const clean = {state:String(data.state || 'queued'), message:String(data.message || fallback || '').slice(0,400)};
    if (recordId.test(data.jobId)) clean.jobId = data.jobId;
    if (data.viewerUrl) {
      try {
        const url = new URL(data.viewerUrl), dataset = url.searchParams.get('datasetId'), frame = url.searchParams.get('dataId');
        if (url.origin === 'http://127.0.0.1:18090' && url.pathname === '/tool/pc/' && /^\d+$/.test(dataset) && /^\d+$/.test(frame))
          clean.viewerUrl = url.origin + '/tool/pc/?datasetId=' + dataset + '&dataId=' + frame + '&type=readOnly';
      } catch {}
    }
    return clean;
  }
  async function call(path, body, token) {
    let response;
    try {
      response = await fetch(endpoint + path,{method:'POST',cache:'no-store',credentials:'omit',redirect:'error',
        headers:{'Content-Type':'application/json',Authorization:'Bearer ' + token},body:JSON.stringify(body),signal:AbortSignal.timeout(45000)});
    } catch { throw Error('本机导入服务未响应；服务启动后会重试。'); }
    const data = await response.json().catch(() => ({}));
    if (!response.ok) {
      const err = new Error(response.status === 403 || response.status === 401 ? '配对码或扩展 ID 不匹配。' :
        String(data.message || data.error || '本机服务未接收文件（HTTP ' + response.status + '）。').slice(0,300));
      err.permanent = [400,404,409,413,415,422].includes(response.status);
      throw err;
    }
    return data;
  }
  async function deliver(id, force = false) {
    if (inFlight.has(id)) return inFlight.get(id);
    const action = (async () => {
      const key = prefix+id, entry = await get(key), token = await get(pairing);
      if (!entry) return {state:'unknown',message:'找不到这条本地交接记录。'};
      if (recordId.test(entry.result?.jobId) || entry.result?.state === 'failed' || !token || (!force && entry.next > Date.now())) return entry.result;
      try {
        const data = await call('/v1/jobs',entry.payload,token);
        if (!recordId.test(data.jobId)) throw Error('本机服务未返回有效任务编号。');
        entry.result = safeResult(data,'已交给本机 Xtreme1 导入服务。');
        delete entry.payload;
      } catch(error) {
        entry.tries = (entry.tries || 0) + 1;
        entry.next = Date.now()+Math.min(900000,60000*2**Math.min(4,entry.tries-1));
        entry.result = {jobId:'local-'+id,state:error.permanent?'failed':'pending',message:error.message};
      }
      entry.touched = Date.now();
      await area().set({[key]:entry});
      return entry.result;
    })();
    inFlight.set(id,action);
    try { return await action; } finally { inFlight.delete(id); }
  }
  async function submit(ticket) {
    if (!await enabled()) return {state:'unpaired',message:'已保存文件；在扩展中配对本机服务即可自动导入。'};
    if (!Number.isSafeInteger(ticket.downloadId) || ticket.downloadId < 0) throw Error('没有有效的 Edge 下载记录。');
    const id = String(ticket.downloadId), key = prefix+id;
    const old = await get(key);
    if (!old) {
      await area().set({[key]:{payload:receipt(ticket),touched:Date.now(),result:{state:'queued',message:'等待交接本机文件。'}}});
    } else if (old.result?.state === 'failed') {
      old.result = {state:'queued',message:'重新检查下载文件。'}; old.next = 0;
      await area().set({[key]:old});
    }
    await ensureAlarm();
    return deliver(id,true);
  }
  async function status(jobId) {
    const local = receiptKey.exec(String(jobId));
    let id = jobId;
    if (local) {
      const result = await deliver(local[1]);
      if (!recordId.test(result?.jobId)) return result;
      id = result.jobId;
    }
    if (!recordId.test(id)) throw Error('无效任务编号。');
    const token = await get(pairing);
    if (!token) return {state:'unpaired',message:'请先配对本机服务。'};
    return safeResult(await call('/v1/jobs/'+id+'/status',{},token));
  }
  async function ensureAlarm() {
    if (!await chrome.alarms.get(alarm)) await chrome.alarms.create(alarm,{periodInMinutes:1});
  }
  async function drain() {
    if (!await enabled()) return;
    const keys = area().getKeys ? await area().getKeys() : Object.keys(await area().get(null));
    const items = keys.filter(key => key.startsWith(prefix));
    let sent = 0;
    for (const key of items) {
      const entry = await get(key);
      if (!entry) continue;
      if (Date.now()-entry.touched > 30*86400000 && (!entry.payload || entry.result?.state === 'failed')) { await area().remove(key); continue; }
      if (sent >= 12 || !entry.payload || entry.result?.state === 'failed' || entry.next > Date.now()) continue;
      await deliver(key.slice(prefix.length)); sent++;
    }
  }
  globalThis.SgmX1Transfer = {submit,status,enabled};
  if (typeof module !== 'undefined') module.exports = {receipt,safeResult,submit,status,drain,enabled};
  if (typeof chrome === 'undefined' || !chrome.runtime?.id) return;
  chrome.alarms.onAlarm.addListener(item => {if (item.name === alarm) drain().catch(()=>{});});
  const restore = () => enabled().then(on => on && ensureAlarm()).catch(()=>{});
  restore();
  chrome.runtime.onStartup.addListener(restore);
  chrome.runtime.onMessage.addListener((msg,sender,reply) => {
    if (msg?.tool !== 'sgm-bridge' || sender.id !== chrome.runtime.id || sender.url !== chrome.runtime.getURL('popup.html') || sender.tab) return;
    (async () => {
      if (msg.action === 'info') return {ok:true,paired:await enabled()};
      if (msg.action === 'disconnect') { await area().remove(pairing); await chrome.alarms.clear(alarm); return {ok:true,paired:false}; }
      if (msg.action !== 'pair' || !/^[a-zA-Z0-9._~-]{32,160}$/.test(msg.token || '')) throw Error('请输入本机服务显示的完整配对码。');
      const ping = await call('/v1/ping',{},msg.token);
      if (ping.ready !== true) throw Error('本机服务尚未就绪。');
      await area().set({[pairing]:msg.token}); await ensureAlarm(); drain().catch(()=>{});
      return {ok:true,paired:true,xtreme1Ready:ping.xtreme1Ready};
    })().then(reply,error=>reply({ok:false,message:error.message})); return true;
  });
})();

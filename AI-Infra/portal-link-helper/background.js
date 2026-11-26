'use strict';
if (typeof importScripts === 'function') importScripts('bridge-client.js','frame-queue.js','handoff-client.js');
const frameApi = globalThis.SgmFrameQueue || (typeof require === 'function' ? require('./frame-queue.js') : null);
const PORTAL = 'http://9.20.7.7:8070';
const HALL = '#/task-panel/task-panel-list';
const SESSION = 'taskPackageCapturesByTab';
const LEGACY_SESSION = 'taskPackageCapture';
const ARM_MS = 120000;
const LINK_MS = 15000;
const TRANSFER_MS = 1800000;
const suffix = /\.(tar\.gz|tar\.xz|tar\.bz2|zip|7z|rar|tar|tgz|gz|bz2|xz)$/i;
const mimes = {
  'application/zip':'zip','application/x-zip':'zip','application/x-zip-compressed':'zip',
  'application/x-7z-compressed':'7z','application/vnd.rar':'rar','application/x-rar-compressed':'rar',
  'application/x-tar':'tar','application/gzip':'gz','application/x-gzip':'gz',
  'application/x-bzip2':'bz2','application/x-xz':'xz'
};
function portalUrl(value) {
  try { const url = new URL(value); return url.origin === PORTAL && !url.username && !url.password ? url : null; }
  catch { return null; }
}
function editorContext(value) {
  const url = portalUrl(value);
  if (!url || url.pathname !== '/tool/pc/' || !/^\?[A-Za-z0-9+/=_-]{8,2048}$/.test(url.search)) return null;
  try {
    const text = atob(url.search.slice(1).replace(/-/g,'+').replace(/_/g,'/'));
    const entries = text.split('&').map(part => decodeURIComponent(part).split('='));
    if (entries.some(pair => pair.length !== 2) || new Set(entries.map(pair => pair[0])).size !== entries.length) return null;
    const params = Object.fromEntries(entries);
    if (params.status !== 'Annotate' || params.taskDefinitionKey !== 'annotate' ||
        !['projectId','recordId','datasetId'].every(key => /^[1-9]\d{0,19}$/.test(params[key]))) return null;
    return {projectId:params.projectId,recordId:params.recordId,datasetId:params.datasetId};
  } catch { return null; }
}
function extensionOf(value) {
  try { value = decodeURIComponent(value); } catch { return ''; }
  return (suffix.exec(value || '')?.[1] || '').toLowerCase();
}
function archive(details) {
  const url = portalUrl(details.url);
  if (!url || details.method !== 'GET' || details.statusCode !== 200) return '';
  if (/\/(?:assets|static|node_modules)\//i.test(url.pathname)) return '';
  const headers = name => details.responseHeaders?.find(h => h.name.toLowerCase() === name)?.value || '';
  const disposition = headers('content-disposition');
  const filename = /filename\*\s*=\s*(?:UTF-8'[^']*')?([^;\s]+)/i.exec(disposition)?.[1]
    || /filename\s*=\s*(?:"([^"]+)"|([^;\s]+))/i.exec(disposition)?.slice(1).find(Boolean) || '';
  const mime = headers('content-type').split(';')[0].trim().toLowerCase();
  if (mime && !mimes[mime] && !['application/octet-stream','binary/octet-stream','application/download','application/force-download'].includes(mime)) return '';
  return extensionOf(filename) || extensionOf(url.pathname) || mimes[mime] || '';
}
function install(api, clock = Date.now, transfer = globalThis.SgmX1Transfer) {
  const slot = api.storage.session;
  const frames = frameApi.create(api,transfer,clock);
  let queue = Promise.resolve();
  const serial = action => {
    const result = queue.then(action);
    queue = result.catch(() => {});
    return result;
  };
  const validTab = id => Number.isSafeInteger(id) && id >= 0;
  const sameEditor = (a,b) => a && b && ['projectId','recordId','datasetId'].every(key=>a[key] === b[key]);
  let book;
  async function captures() {
    if (book) return book;
    const saved = (await slot.get(SESSION))[SESSION];
    if (saved) return book = saved;
    const legacy = (await slot.get(LEGACY_SESSION))[LEGACY_SESSION];
    const initial = {tabs:{},pending:{}};
    const owner = legacy?.editorTab ?? legacy?.tabId;
    if (validTab(owner)) {
      initial.tabs[owner] = {...legacy,tabId:owner};
      if (legacy.state==='native') initial.tabs[owner].nativeAt = legacy.start;
    }
    await slot.set({[SESSION]:initial,[LEGACY_SESSION]:null});
    return book = initial;
  }
  const read = async tabId => (await captures()).tabs[tabId];
  const write = () => slot.set({[SESSION]:book});
  // A closed or repurposed tab can still have a browser download finishing.
  // Keep its receipt by download ID, never under the new page's state.
  function replace(tabId,state) {
    const previous = book.tabs[tabId];
    if (previous?.state === 'saving' && Number.isInteger(previous.downloadId)) book.pending[previous.downloadId] = previous;
    const now = clock();
    book.unmatchedNative = (book.unmatchedNative || []).filter(claim=>claim.deadline>=now);
    if (previous?.state==='native' && previous.deadline>=now) {
      // Chromium's native DownloadItem can arrive after a tab closes. Keep an
      // unassignable candidate so another tab with the same URL cannot adopt it.
      book.unmatchedNative.push({url:previous.url,nativeAt:previous.nativeAt,deadline:previous.deadline});
    }
    if (state) book.tabs[tabId] = state;
    else delete book.tabs[tabId];
  }
  async function sourceState(tabId) {
    const {tabs} = await captures();
    return tabs[tabId] || Object.values(tabs).find(s=>!s.editor && s.childTab===tabId && active(s));
  }
  const active = state => state && ['armed','loading','native'].includes(state.state) && state.deadline > clock();
  const info = state => !state ? null : {packetId:state.packetId ?? null,editor:state.editor ?? null,state:state.state,message:state.message,url:state.url,downloadId:state.downloadId,transfer:state.transfer,
    pointRequests:state.pointRequests || 0,imageRequests:state.imageRequests || 0,partialFrames:state.partialFrames || null};
  const change = (state, name, message) => Object.assign(state, {state:name,message});
  function saveChange(state,name,message) {
    change(state,name,message);
    return write();
  }
  const isSource = (state, event) => active(state) && (state.editor ? event.tabId === state.editorTab : [state.tabId,state.childTab].includes(event.tabId))
    && (!state.documentId || !event.documentId || state.documentId === event.documentId)
    && event.timeStamp >= state.start && portalUrl(event.url) && (!event.initiator || event.initiator === PORTAL)
    && event.method === 'GET' && ['xmlhttprequest','main_frame','sub_frame','other','image'].includes(event.type);
  function nativeOwner(item) {
    if (item.byExtensionId || !Number.isFinite(Date.parse(item.startTime))) return null;
    const started = Date.parse(item.startTime);
    const states = [...Object.values(book.tabs),...Object.values(book.pending),...(book.unmatchedNative || [])];
    if (states.some(s=>s.downloadId===item.id)) return null;
    // DownloadItem carries no initiating tab. Only adopt a native navigation's
    // download if the observed URL and time identify exactly one capture.
    const matches = states.filter(s=>s.nativeAt !== undefined && s.url===item.url && s.nativeAt<=started && started<=(s.nativeUntil ?? s.deadline));
    return matches.length === 1 && matches[0].state==='native' ? matches[0] : null;
  }
  async function nativeDownload(state) {
    const items = await api.downloads.search({url:state.url,startedAfter:new Date(state.start - 1).toISOString()});
    const matches = items.filter(item=>nativeOwner(item)===state);
    return matches.length===1 ? matches[0] : null;
  }
  async function popupState(msg) {
    const state = await read(msg.tabId);
    if (!state) return null;
    if (api.tabs.get) {
      let tab;
      try {tab = await api.tabs.get(msg.tabId);} catch {return null;}
      if (!tab?.url || tab.active===false || (msg.pageUrl && msg.pageUrl!==tab.url)) return null;
      const url = portalUrl(tab.url);
      if (state.editor ? !sameEditor(state.editor,editorContext(tab.url))
          : !url || url.pathname!=='/' || url.hash.split('?')[0]!==HALL) return null;
    }
    return state;
  }
  async function bindEditor(editor, tabId, start, documentId, navigation = false) {
    const bound = (await api.storage.local.get('boundPage')).boundPage;
    if (bound !== undefined && bound !== HALL) return null;
    const state = await read(tabId);
    const same = sameEditor(state?.editor,editor);
    const hall = Object.values(book.tabs).find(s=>!s.editor && s.packetId && s.state==='armed' &&
      start>=s.start && start-s.start<=LINK_MS && (s.tabId===tabId || s.childTab===tabId));
    if (same && !hall && state.state!=='left' && ((!navigation && (!documentId || !state.documentId || state.documentId===documentId)) ||
        ['saving','complete'].includes(state.state))) {
      if (documentId && state.documentId!==documentId) {state.documentId = documentId; await write();}
      return info(state);
    }
    if (hall && hall.tabId!==tabId) {
      delete hall.childTab;
      change(hall,'opened','题包已在新的标注标签页打开，请在该页查看文件状态。');
    }
    const packetId = hall?.packetId || (same && state.packetId) || null;
    const fresh = {editor,editorTab:tabId,tabId,documentId,packetId,start,deadline:start+ARM_MS,state:'armed',
      message:packetId ? '已关联大厅题包和标注记录，正在等待文件响应。' : '已识别标注记录，等待此页请求文件；尚未关联大厅题包编号。'};
    replace(tabId,fresh);
    await write(); return info(fresh);
  }
  async function handoff(state,item) {
    if (state.state !== 'complete' || !transfer?.submit || state.ext !== 'zip') return;
    if (!(state.packetId || state.editor) || state.ambiguousArchive) return;
    const ticket = {kind:'archive',packetId:state.packetId ?? null,...state.editor,downloadId:item.id,filename:item.filename,fileSize:item.fileSize,expectedBytes:item.fileSize,ext:state.ext};
    state.transfer = {state:'submitting',message:'正在将已保存的文件提交给本机 Xtreme1。'};
    await write();
    try {
      state.transfer = await transfer.submit(ticket);
    } catch {
      state.transfer = {state:'failed',message:'文件已保存，本机导入未确认。检查本机导入服务后可重试。'};
    }
    await write();
  }
  async function record(state, item) {
    if (state.state==='native') state.nativeUntil = Date.parse(item.startTime);
    state.downloadId = item.id;
    if (item.state === 'interrupted') change(state,'failed','下载中断，请查看 Edge 下载面板。');
    else if (item.state !== 'complete') change(state,'saving','Edge 正在下载题包。');
    else if (!portalUrl(item.finalUrl || item.url) || item.exists === false || !(Number(item.fileSize) > 0) ||
        (item.mime && !mimes[item.mime.toLowerCase()] && !/^(?:application\/(?:octet-stream|download|force-download)|binary\/octet-stream)$/i.test(item.mime)) ||
        !(extensionOf(item.filename) || mimes[(item.mime || '').toLowerCase()]))
      change(state,'unverified','下载已结束，但文件类型或本地文件未确认，请查看 Edge 下载面板。');
    else change(state,'complete','Edge 已将题包保存到下载目录。');
    await write();
    if (!state.transfer) await handoff(state,item);
  }
  api.runtime.onMessage.addListener((msg, sender, reply) => {
    if (msg?.tool !== 'sgm-pack' || sender.id !== api.runtime.id) return;
    if (msg.action === 'editorReady') {
      const editor = editorContext(sender.url);
      if (!editor || sender.frameId !== 0 || !Number.isInteger(sender.tab?.id) || sender.tab.id < 0) return;
      const start = clock();
      serial(() => bindEditor(editor,sender.tab.id,start,sender.documentId)).then(result => reply({ok:Boolean(result)}), () => reply(null));
      return true;
    }
    if (msg.action === 'arm') {
      const url = portalUrl(sender.url);
      if (!url || sender.frameId !== 0 || !Number.isInteger(sender.tab?.id) || sender.tab.id < 0
          || url.pathname !== '/' || url.hash.split('?')[0] !== HALL || !/^\d{1,20}$/.test(msg.packetId)) return;
      const received = clock();
      const start = msg.clickAt === undefined ? received : msg.clickAt;
      if (!Number.isSafeInteger(start) || start < received - 5000 || start > received) return;
      serial(async () => {
        const bound = (await api.storage.local.get('boundPage')).boundPage;
        if (bound !== undefined && bound !== HALL) return null;
        const prior = await read(sender.tab.id);
        if (active(prior)) {
          if (prior.tabId === sender.tab.id && prior.packetId === String(msg.packetId)) return info(prior);
          if (prior.state === 'armed' && prior.tabId === sender.tab.id) {
            change(prior,'ambiguous','同页连续打开两个不同题包，已停止本次识别，避免保存到错误题包。请一次打开一个题包。');
            await write();
          }
          return null;
        }
        const state = {tabId:sender.tab.id,packetId:String(msg.packetId),start,deadline:start+ARM_MS,state:'armed',message:'已等待本题包的下载请求。'};
        replace(sender.tab.id,state);
        await write(); return info(state);
      }).then(reply, () => reply(null)); return true;
    }
    if (['status','retryImport'].includes(msg.action) && validTab(msg.tabId) && sender.url === api.runtime.getURL('popup.html') && !sender.tab) {
      serial(async () => {
        const state = await popupState(msg);
        if (state && clock() >= state.deadline && ['armed','loading','native'].includes(state.state)) {
          const parts = state.pointRequests || state.imageRequests ? '期间看到点云请求 '+(state.pointRequests || 0)+' 次、图片请求 '+(state.imageRequests || 0)+' 次。' : '';
          change(state,'timeout',state.state === 'native' ? '识别到文件响应，但未确认 Edge 保存了文件。' : '未确认完成同源整包下载。'+parts+(parts ? '分帧资源不等于完整题包，请使用平台允许的原始题包导出。' : ''));
          await write();
        }
        if (state && ['native','saving'].includes(state.state)) {
          const item = state.downloadId !== undefined ? (await api.downloads.search({id:state.downloadId}))[0] : state.state==='native' && await nativeDownload(state);
          if (item && item.url===state.url) await record(state,item);
        }
        if (msg.action === 'retryImport' && state?.state === 'complete' && !state.transfer?.jobId) {
          const item = (await api.downloads.search({id:state.downloadId}))[0];
          if (item?.exists !== false && item?.state === 'complete' && item?.url === state.url) await handoff(state,item);
        } else if (state?.transfer?.jobId && transfer?.status && !['complete','failed','needs_review'].includes(state.transfer.state)) {
          try {const latest = await transfer.status(state.transfer.jobId); if (latest) {state.transfer = {...state.transfer,...latest}; await write();}} catch {}
        }
        if (state?.editor) state.partialFrames = await frames.refresh(state,msg.action === 'retryImport');
        return info(state);
      }).then(reply, () => reply(null)); return true;
    }
  });
  api.tabs.onCreated.addListener(tab => {
    if (!Number.isInteger(tab.openerTabId)) return;
    serial(async () => {
      const state = await read(tab.openerTabId);
      if (active(state) && !state.editor && state.state === 'armed' && state.childTab === undefined && clock()-state.start < 10000) {
        state.childTab = tab.id; await write();
      }
    });
  });
  api.tabs.onRemoved?.addListener(id => {
    serial(async () => {
      const {tabs} = await captures();
      const parent = Object.values(tabs).find(s=>s.childTab===id);
      if (!tabs[id] && !parent) return;
      if (parent) delete parent.childTab;
      replace(id,null);
      await write();
    });
  });
  api.tabs.onUpdated?.addListener((id,changes) => {
    if (!changes.url) return;
    serial(async () => {
      const state = await read(id);
      if (!state?.editor || sameEditor(state.editor,editorContext(changes.url))) return;
      replace(id,null);
      await write();
    });
  });
  const filter = {urls:['http://9.20.7.7/*'],types:['xmlhttprequest','main_frame','sub_frame','other']};
  const beginnings = new Map();
  const requestKey = event => event.tabId+':'+event.requestId;
  api.webRequest.onBeforeRequest.addListener(event => {
    if (event.method !== 'GET' || !portalUrl(event.url) || !Number.isInteger(event.tabId) || event.tabId < 0) return;
    if (event.type === 'main_frame') {
      const editor = editorContext(event.url);
      if (editor) {
        serial(() => bindEditor(editor,event.tabId,event.timeStamp,undefined,true));
      }
    }
    if (beginnings.size >= 1024) beginnings.delete(beginnings.keys().next().value);
    if (!beginnings.has(requestKey(event))) beginnings.set(requestKey(event),event.timeStamp);
  },filter);
  api.webRequest.onHeadersReceived.addListener(event => {
    if (event.type === 'main_frame' && event.statusCode === 200 && !editorContext(event.url) &&
        event.responseHeaders?.some(h => h.name.toLowerCase() === 'content-type' && /^text\/html(?:[;\s]|$)/i.test(h.value))) {
      serial(async () => {
        const state = await read(event.tabId);
        if (state?.editorTab === event.tabId && ['armed','timeout'].includes(state.state)) await saveChange(state,'left','已离开标注记录，本次未识别整包。');
      });
    }
    const ext = archive(event);
    const began = beginnings.get(requestKey(event));
    if (!ext || began === undefined) return;
    serial(async () => {
      const state = await sourceState(event.tabId);
      if (!isSource(state,event) || began < state.start) return;
      if (state.state === 'loading' && state.url !== event.url) {
        state.ambiguousArchive = true;
        await saveChange(state,'ambiguous','此页同时请求多个压缩文件，无法确认整包，本次未自动导入。');
        return;
      }
      if (state.state !== 'armed') return;
      Object.assign(state,{requestId:event.requestId,url:event.url,ext,deadline:clock()+TRANSFER_MS});
      if (event.type === 'xmlhttprequest') change(state,'loading','标注页正在加载题包，完成后保存。');
      else {state.nativeAt=began; change(state,'native','已识别题包响应，等待 Edge 的下载记录。');}
      await write();
    });
  },filter,['responseHeaders']);
  api.webRequest.onCompleted.addListener(event => {
    const began = beginnings.get(requestKey(event));
    beginnings.delete(requestKey(event));
    if (event.method !== 'GET' || event.statusCode !== 200 || !portalUrl(event.url)) return;
    serial(async () => {
      const state = await sourceState(event.tabId);
      if (state?.editor && ['armed','timeout'].includes(state.state) && began!==undefined && began>=state.start && state.editorTab===event.tabId &&
          /\.pcd$/i.test(portalUrl(event.url).pathname) && event.frameId===0 && event.documentId===state.documentId) {
        const accepted = await frames.offer(state,event);
        if (accepted==='limit' && !state.frameLimit) {state.frameLimit=true; await write();}
      }
      if (!isSource(state,event)) return;
      if (state.state === 'armed') {
        const path = portalUrl(event.url).pathname;
        const field = /\.pcd$/i.test(path) ? 'pointRequests' : /\.(?:jpg|jpeg|png|webp)$/i.test(path) && !/\/(?:assets|static)\//i.test(path) ? 'imageRequests' : '';
        if (field) { state[field] = (state[field] || 0) + 1; await write(); }
        return;
      }
      if (state.requestId !== event.requestId || state.url !== event.url || state.state !== 'loading') return;
      change(state,'saving','正在交给 Edge 保存。');
      await write();
      try {
        const fileKey = state.packetId ? 'task-'+state.packetId : 'project-'+state.editor.projectId+'-record-'+state.editor.recordId+'-dataset-'+state.editor.datasetId;
        state.downloadId = await api.downloads.download({url:state.url,filename:'SGM-packets/'+fileKey+'.'+state.ext,conflictAction:'uniquify',saveAs:false});
        await write();
        const item = (await api.downloads.search({id:state.downloadId}))[0];
        if (item) await record(state,item);
      } catch { await saveChange(state,'failed','浏览器未能保存此地址，请查看下载面板。'); }
    });
  },{...filter,types:[...filter.types,'image']});
  api.webRequest.onErrorOccurred.addListener(event => {
    beginnings.delete(requestKey(event));
    if (event.type !== 'xmlhttprequest' || !portalUrl(event.url)) return;
    serial(async () => {
      const state = await sourceState(event.tabId);
      if (state?.state === 'loading' && state.requestId === event.requestId && state.url === event.url)
        await saveChange(state,'failed','平台加载题包时中断，未另行下载。');
    });
  },filter);
  api.downloads.onCreated.addListener(item => {
    if (!portalUrl(item.url)) return;
    serial(async () => {
      await captures();
      const state = nativeOwner(item);
      if (state) await record(state,item);
    });
  });
  api.downloads.onChanged.addListener(delta => {
    if (!delta.state && !delta.exists) return;
    serial(async () => {
      await frames.changed(delta.id);
      const {tabs,pending} = await captures();
      const state = pending[delta.id] || Object.values(tabs).find(s=>s.downloadId===delta.id);
      if (!state) return;
      const item = (await api.downloads.search({id:delta.id}))[0];
      if (item && item.url===state.url) await record(state,item);
      if (pending[delta.id] && (!item || item.state!=='in_progress')) {
        delete pending[delta.id];
        await write();
      }
    });
  });
  return () => queue;
}
if (typeof chrome !== 'undefined' && chrome.runtime?.id) install(chrome);
if (typeof module !== 'undefined') module.exports = {install,archive,editorContext};

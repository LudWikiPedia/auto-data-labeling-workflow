// handoff-client.js — 让 portal-link-helper 把"等下载"换成"上报编号"。
//
// 背景：扩展原本等"浏览器下载完成的 ZIP/PCD"，但甲方平台不产生下载：
// 点云是页面用 XHR 从腾讯云 COS 取的加密块，在内存里解密渲染。
// 所以扩展永远等不到文件（它自己的 editor-signal.js 计数就是
// otherPcd 在涨、localPcd 恒为 0）。
//
// 本文件让扩展把已经解析到的编号交给本机 handoff 服务，
// 由本机完成：取清单 → 直连 COS 下载 → RSA/AES 解密 → 打包 → 导入 Xtreme1。
//
// 接入（两处）：
//   1. background.js 第 2 行：importScripts('bridge-client.js','frame-queue.js','handoff-client.js');
//   2. popup 增加按钮，发 {tool:'sgm-handoff', action:'start', tabId}
'use strict';
(() => {
  const ENDPOINT = 'http://127.0.0.1:18768';
  const TOOL = 'sgm-handoff';
  const SESSION = 'taskPackageCapturesByTab';
  const PAIRING = 'x1BridgePairing';

  const state = {jobId: null, state: 'idle', message: '', datasetId: null,
                 frames: null, viewerUrl: '', updated: 0};
  let timer = null;

  const chromeApi = () => (typeof chrome !== 'undefined' ? chrome : null);

  async function authToken() {
    const api = chromeApi();
    if (!api?.storage?.local) return '';
    const store = await api.storage.local.get(PAIRING);
    return store[PAIRING] || '';
  }

  async function call(path, body) {
    const token = await authToken();
    const headers = {'Content-Type': 'application/json'};
    if (token) headers.Authorization = 'Bearer ' + token;
    const response = await fetch(ENDPOINT + path, {
      method: body ? 'POST' : 'GET',
      headers,
      body: body ? JSON.stringify(body) : undefined,
      cache: 'no-store',
    });
    let data = {};
    try { data = await response.json(); } catch { /* 空响应按空对象处理 */ }
    if (!response.ok) throw new Error(data.message || ('本机服务返回 ' + response.status));
    return data;
  }

  // background.js 把每个标签页的状态存在 session 区的 {tabs:{[tabId]:state}, pending:{}} 里
  async function contextFor(tabId) {
    const api = chromeApi();
    if (!api?.storage?.session) return {};
    const store = await api.storage.session.get(SESSION);
    const book = store[SESSION] || {};
    const entry = (book.tabs && book.tabs[tabId]) || null;
    const editor = entry?.editor || {};
    return {
      packetId: entry?.packetId || null,
      recordId: editor.recordId || null,
      datasetId: editor.datasetId || null,
    };
  }

  async function start(tabId, options = {}) {
    const ids = await contextFor(tabId);
    if (!ids.recordId && !ids.datasetId && !ids.packetId) {
      throw new Error('这个标签页还没识别到标注记录；请先打开标注页并等点云加载完成');
    }
    Object.assign(state, {state: 'queued', message: '已交给本机取包', jobId: null});
    const data = await call('/v1/handoff', Object.assign(ids, {
      frames: options.frames || 0,
      chunk: options.chunk || 10,
    }));
    Object.assign(state, {
      jobId: data.jobId, state: data.state || 'queued',
      message: data.message || '已排队', datasetId: data.datasetId || null,
      updated: Date.now(),
    });
    schedule();
    return {...state};
  }

  async function poll() {
    if (!state.jobId) return {...state};
    try {
      const data = await call('/v1/jobs/' + state.jobId);
      Object.assign(state, {
        state: data.state, message: data.message || '',
        datasetId: data.datasetId || state.datasetId,
        frames: data.frames ?? state.frames,
        viewerUrl: data.viewerUrl || '',
        updated: Date.now(),
      });
    } catch (error) {
      state.message = error.message;
    }
    if (!['complete', 'failed'].includes(state.state)) schedule();
    return {...state};
  }

  function schedule() {
    if (timer) return;
    timer = setTimeout(() => { timer = null; poll(); }, 3000);
    if (timer && typeof timer.unref === 'function') timer.unref();
  }

  const api = Object.freeze({start, poll, status: () => ({...state}),
                             endpoint: ENDPOINT, tool: TOOL});

  const browser = chromeApi();
  if (browser?.runtime?.onMessage) {
    browser.runtime.onMessage.addListener((message, sender, reply) => {
      if (message?.tool !== TOOL) return;
      (async () => {
        try {
          if (message.action === 'start') reply(await start(message.tabId, message));
          else if (message.action === 'status') reply(await poll());
          else reply({...state});
        } catch (error) {
          reply({...state, state: 'error', message: error.message});
        }
      })();
      return true;
    });
  }

  globalThis.SgmHandoff = api;
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
})();

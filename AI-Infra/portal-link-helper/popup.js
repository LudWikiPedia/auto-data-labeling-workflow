'use strict';
const statusLine = document.getElementById('status');
const bind = document.getElementById('bind');
const off = document.getElementById('off');
const capture = document.getElementById('capture');
const copy = document.getElementById('copy');
const show = document.getElementById('show');
const manual = document.getElementById('manual');
let captureInfo = null;
const el = id => document.getElementById(id);
let reporting = false;
let displayedPage = null;
async function activePage() {
  const [tab] = await chrome.tabs.query({active:true,currentWindow:true});
  return tab;
}
const samePage = (a,b) => !!a && !!b && a.id === b.id && a.url === b.url;
const forPage = (tab,action) => chrome.runtime.sendMessage({tool:'sgm-pack',action,tabId:tab.id,pageUrl:tab.url});

function renderCapture(tab,info,evidence,emptyMessage) {
  if (!samePage(tab,displayedPage) || info?.url !== captureInfo?.url) {
    manual.value = ''; manual.hidden = true; copy.textContent = '复制下载链接';
  }
  displayedPage = tab;
  captureInfo = info;
  const where = [info?.packetId && '题包 '+info.packetId, info?.editor && '标注记录 '+info.editor.recordId].filter(Boolean).join(' / ');
  capture.textContent = info?.message ? ((where ? where+'：' : '') + info.message)
    : emptyMessage || '此标签页尚未识别到标注记录或题包。';
  const part = info?.partialFrames, transfer = info?.transfer, last = part?.last;
  const lines = [transfer?.message];
  if (part?.seen || part?.limited) {
    lines.push('分帧模式：发现 '+part.seen+' 帧，已交接 '+(part.submitted||0)+' 帧，已确认导入 '+(part.imported||0)+' 帧。仅代表实际加载的帧。');
    if (part.failed || part.conflicts || part.limited) lines.push('失败 '+(part.failed||0)+'，冲突 '+(part.conflicts||0)+'，超出单次上限 '+(part.limited||0)+'。');
    if (last?.message) lines.push(last.message);
  }
  if (!lines.filter(Boolean).length && info?.editor && (info.pointRequests || info.imageRequests))
    lines.push('已看到点云请求 '+(info.pointRequests||0)+' 次、图片请求 '+(info.imageRequests||0)+' 次；尚未确认可导入的文件。');
  el('importState').textContent = lines.filter(Boolean).join(' ') || '等待可导入文件。';
  el('evidence').hidden = !evidence;
  if (evidence) el('evidence').textContent = '当前页已加载的地址：同站 PCD '+evidence.localPcd+'、ZIP '+evidence.localZip+
    '；其他站点 PCD '+evidence.otherPcd+'、ZIP '+evidence.otherZip+'；其他后台请求 '+evidence.opaqueFetch+'。数量不代表下载成功。';
  const address = transfer?.viewerUrl || last?.viewerUrl || '';
  el('viewer').hidden = !/^http:\/\/127\.0\.0\.1:18090\/tool\/pc\/\?datasetId=\d+&dataId=\d+&type=readOnly$/.test(address);
  if (!el('viewer').hidden) el('viewer').href = address; else el('viewer').removeAttribute('href');
  el('dataset').hidden = el('viewer').hidden;
  if (!el('dataset').hidden) el('dataset').href = 'http://127.0.0.1:18090/#/datasets/data?id='+new URL(address).searchParams.get('datasetId');
  else el('dataset').removeAttribute('href');
  el('retry').hidden = !(info?.state === 'complete' && (!transfer?.jobId || transfer?.state === 'failed') || part?.failed);
  copy.hidden = !info?.url;
  show.hidden = !Number.isInteger(info?.downloadId) || info.state !== 'complete';
}
async function reportCapture() {
  if (reporting) return;
  reporting = true;
  try {
    const tab = await activePage();
    if (!tab?.url) { renderCapture(null,null,null); return; }
    if (!samePage(tab,displayedPage)) renderCapture(tab,null,null,'正在检查此标签页…');
    const [info,evidence] = await Promise.all([
      forPage(tab,'status'),
      chrome.tabs.sendMessage(tab.id,{tool:'sgm-resource-counts'},{frameId:0}).catch(()=>null)
    ]);
    if (!samePage(tab,await activePage()) || (evidence && evidence.pageUrl !== tab.url)) {
      renderCapture(null,null,null,'页面已切换，正在检查当前页…'); return;
    }
    renderCapture(tab,info,evidence);
  } catch {
    renderCapture(null,null,null,'暂时无法读取此标签页的监听状态。');
  } finally { reporting = false; }
}
const bridge = (action,token) => chrome.runtime.sendMessage({tool:'sgm-bridge',action,token});
// 本机 handoff：扩展只上报编号，取数/解密/导入由本机服务完成
const handoff = (action,extra) => chrome.runtime.sendMessage(Object.assign({tool:'sgm-handoff',action},extra));
function renderHandoff(state) {
  const line = el('handoffState');
  if (!line) return;
  if (!state || state.state === 'idle') { line.textContent = ''; return; }
  const where = state.frames ? ' · ' + state.frames + ' 帧' : '';
  line.textContent = (state.message || state.state) + where;
  if (state.viewerUrl) {
    el('viewer').hidden = false; el('viewer').href = state.viewerUrl;
    el('dataset').hidden = false;
    el('dataset').href = 'http://127.0.0.1:18090/#/datasets/data?id=' +
      new URL(state.viewerUrl).searchParams.get('datasetId');
  }
}
async function pairing(action) {
  const token = el('token').value.trim();
  el('token').value = '';
  try {
    const result = await bridge(action,token);
    if (!result?.ok) throw Error(result?.message || '连接未确认。');
    el('pairSummary').textContent = result.paired ? '已配对 · 连接设置' : '首次配对本机导入服务';
    el('disconnect').hidden = !result.paired;
    if (action !== 'info') el('pairStatus').textContent = !result.paired ? '自动导入已停止。'
      : result.xtreme1Ready ? '配对成功，可自动导入。' : '配对成功；请在本机服务中登录 Xtreme1。';
  } catch(error) { el('pairStatus').textContent = error.message; }
}
el('pair').onclick = () => pairing('pair');
el('disconnect').onclick = () => pairing('disconnect');
el('handoff').onclick = async () => {
  el('handoff').disabled = true;
  try {
    const tab = await activePage();
    if (!tab?.id) throw Error('没有可用的标签页');
    const state = await handoff('start', {tabId: tab.id});
    if (state?.state === 'error') throw Error(state.message || '本机服务未接受');
    renderHandoff(state);
    const timer = setInterval(async () => {
      const latest = await handoff('status').catch(() => null);
      if (!latest) return;
      renderHandoff(latest);
      if (['complete', 'failed', 'error', 'idle'].includes(latest.state)) clearInterval(timer);
    }, 3000);
  } catch (error) {
    el('handoffState').textContent = error.message;
  } finally {
    el('handoff').disabled = false;
  }
};
el('retry').onclick = async () => {
  el('retry').disabled = true;
  try {
    const tab = await activePage();
    if (samePage(tab,displayedPage) && captureInfo) await forPage(tab,'retryImport');
    await reportCapture();
  }
  finally { el('retry').disabled = false; }
};
copy.onclick = async () => {
  if (!samePage(await activePage(),displayedPage)) { await reportCapture(); return; }
  const address = captureInfo?.url;
  if (!address) return;
  try {
    await navigator.clipboard.writeText(address); copy.textContent = '已复制';
    setTimeout(() => { copy.textContent = '复制下载链接'; }, 1500);
  } catch {
    manual.hidden = false; manual.value = address; manual.focus(); manual.select();
  }
};
show.onclick = async () => {
  if (!samePage(await activePage(),displayedPage)) { await reportCapture(); return; }
  if (Number.isInteger(captureInfo?.downloadId)) chrome.downloads.show(captureInfo.downloadId);
};
async function refresh(action = 'status') {
  try {
    const [tab] = await chrome.tabs.query({active: true, currentWindow: true});
    if (await chrome.tabs.sendMessage(tab.id,{tool:'sgm-resource-counts'}).catch(()=>null)) {
      statusLine.textContent = '当前是标注编辑页，记录会自动识别。';
      bind.hidden = off.hidden = true; return;
    }
    const value = await chrome.tabs.sendMessage(tab.id, {tool: 'sgm-links', action});
    statusLine.textContent = value.bound
      ? '已绑定本页，当前识别到 ' + value.count + ' 个下载链接。请看页面右下角。'
      : value.allowed ? '本页尚未启用。若这是你要使用的提包列表，可点击下方按钮启用。' : '请先登录，并进入任务大厅列表。';
    bind.hidden = value.bound || !value.allowed;
    off.hidden = !value.bound;
  } catch {
    statusLine.textContent = '请在公司标注网站中使用。如果刚加载扩展，请先刷新提包页。';
    bind.hidden = off.hidden = true;
  }
}
bind.onclick = () => refresh('bind');
off.onclick = () => refresh('off');
refresh();
reportCapture();
pairing('info');
setInterval(reportCapture, 2500);

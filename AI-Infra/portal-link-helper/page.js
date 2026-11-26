'use strict';
(() => {
  if (location.origin !== 'http://9.20.7.7:8070' || window.top !== window) return;
  const {routeKey, matchLink} = globalThis.SgmDownloadLinks;
  const key = 'boundPage';
  const defaultPage = '#/task-panel/task-panel-list';
  let selected = '', panel, root, previous = null, links = [], timer;
  const current = () => routeKey(location.href);
  const isBound = () => Boolean(selected && selected === current());
  function visible(element) {
    if (element.closest('[hidden],[aria-hidden="true"],[inert]')) return false;
    return element.checkVisibility ? element.checkVisibility({checkOpacity:true,checkVisibilityCSS:true})
      && element.getClientRects().length > 0
      : getComputedStyle(element).visibility === 'visible' && element.getClientRects().length > 0;
  }
  const gridSelector = '.el-table,.ant-table,.vxe-table';
  const normalize = text => (text || '').replace(/\s+/g,'');
  function packetInRow(row, grid) {
    const table = row.closest('table');
    const headers = grid ? [...grid.querySelectorAll('thead th')].filter(head => head.closest(gridSelector) === grid)
      : [...table.querySelectorAll('thead th')].filter(head => head.closest('table') === table);
    const candidates = new Set();
    for (const head of headers) {
      if (!/^题包ID$/i.test(normalize(head.textContent))) continue;
      const column = [...head.classList].find(name => /^el-table_\d+_column_\d+$/.test(name));
      const matchingCells = column ? [...row.cells].filter(cell => cell.classList.contains(column)) : [];
      if (!matchingCells.length && (head.closest('table') === table || !column && !table.tHead)
        && head.parentElement.cells.length === row.cells.length
        && [...head.parentElement.cells, ...row.cells].every(cell => cell.colSpan === 1 && cell.rowSpan === 1)) {
        matchingCells.push(row.cells[head.cellIndex]);
      }
      for (const cell of matchingCells) {
        const value = cell?.textContent?.trim() || '';
        if (/^\d{1,20}$/.test(value)) candidates.add(value);
      }
    }
    return candidates;
  }
  function resolvePacket(row) {
    const grid = row.closest(gridSelector);
    const ids = packetInRow(row, grid);
    if (ids.size === 1) return [...ids][0];
    if (!grid || ids.size || !row.closest('.el-table__fixed-right,.el-table__fixed,.ant-table-fixed-right,.vxe-table--fixed-right-wrapper')) return '';
    const key = row.getAttribute('data-row-key') || row.getAttribute('rowid');
    const single = row.parentElement?.rows?.length === 1;
    if (!key && !single) return '';
    const main = [...grid.querySelectorAll('tbody > tr')].filter(other => other !== row
      && other.closest(gridSelector) === grid && !other.closest('.el-table__fixed-right,.el-table__fixed,.ant-table-fixed-right,.ant-table-fixed-left,.vxe-table--fixed-right-wrapper,.vxe-table--fixed-left-wrapper')
      && (key ? (other.getAttribute('data-row-key') || other.getAttribute('rowid')) === key : other.parentElement.rows.length === 1));
    if (main.length !== 1) return '';
    const otherIds = packetInRow(main[0], grid);
    return otherIds.size === 1 ? [...otherIds][0] : '';
  }
  function notice(text) {
    if (!isBound()) return;
    const details = root?.querySelector('details');
    if (details) {
      details.open = true;
      root.querySelector('p').textContent = text;
    }
  }
  addEventListener('click', event => {
    if (!event.isTrusted || event.button !== 0 || !isBound() || current() !== defaultPage) return;
    const clickAt = Date.now();
    const target = event.target, row = target?.closest?.('tbody > tr');
    if (!row) return;
    let action = target;
    while (action && action !== row && normalize(action.innerText || action.getAttribute('aria-label')) !== '去标注') action = action.parentElement;
    if (!action || action === row || !visible(action) || action.closest('[disabled],[aria-disabled="true"]')) return;
    const packetId = resolvePacket(row);
    if (!packetId) {
      notice('无法确认这一行的题包 ID，本次未启用自动保存。');
      return;
    }
    try {
      chrome.runtime.sendMessage({tool:'sgm-pack',action:'arm',packetId,clickAt}).then(response => {
        if (!response || response.ok === false || response.error) notice('未能启动题包下载识别，请检查扩展状态。');
      }).catch(() => notice('未能启动题包下载识别，请在扩展管理页重新加载后刷新大厅。'));
    } catch {
      notice('扩展未连接，请在扩展管理页重新加载后刷新大厅。');
    }
  }, true);
  function scan() {
    if (!isBound()) {
      panel?.remove(); panel = root = null; links = []; previous = null; return;
    }
    if (!document.body) return;
    const found = new Map();
    for (const el of document.querySelectorAll('a[href],area[href]')) {
      if (!visible(el)) continue;
      const label = [el.innerText,el.getAttribute('aria-label'),el.title,el.querySelector('img[alt]')?.alt].filter(Boolean).join(' ').trim();
      const url = matchLink({href:el.getAttribute('href'),text:label,download:el.hasAttribute('download'),baseUrl:document.baseURI});
      if (url && !found.has(url)) found.set(url,label || el.getAttribute('download') || '下载');
    }
    for (const el of document.querySelectorAll('input[readonly],textarea[readonly],code,td,dd')) {
      if (el.children.length || !visible(el)) continue;
      if (el.tagName === 'INPUT' && !['text','url'].includes(el.type)) continue;
      const value = String(el.value ?? el.textContent ?? '').trim();
      if (!/^https?:\/\/[^\s]+$/i.test(value)) continue;
      const caption = [el.getAttribute('aria-label'), el.getAttribute('placeholder'), el.labels?.[0]?.innerText,
        el.previousElementSibling?.innerText].filter(Boolean).join(' ').trim();
      const text = /(?:下载|导出)(?:地址|链接)|download\s+(?:url|link)/i.test(caption) ? '下载地址' : '';
      const url = matchLink({href:value,text,baseUrl:document.baseURI});
      if (url && !found.has(url)) found.set(url,'下载地址');
    }
    links = [...found];
    if (!panel?.isConnected) {
      previous = null;
      panel = document.createElement('aside');
      panel.style.cssText = 'position:fixed;bottom:14px;right:14px;z-index:2147483646;';
      root = panel.attachShadow({mode:'open'});
      root.innerHTML = '<style>details{font:14px/1.5 system-ui;background:white;color:#162b3c;border:1px solid #418985;border-radius:6px;padding:7px 11px;max-width:340px;box-shadow:0 1px 6px #0002}summary{cursor:pointer}textarea{box-sizing:border-box;width:100%}ol{padding-left:23px;max-height:160px;overflow:auto}button{padding:4px 9px}</style><details><summary></summary><p></p><ol></ol><button>显示本页链接，方便复制</button><textarea aria-label="本页下载链接" rows="4" readonly hidden></textarea></details>';
      root.querySelector('button').onclick = () => {
        const area = root.querySelector('textarea');
        area.hidden = false; area.focus(); area.select();
      };
      document.body.append(panel);
    }
    const signature = JSON.stringify(links);
    if (signature === previous) return;
    previous = signature;
    root.querySelector('summary').textContent = current() === defaultPage ? '题包下载助手已就绪' : '提包下载链接 · ' + links.length;
    root.querySelector('p').textContent = links.length ? '当前页面识别到的链接（翻页后更新）' : (current() === defaultPage
      ? '当前未看到直接下载地址。请正常点「去标注」，再点 Edge 工具栏的扩展查看此次下载。'
      : '当前未看到直接下载地址。');
    const list = root.querySelector('ol');
    list.replaceChildren();
    for (const [url,label] of links) {
      const li = document.createElement('li');
      const link = document.createElement('a'); link.href = url; link.textContent = label; li.append(link); list.append(li);
    }
    const area = root.querySelector('textarea'); area.value = links.map(([url]) => url).join('\n');
    if (!links.length) area.hidden = true;
    root.querySelector('button').hidden = !links.length;
  }
  function schedule() {
    if (timer) return;
    timer = setTimeout(() => { timer = null; scan(); },150);
  }
  chrome.storage.onChanged.addListener((changes, namespace) => {
    if (namespace === 'local' && key in changes) { selected = changes[key].newValue ?? defaultPage; scan(); }
  });
  chrome.runtime.onMessage.addListener((msg, sender, reply) => {
    if (sender.id !== chrome.runtime.id || msg?.tool !== 'sgm-links') return;
    (async () => {
      if (msg.action === 'bind' && current()) {
        selected = current(); await chrome.storage.local.set({[key]:selected});
      } else if (msg.action === 'off') {
        selected = ''; await chrome.storage.local.set({[key]:selected});
      }
      scan(); reply({allowed:Boolean(current()),bound:isBound(),count:links.length});
    })().catch(() => reply({allowed:false,bound:false,count:0}));
    return true;
  });
  chrome.storage.local.get(key).then(state => { selected = state[key] ?? defaultPage; scan(); });
  new MutationObserver(() => { if (selected) schedule(); }).observe(document.documentElement, {
    subtree:true,childList:true,attributes:true,characterData:true,
    attributeFilter:['class','style','title','href','alt','aria-label','download','hidden','aria-hidden','inert']
  });
  addEventListener('hashchange',schedule); addEventListener('popstate',schedule);
  addEventListener('pageshow',schedule);
  let lastPage = location.href;
  setInterval(() => { if (lastPage !== location.href) { lastPage = location.href; schedule(); } },750);
})();

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

function element(tag) {
    return {
        tag, tagName: tag.toUpperCase(), children: [], attrs: {}, style: {}, isConnected: false,
        append(node) { this.children.push(node); node.isConnected = true; },
        remove() { this.isConnected = false; },
        replaceChildren() { this.children.length = 0; },
        getAttribute(key) { return this.attrs[key] ?? null; },
        hasAttribute(key) { return key in this.attrs; },
        closest() { return this.ancestorHidden ? {} : null; },
        checkVisibility() { return !this.invisible; },
        getClientRects() { return this.noLayout ? [] : [1]; },
        querySelector() { return null; },
        attachShadow() {
            const nodes = Object.fromEntries(['details','summary','p','ol','button','textarea'].map(name => [name, element(name)]));
            return this.shadow = {querySelector: name => nodes[name]};
        }
    };
}

async function fixture(storage = {}, initialHash = '/packets?page=1') {
    const origin = 'http://9.20.7.7:8070';
    const location = { origin, href: origin + '/#' + initialHash };
    const body = element('body');
    let nodes = [], listener, mutation;
    const queued = [], events = {}, sent = [];
    const document = {
        body, documentElement: {}, get baseURI() { return location.href; }, createElement: element,
        querySelectorAll(selector) {
            if (selector === 'a[href],area[href]') return nodes.filter(item => ['a','area'].includes(item.tag) && item.hasAttribute('href'));
            assert.equal(selector, 'input[readonly],textarea[readonly],code,td,dd');
            return nodes.filter(item => ['code','td','dd'].includes(item.tag) || (['input','textarea'].includes(item.tag) && item.hasAttribute('readonly')));
        }
    };
    const window = {};
    window.top = window;
    const context = vm.createContext({
        URL, location, document, window,
        chrome: {storage: {local: {
            get: async key => ({[key]: storage[key]}), set: async items => Object.assign(storage, items),
            remove: async key => { delete storage[key]; },
        }, onChanged:{addListener() {}}}, runtime: {id:'test', sendMessage: async msg => {sent.push({...msg}); return {ok:true};}, onMessage:{addListener(fn) {listener = fn;}}}},
        addEventListener: (type, fn) => {events[type] = fn;},
        MutationObserver: class {constructor(fn) {mutation = fn;} observe() {}},
        setTimeout(fn) { queued.push(fn); return queued.length; }, setInterval() {},
    });
    const manifest = JSON.parse(fs.readFileSync(path.join(__dirname, 'manifest.json')));
    for (const script of manifest.content_scripts.find(config => config.js.includes('page.js')).js) vm.runInContext(fs.readFileSync(path.join(__dirname, script), 'utf8'), context);
    await Promise.resolve();
    const settle = () => { while (queued.length) queued.shift()(); };
    return {
        origin, storage, sent,
        click(target, extra = {}) { events.click({target, isTrusted:true, button:0, ...extra}); },
        panel: () => body.children.find(item => item.isConnected)?.shadow,
        setRows(rows) { nodes = rows; mutation(); settle(); },
        go(hash) { location.href = origin + '/#' + hash; events.hashchange(); settle(); },
        msg(action) { return new Promise(resolve => listener({tool:'sgm-links', action}, {id:'test'}, resolve)); },
    };
}

function row(href, text, overrides = {}) {
    return Object.assign(element('a'), {attrs:{href}, innerText:text}, overrides);
}

test('real extension scripts in an offline page fixture keep only currently visible direct links on the bound page', async () => {
    const page = await fixture();
    const signed = '/dl/01.zip?sig=a%2Bb%3D';
    page.setRows([row(signed, '下载'), row(signed, '重复'), row('/old.zip', '下载', {ancestorHidden:true}), row('/zero.zip','下载',{noLayout:true}),
        row('/hidden.zip','下载',{invisible:true}),row('/claim','领取')]);
    assert.equal(page.panel(), undefined);
    assert.equal((await page.msg('bind')).count, 1);
    const field = selector => page.panel().querySelector(selector);
    assert.equal(field('textarea').value, page.origin + signed);
    assert.equal(field('ol').children[0].children[0].href, page.origin + signed);
    assert.deepEqual(Object.values(page.storage), ['#/packets']);
    page.go('/packets?page=2');
    page.setRows([row('/dl/02.zip?token=new', '下载')]);
    assert.equal(field('textarea').value, page.origin + '/dl/02.zip?token=new');
    let clicked = false;
    page.setRows([Object.assign(element('button'), {innerText:'生成下载链接', click() {clicked = true;}})]);
    assert.equal(field('button').hidden, true);
    assert.match(field('p').textContent, /未看到直接下载地址/);
    assert.equal(clicked, false);
    page.setRows([row('/dl/ready.zip','下载')]);
    assert.equal(field('button').hidden, false);
    assert.equal(field('textarea').value, page.origin + '/dl/ready.zip');
    page.go('/other');
    assert.equal(page.panel(), undefined);
    page.go('/packets?page=3');
    assert.ok(page.panel());
    assert.equal((await page.msg('off')).count, 0);
    assert.equal(page.panel(), undefined);
    assert.deepEqual(page.storage, {boundPage:''});
});

function taskControl({fixed = false, mainCount = 1, clicked = 0, keyed = false, title = '去标注', columns = ['序号','题包ID','操作']} = {}) {
    const everyRow = [], heads = [];
    const grid = {querySelectorAll: selector => selector === 'thead th' ? heads : everyRow};
    function tableSection(isFixed, names) {
        const table = {tHead: {}, querySelectorAll: () => []};
        const headerRow = {cells:[]};
        function closest(selector) {
            if (selector === 'table') return table;
            if (selector.startsWith('.el-table,')) return grid;
            if (selector.startsWith('.el-table__fixed-right')) return isFixed ? table : null;
            return null;
        }
        for (const [index, name] of names.entries()) {
            const head = {textContent:name, parentElement:headerRow, cellIndex:index, classList:[], colSpan:1,rowSpan:1, closest};
            headerRow.cells.push(head); heads.push(head);
        }
        const section = {rows:[]};
        for (let index=0; index<mainCount; index++) {
            const tr = {...element('tr'),parentElement:section,closest, cells: [], attrs:keyed ? {'data-row-key':String(501+index)} : {}};
            for (const value of isFixed ? [title] : ['1023',String(23264+index),title]) {
                tr.cells.push({textContent:value, classList:{contains:() => false}, colSpan:1,rowSpan:1});
            }
            section.rows.push(tr); everyRow.push(tr);
        }
        return section.rows;
    }
    const rows = tableSection(false, columns);
    const row = fixed ? tableSection(true, ['操作'])[clicked] : rows[clicked];
    return {...element('span'),innerText:title,parentElement:row,closest: selector => selector === 'tbody > tr' ? row : null};
}

test('only a trusted annotate action on the configured hall arms the packet under its ID header', async () => {
    const hall = await fixture({}, '/task-panel/task-panel-list');
    hall.click(taskControl({mainCount:2,clicked:1}),{isTrusted:false});
    hall.click(taskControl({title:'挂起'}));
    hall.click(taskControl({columns:['序号','批次ID','操作']}));
    assert.equal(hall.sent.length,0);
    assert.match(hall.panel().querySelector('p').textContent,/无法确认/);
    hall.click(taskControl({mainCount:2,clicked:1}));
    assert.equal(hall.sent.length,1);
    const {clickAt, ...fields} = hall.sent[0];
    assert.ok(Number.isSafeInteger(clickAt) && Math.abs(clickAt - Date.now()) < 5000);
    assert.deepEqual(fields,{tool:'sgm-pack',action:'arm',packetId:'23265'});
    await hall.msg('off');
    hall.click(taskControl());
    assert.equal(hall.sent.length,1);
});

test('fixed action column maps through a stable row key or a unique single row; ambiguous row is skipped', async () => {
    const hall = await fixture({}, '/task-panel/task-panel-list');
    hall.click(taskControl({fixed:true,mainCount:2,clicked:1}));
    assert.equal(hall.sent.length,0);
    hall.click(taskControl({fixed:true,mainCount:2,clicked:1,keyed:true}));
    hall.click(taskControl({fixed:true,mainCount:1}));
    assert.deepEqual(hall.sent.map(message=>message.packetId),['23265','23264']);
});

test('task hall activates on first visit, honors saved choices and stays disabled after reload', async () => {
    const route = '/task-panel/task-panel-list';
    const storage = {};
    const hall = await fixture(storage, route);
    hall.setRows([row('/dl/first.zip', '下载')]);
    assert.equal((await hall.msg('status')).count, 1);
    assert.deepEqual(storage, {});
    await hall.msg('off');
    const next = await fixture(storage, route);
    assert.equal(next.panel(), undefined);
    assert.equal((await next.msg('status')).bound, false);
    assert.equal((await next.msg('bind')).bound, true);
    next.go('/replacement');
    await next.msg('bind');
    const last = await fixture(storage, route);
    assert.equal(last.panel(), undefined);
    last.go('/replacement');
    assert.ok(last.panel());
});

test('visible read-only URL output includes a complete signed address while excluding editable/secret fields', async () => {
    const page = await fixture();
    await page.msg('bind');
    const addr = 'https://objects.example/opaque?id=x&sig=%2f%2B%3D';
    const input = (type, attrs, value) => Object.assign(element('input'), {type, attrs, value});
    const labeled = {readonly:'', 'aria-label':'下载地址'};
    page.setRows([input('url', labeled, addr), input('password', labeled, 'https://secret.example/password.zip'), input('text', {}, 'https://edit.example/edit.zip'),
        Object.assign(element('td'), {textContent:'https://objects.example/normal.zip'}),
        Object.assign(input('text', labeled, 'https://objects.example/hidden.zip'), {ancestorHidden:true}),
        Object.assign(element('code'), {textContent:'不是地址或不完整的内容 https://objects.example/extra.zip'})]);
    assert.equal(page.panel().querySelector('textarea').value, addr + '\nhttps://objects.example/normal.zip');
    assert.equal(page.panel().querySelector('ol').children.length, 2);
});

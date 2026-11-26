const test = require('node:test');
const assert = require('node:assert/strict');
const { routeKey, matchLink } = require('./matcher.js');
const baseUrl = 'https://portal.example/app/#/packs?tab=mine';

test('routes distinguish SPA pages, ignore search and exclude login and empty routes', () => {
    assert.equal(routeKey(baseUrl), '/app#/packs');
    assert.equal(routeKey('https://portal.example/app#!/packs/?id=1'), '/app#/packs');
    assert.equal(routeKey('https://portal.example/export/list/?user=2'), '/export/list');
    for (const value of ['bad', 'file:///packs', 'https://portal.example/', 'https://portal.example/index.html', 'https://portal.example/app/#/', 'https://portal.example/app/#/login?next=packs', 'https://portal.example/auth/login']) assert.equal(routeKey(value), '', value);
});

test('resolves visible download hrefs and keeps signed parameters untouched', () => {
    const signed = 'https://cdn.example/6uR?sig=abc%2B%2f%3D&k=a&k=b';
    assert.equal(matchLink({ href: signed, text: '下载题包', baseUrl }), signed);
    for (const href of ['../pack/01.zip?sig=x', '/blobs?response-content-disposition=attachment%3Bfilename%3D01.bin', '/api/packageDownload?id=1']) assert.equal(matchLink({href, baseUrl}), new URL(href, baseUrl).href);
    assert.equal(matchLink({ href: './object', download: true, baseUrl }), 'https://portal.example/app/object');
});

test('ignores simulated links, claims, navigation and same-page anchors', () => {
    for (const href of ['', '#', '#/pack', baseUrl, 'javascript:void(0)', 'blob:https://portal.example/id', 'https://user:secret@example.test/pack.zip', '/login?next=download', '/tasks/receiveTask', '/tasks?action=claim', '/app/#/download']) assert.equal(matchLink({href, text:'下载', download:true, baseUrl}), '', href);
    for (const text of ['领取并下载', '下载记录', '登录后下载', '进入下载中心', 'Claim and download']) assert.equal(matchLink({ href:'/download/file.zip', text, baseUrl }), '', text);
    assert.equal(matchLink({ href:'/profile', text:'查看', baseUrl }), '');
    assert.equal(matchLink({ href:'/detail?name=1.zip', text:'查看', baseUrl }), '');
    assert.equal(matchLink({ href:'/', text:'下载', baseUrl }), '');
});

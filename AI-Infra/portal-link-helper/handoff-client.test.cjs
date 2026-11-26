const test = require('node:test');
const assert = require('node:assert/strict');

const calls = [];
const store = {};

function fakeChrome() {
    return {
        storage: {
            local: {
                get: async key => ({[key]: store[key]}),
                set: async values => Object.assign(store, values),
            },
            session: {
                get: async key => ({[key]: store[key]}),
                set: async values => Object.assign(store, values),
            },
        },
        runtime: {
            onMessage: {addListener() {}},
        },
    };
}

globalThis.chrome = fakeChrome();
globalThis.fetch = async (url, options = {}) => {
    calls.push({url, options});
    if (url.endsWith('/v1/handoff')) {
        return {
            ok: true, status: 202,
            json: async () => ({jobId: 'a'.repeat(32), datasetId: 61867, recordId: 34259, state: 'queued'}),
        };
    }
    return {
        ok: true, status: 200,
        json: async () => ({id: 'a'.repeat(32), state: 'complete', message: '已导入 20 帧',
                            datasetId: 10, frames: 20, viewerUrl: 'http://127.0.0.1:18090/tool/pc/?datasetId=10'}),
    };
};

const handoff = require('./handoff-client.js');

test('reads the ids background.js already parsed for this tab', async () => {
    store.taskPackageCapturesByTab = {tabs: {42: {packetId: '13318',
        editor: {projectId: '43', recordId: '34259', datasetId: '61867'}}}, pending: {}};
    store.x1BridgePairing = 'a'.repeat(40);
    calls.length = 0;

    const result = await handoff.start(42, {frames: 1});

    assert.equal(result.jobId, 'a'.repeat(32));
    assert.equal(calls.length, 1);
    assert.equal(calls[0].url, 'http://127.0.0.1:18768/v1/handoff');
    assert.equal(calls[0].options.method, 'POST');
    assert.equal(calls[0].options.headers.Authorization, 'Bearer ' + 'a'.repeat(40));
    const body = JSON.parse(calls[0].options.body);
    assert.deepEqual(body, {packetId: '13318', recordId: '34259', datasetId: '61867',
                            frames: 1, chunk: 10});
});

test('refuses to hand off a tab without any id', async () => {
    store.taskPackageCapturesByTab = {tabs: {}, pending: {}};
    await assert.rejects(() => handoff.start(7), /还没识别到标注记录/);
});

test('falls back to packetId alone when the editor is not open yet', async () => {
    store.taskPackageCapturesByTab = {tabs: {9: {packetId: '13318', editor: null}}, pending: {}};
    calls.length = 0;
    await handoff.start(9);
    const body = JSON.parse(calls[0].options.body);
    assert.deepEqual(body, {packetId: '13318', recordId: null, datasetId: null,
                            frames: 0, chunk: 10});
});

test('polls the job and surfaces frames plus viewer url', async () => {
    const job = await handoff.poll();
    assert.equal(job.state, 'complete');
    assert.equal(job.frames, 20);
    assert.equal(job.datasetId, 10);
    assert.match(job.viewerUrl, /datasetId=10/);
});

test('surfaces the local service error message instead of throwing', async () => {
    const original = globalThis.fetch;
    globalThis.fetch = async () => ({ok: false, status: 403,
        json: async () => ({message: '配对码无效'})});
    await handoff.poll();
    globalThis.fetch = original;
    assert.equal(handoff.status().message, '配对码无效');
});

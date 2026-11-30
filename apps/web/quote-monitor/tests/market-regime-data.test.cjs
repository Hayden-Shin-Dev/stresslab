const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const source = fs.readFileSync(path.join(__dirname, '../site/whatif-v6/assets/market-regime/market-regime-data.js'), 'utf8');
const snapshot = { schema: 'market_regime_snapshot', schema_version: 1, current: {}, history: [] };
const response = value => ({ ok: true, headers: { get: () => 'application/json' }, json: async () => value });
function client(fetch) {
  const context = { window: {}, fetch, AbortController, DOMException, Date, setTimeout, clearTimeout };
  vm.runInNewContext(source, context);
  return context.window.whatIfMarketRegimeData;
}

test('both views share one request and a cached snapshot; explicit retry refreshes it', async () => {
  let calls = 0, options;
  const api = client(async (url, init) => {
    assert.equal(url, '/api/v1/market-regime/snapshot');
    options = init;
    calls++;
    return response(snapshot);
  });
  const [a, b] = await Promise.all([api.load(), api.load()]);
  assert.equal(a, b);
  assert.equal(await api.load(), a);
  assert.equal(calls, 1);
  assert.equal(options.credentials, 'same-origin');
  await api.load({ force: true });
  assert.equal(calls, 2);
});

test('closing history cancels only its consumer, leaving the shared market view request alive', async () => {
  let complete, sharedSignal;
  const api = client((url, init) => {
    sharedSignal = init.signal;
    return new Promise(resolve => { complete = resolve; });
  });
  const controller = new AbortController();
  const history = api.load({ signal: controller.signal });
  const market = api.load();
  controller.abort();
  await assert.rejects(history, { name: 'AbortError' });
  assert.equal(sharedSignal.aborted, false);
  complete(response(snapshot));
  assert.equal(await market, snapshot);
});

test('failed and invalid responses are retried and never cached as market data', async () => {
  let calls = 0;
  const api = client(async () => {
    calls++;
    if (calls === 1) return { ok: false, status: 503 };
    if (calls === 2) return response({ schema_version: 2 });
    return response(snapshot);
  });
  await assert.rejects(api.load(), error => error.status === 503);
  await assert.rejects(api.load(), error => error.status === 'schema');
  assert.equal(await api.load(), snapshot);
  assert.equal(calls, 3);
});

test('login redirects and non-JSON pages cannot become a valid cached snapshot', async () => {
  const login = client(async () => ({ ...response(snapshot), redirected: true, url: 'https://example.com/login.html' }));
  await assert.rejects(login.load(), error => error.status === 401);
  const html = client(async () => ({ ...response(snapshot), headers: { get: () => 'text/html' } }));
  await assert.rejects(html.load(), error => error.status === 'not-json');
});

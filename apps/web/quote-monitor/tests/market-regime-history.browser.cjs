// Local synthetic fixture verification. No production API calls or user data.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const http = require('node:http');
const path = require('node:path');
const { chromium } = require('playwright');

const site = path.resolve(__dirname, '../site/whatif-v6');
const fixture = JSON.parse(fs.readFileSync(path.join(site, 'assets/market-regime/sample/regime_snapshot.sample.json')));
const types = { '.js': 'text/javascript', '.css': 'text/css', '.png': 'image/png', '.woff2': 'font/woff2' };
const server = http.createServer((request, response) => {
  const file = path.resolve(site, '.' + new URL(request.url, 'http://localhost').pathname);
  if (!file.startsWith(site + path.sep) || !fs.existsSync(file)) { response.writeHead(404).end(); return; }
  response.setHeader('Content-Type', (types[path.extname(file)] || 'application/octet-stream') + '; charset=utf-8');
  response.end(fs.readFileSync(file));
});

(async () => {
  await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
  const browser = await chromium.launch({ headless: true, channel: 'chrome' });
  try {
    const page = await browser.newPage({ viewport: { width: 1440, height: 1000 } });
    page.setDefaultTimeout(10000);
    const errors = [];
    page.on('pageerror', error => errors.push(error.message));
    await page.addInitScript(() => { window.WHATIF_CONDITIONAL_MODEL = 'huber_catboost_hybrid_conditional'; });
    let calls = 0, fail = false, empty = false;
    let releaseFirst;
    const firstResponse = new Promise(resolve => { releaseFirst = resolve; });
    await page.route('**/assets/**', route => {
      const file = path.resolve(site, '.' + new URL(route.request().url()).pathname);
      if (!file.startsWith(site + path.sep) || !fs.existsSync(file)) return route.fulfill({ status: 404, body: '' });
      return route.fulfill({ contentType: (types[path.extname(file)] || 'application/octet-stream') + '; charset=utf-8', body: fs.readFileSync(file) });
    });
    await page.route('**/api/v1/market-regime/snapshot', async route => {
      calls++;
      if (calls === 1) await firstResponse;
      const data = structuredClone(fixture);
      if (empty) data.similar.neighbors = [];
      await route.fulfill({ status: fail ? 503 : 200, contentType: 'application/json', body: JSON.stringify(data) });
    });
    await page.route('**/test', route => route.fulfill({ contentType: 'text/html; charset=utf-8', body: `<!doctype html><html lang="ko"><head><meta charset="utf-8"><link rel="stylesheet" href="/assets/scenario-controls.css"></head><body><button id="trigger">분석 상세</button><script src="/assets/market-regime/market-regime-data.js"></script><script src="/assets/scenario-analysis-detail.js"></script><script src="/assets/market-regime/market-regime-tab.js"></script></body></html>` }));
    await page.goto(`http://127.0.0.1:${server.address().port}/test`);
    await page.evaluate(() => {
      document.querySelector('#trigger').onclick = () => window.whatIfAnalysisDetail({
        trigger: document.querySelector('#trigger'), data: { horizon: 20, basisDate: '2026-11-24', assets: [
          { asset_id: '000660', baseline_model_return_pct: -2, scenario_return_pct: -3 },
          { asset_id: '005930', baseline_model_return_pct: 1, scenario_return_pct: 2 }
        ] }, modelLabel: '검증 모델', conditions: { rate: 0, fx: 0, oil: 0, vix: 0 }, quotes: {},
        name: code => code === '000660' ? 'SK하이닉스' : '삼성전자',
        historicalCases: async (code, signal, options) => ({ kind: 'market-regime', snapshot: await window.whatIfMarketRegimeData.load({ signal, ...options }) }),
        openSimilarity: () => { document.body.insertAdjacentHTML('beforeend', '<div id="market-regime-panel"><div class="gx-market-regime-content"></div></div>'); }
      });
    });
    await page.getByRole('button', { name: '분석 상세', exact: true }).click();
    await page.getByRole('tab', { name: '과거의 시장' }).click();
    const panel = page.locator('#scenario-detail-panel-1');
    // A → B → A while a shared request is pending must not leave a stale loading record.
    await page.getByRole('combobox', { name: '분석 종목', exact: true }).selectOption('005930');
    await page.getByRole('combobox', { name: '분석 종목', exact: true }).selectOption('000660');
    releaseFirst();
    await panel.getByRole('heading', { name: '과거 구간과 현재 시장국면 비교' }).waitFor();
    assert.equal(calls, 1);
    assert.match(await panel.innerText(), /샘플\(합성\) 데이터/);
    assert.match(await panel.innerText(), /KOSPI 시장 공통 지표/);
    assert.doesNotMatch(await panel.innerText(), /과거 실제 수익률|20거래일 종료 수익률/);
    const cases = panel.locator('[data-detail-case]');
    assert.equal(await cases.count(), fixture.similar.neighbors.length);
    await cases.nth(1).click();
    assert.equal(await cases.nth(1).getAttribute('aria-pressed'), 'true');
    await page.getByRole('combobox', { name: '분석 종목', exact: true }).selectOption('005930');
    await panel.getByRole('heading', { name: '과거 구간과 현재 시장국면 비교' }).waitFor();
    assert.equal(calls, 1);
    await page.screenshot({ path: path.join(process.env.WHATIF_QA_DIR || '.', 'regime-history.png') });
    await panel.getByRole('button', { name: '시장국면 분석', exact: true }).click();
    await page.locator('.mrx-root').waitFor();
    await page.waitForFunction(() => document.querySelector('.mrx-kpi-main'));
    assert.equal(await page.locator('dialog.fig-analysis-detail').count(), 0);
    assert.equal(calls, 1);

    // Error/retry and an empty list use the same existing history panel.
    await page.reload();
    fail = true;
    await page.evaluate(() => {
      document.querySelector('#trigger').onclick = () => window.whatIfAnalysisDetail({
        trigger: document.querySelector('#trigger'), data: { horizon: 20, assets: [{ asset_id: '000660', baseline_model_return_pct: 0, scenario_return_pct: -1 }] },
        modelLabel: '검증 모델', conditions: { rate: 0, fx: 0, oil: 0, vix: 0 }, quotes: {}, name: () => 'SK하이닉스',
        historicalCases: async (code, signal, options) => ({ kind: 'market-regime', snapshot: await window.whatIfMarketRegimeData.load({ signal, ...options }) })
      });
    });
    await page.getByRole('button', { name: '분석 상세', exact: true }).click();
    await page.getByRole('tab', { name: '과거의 시장' }).click();
    await panel.getByRole('alert').waitFor();
    assert.match(await panel.innerText(), /아직 준비되지 않았습니다/);
    fail = false;
    empty = true;
    await panel.getByRole('button', { name: '다시 조회' }).click();
    await panel.getByText('현재 시장국면 데이터에 유사 과거 시기가 없습니다.').waitFor();
    assert.deepEqual(errors, []);
    const html = fs.readFileSync(path.join(site, 'index.html'), 'utf8');
    assert.match(html, /시장국면<br>분석/);
    assert.doesNotMatch(html, /시나리오 국면|시나리오<br>국면/);
    console.log('PASS history layout, shared data, selection, error/retry, empty data, menu label');
  } finally {
    await browser.close();
    server.close();
  }
})().catch(error => { console.error(error); server.close(); process.exitCode = 1; });

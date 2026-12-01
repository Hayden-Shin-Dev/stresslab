const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');

const source = fs.readFileSync(
  path.join(__dirname, '../site/whatif-v6/assets/market-regime/market-regime-tab.js'),
  'utf8'
);

test('market regime popup header omits the snapshot date and model label chips', () => {
  const header = source.match(/function headHTML\(\) \{([\s\S]*?)\n  \}\n\n  function/);
  assert.ok(header, 'headHTML function must remain discoverable');
  assert.doesNotMatch(header[1], /기준일|국면 모델/);
  assert.match(header[1], /data-mrx-action="reload"/);
  assert.match(header[1], /data-mrx-action="close"/);
});

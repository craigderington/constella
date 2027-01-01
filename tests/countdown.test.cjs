// The project site and Explorer ship independently.
const { test } = require('node:test');
const assert = require('node:assert/strict');
const { readFileSync } = require('node:fs');
const { join } = require('node:path');

const read = path => readFileSync(join(__dirname, '..', path), 'utf8');
const home = read('site/index.html');
const web = 'explorer/internal/web/';
const timer = /countdown|class=["']launch["']|\.launch\b|launch-dismissed-|role=["']timer["']|2027-01-01T00:00:00Z/i;

test('the project site has no launch banner, timer code or styling', () => {
  assert.doesNotMatch(home, timer);
  assert.match(home, /href="#main">Skip to content/);
});

test('the landing page preserves the recovery identity and the launch hold', () => {
  const recovery = JSON.parse(read('release/testnet-recovery-1.json'));
  assert.ok(home.includes(recovery.chain_id));
  assert.doesNotMatch(home, /2094b0868a27b032|a8f4562e57e74f9d/);
  assert.ok(home.includes('Mainnet is on hold.'));
  assert.ok(home.includes('TEST COINS HAVE NO MONETARY VALUE'));
});

test('Explorer omits the countdown from templates, styles and scripts', () => {
  for (const file of ['templates/layout.html', 'static/explorer.css', 'static/explorer.js']) {
    assert.doesNotMatch(read(web + file), timer, file);
  }
});

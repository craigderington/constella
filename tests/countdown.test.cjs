// Run with node --test tests/countdown.test.cjs. Both sites ship independently.
const { test } = require('node:test');
const assert = require('node:assert/strict');
const { readFileSync } = require('node:fs');
const { join } = require('node:path');
const vm = require('node:vm');

const read = path => readFileSync(join(__dirname, '..', path), 'utf8');
const home = read('site/index.html');
const web = 'explorer/internal/web/';
const layout = read(web + 'templates/layout.html');
const banner = layout.match(/<aside class="launch"[\s\S]*?<\/aside>/)[0];
const target = banner.match(/datetime="([^"]+)"/)[1];
const script = home.split(banner + '\n<script>\n')[1].split('</script>')[0];

test('both sites use the same UTC target and timer', () => {
  assert.equal(target, '2027-01-01T00:00:00Z');
  assert.match(banner, /Target · Jan 1, 2027 · 00:00 UTC/);
  assert.ok(read(web + 'static/explorer.js').includes(script));
});

test('the landing page preserves the recovery identity and the launch hold', () => {
  const recovery = JSON.parse(read('release/testnet-recovery-1.json'));
  assert.ok(home.includes(recovery.chain_id));
  assert.ok(!home.includes('2094b0868a27b032'));
  assert.ok(home.includes('Mainnet is on hold.'));
  assert.ok(banner.includes('Proposed mainnet launch'));
});

test('the timer catches up after sleep and retires at the target', () => {
  let now = Date.parse(target) - 93784000;
  let tick, dismiss;
  const digits = [{}, {}, {}, {}];
  const elements = {
    time: { dateTime: target },
    button: { addEventListener: (_, fn) => { dismiss = fn; } },
  };
  const launch = {
    hidden: true,
    querySelector: key => elements[key],
    querySelectorAll: () => digits,
  };
  const start = () => vm.runInNewContext(script, {
    Date: { parse: Date.parse, now: () => now },
    document: { querySelector: () => launch, addEventListener() {}, removeEventListener() {} },
    setTimeout: fn => { tick = fn; },
    clearTimeout: () => { tick = undefined; },
  });
  start();
  assert.equal(launch.hidden, false);
  assert.deepEqual(digits.map(d => d.textContent), ['01', '02', '03', '04']);
  now = Date.parse(target) - 1;
  tick();
  assert.deepEqual(digits.map(d => d.textContent), ['00', '00', '00', '01']);
  now++;
  tick();
  assert.equal(launch.hidden, true);
  assert.equal(tick, undefined);
  start();
  assert.equal(launch.hidden, true);
  now -= 1000;
  start();
  dismiss();
  assert.equal(launch.hidden, true);
  assert.equal(tick, undefined);
});

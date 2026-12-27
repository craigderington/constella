// Refresh live pages in place every 10 s; the chart only animates on first load.
(() => {
  // Age the actual last check even while polling is paused or unavailable.
  function updateCheckAge() {
    const label = document.querySelector('#ledger-status time[datetime]');
    if (!label) return;
    const checked = Date.parse(label.dateTime);
    if (!Number.isFinite(checked)) return;
    const seconds = Math.max(0, Math.floor((Date.now() - checked) / 1000));
    label.textContent = seconds < 60 ? `${seconds}s ago`
      : seconds < 3600 ? `${Math.floor(seconds / 60)}m ago`
      : seconds < 172800 ? `${Math.floor(seconds / 3600)}h ago`
      : `${Math.floor(seconds / 86400)}d ago`;
  }
  updateCheckAge();
  setInterval(updateCheckAge, 1000);
  if (!document.querySelector('[data-live]')) return;
  const chain = document.querySelector('.net-id code').textContent;
  document.documentElement.classList.add('armed');
  let refreshing = false;
  setInterval(async () => {
    if (refreshing || document.hidden || document.activeElement?.name === 'q') return;
    refreshing = true;
    try {
      const r = await fetch(location.href, {
        headers: { 'X-Partial': '2', 'X-Constella-Chain-ID': chain }, cache: 'no-store'
      });
      if (r.status === 409 || (r.ok && r.headers.get('X-Constella-Chain-ID') !== chain)) {
        document.getElementById('ledger-status').textContent = 'Network changed. Reload the Explorer.';
        return;
      }
      if (!r.ok) return;
      const fresh = new DOMParser().parseFromString(await r.text(), 'text/html');
      const ids = ['live', 'ledger-status', 'peer-status'];
      if (ids.some(id => !fresh.getElementById(id))) return;
      document.documentElement.classList.add('settled');
      for (const id of ids) {
        document.getElementById(id).innerHTML = fresh.getElementById(id).innerHTML;
      }
      updateCheckAge();
    } catch {} finally { refreshing = false; }
  }, 10000);
})();

// The target is provisional. Reaching it does not confirm a launch.
(() => {
  const banner = document.querySelector('.launch');
  if (!banner) return;
  const target = Date.parse(banner.querySelector('time').dateTime);
  const key = 'launch-dismissed-' + target;
  try { if (sessionStorage.getItem(key)) return; } catch {}
  const digits = banner.querySelectorAll('.launch-clock b');
  let timeout;
  function stop() {
    clearTimeout(timeout);
    document.removeEventListener('visibilitychange', update);
    banner.hidden = true;
  }
  function update() {
    clearTimeout(timeout);
    const ms = target - Date.now();
    if (!(ms > 0)) return stop();
    const s = Math.ceil(ms / 1000);
    const values = [Math.floor(s / 86400), Math.floor(s / 3600) % 24, Math.floor(s / 60) % 60, s % 60];
    digits.forEach((digit, i) => {
      const value = String(values[i]).padStart(2, '0');
      if (digit.textContent !== value) digit.textContent = value;
    });
    banner.hidden = false;
    if (!document.hidden) timeout = setTimeout(update, ms % 1000 || 1000);
  }
  banner.querySelector('button').addEventListener('click', () => {
    stop();
    try { sessionStorage.setItem(key, '1'); } catch {}
  });
  document.addEventListener('visibilitychange', update);
  update();
})();

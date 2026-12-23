(() => {
  const pollMs = 8000;
  const seenKey = 'starving:list:version';
  const seenAtKey = 'starving:list:seen-at';
  const highlightSinceKey = 'starving:list:highlight-since';

  function makeToast() {
    let el = document.querySelector('.live-toast');
    if (el) return el;
    el = document.createElement('div');
    el.className = 'live-toast';
    el.setAttribute('role', 'status');
    el.setAttribute('aria-live', 'polite');
    el.innerHTML = `
      <div class="live-toast-dot" aria-hidden="true"></div>
      <div class="live-toast-body">
        <div class="live-toast-title">List updated</div>
        <div class="live-toast-text"></div>
      </div>
      <button type="button" class="live-toast-close" aria-label="Dismiss">×</button>
    `;
    el.querySelector('.live-toast-close').addEventListener('click', () => {
      el.classList.remove('is-visible');
    });
    document.body.appendChild(el);
    return el;
  }

  function showToast(text) {
    const el = makeToast();
    el.querySelector('.live-toast-text').textContent = text;
    el.classList.add('is-visible');
    clearTimeout(showToast._t);
    showToast._t = setTimeout(() => el.classList.remove('is-visible'), 5000);
  }

  function describeChange(state) {
    const recent = Array.isArray(state.recent) ? state.recent[0] : null;
    if (recent && recent.name) {
      const by = recent.added_by_email && recent.added_by_email !== 'voice-assistant@local'
        ? ` by ${recent.added_by_email}`
        : (recent.added_by_email === 'voice-assistant@local' ? ' via voice assistant' : '');
      if (recent.checked) return `${recent.name} was checked off${by}.`;
      return `${recent.name} was updated${by}.`;
    }
    return 'Someone updated the shopping list.';
  }

  function shouldNotify(state, prevVersion) {
    if (!state || !state.version) return false;
    if (!prevVersion) return false;
    if (state.version === prevVersion) return false;

    // Avoid noisy toasts for stale tabs; only notify for recent updates.
    const ts = state.latest_updated_at ? Date.parse(state.latest_updated_at) : NaN;
    if (!Number.isFinite(ts)) return true;
    const ageMs = Date.now() - ts;
    return ageMs < 2 * 60 * 1000;
  }

  async function poll() {
    try {
      const res = await fetch('/api/list/state', {
        headers: { 'Accept': 'application/json' },
        credentials: 'same-origin',
        cache: 'no-store',
      });
      if (!res.ok) return; // not signed in / not available
      const state = await res.json();
      const prev = localStorage.getItem(seenKey);
      if (!prev) {
        localStorage.setItem(seenKey, state.version || '');
        localStorage.setItem(seenAtKey, String(Date.now()));
        return;
      }
      if (state.version && state.version !== prev) {
        localStorage.setItem(seenKey, state.version);
        localStorage.setItem(seenAtKey, String(Date.now()));
        if (shouldNotify(state, prev)) {
          const nowIso = new Date().toISOString();
          localStorage.setItem(highlightSinceKey, state.latest_updated_at || nowIso);
          showToast(describeChange(state, prev));
          // Refresh so the list reflects the change. Delay slightly so toast is seen.
          setTimeout(() => {
            // Don't refresh if user is typing in the add box.
            const active = document.activeElement;
            const typing = active && (active.tagName === 'INPUT' || active.tagName === 'TEXTAREA');
            if (typing) return;
            window.location.reload();
          }, 1200);
        }
      }
    } catch (_) {
      // ignore transient network errors
    }
  }

  function applyHighlights() {
    const since = Date.parse(localStorage.getItem(highlightSinceKey) || '');
    if (!Number.isFinite(since)) return;
    const now = Date.now();
    if (now - since > 2 * 60 * 1000) {
      localStorage.removeItem(highlightSinceKey);
      return;
    }
    const items = document.querySelectorAll('.item[data-updated-at]');
    let marked = 0;
    items.forEach((el) => {
      const ts = Date.parse(el.getAttribute('data-updated-at') || '');
      if (Number.isFinite(ts) && ts >= since - 1000) {
        el.classList.add('just-updated');
        marked++;
      }
    });
    if (marked > 0) {
      setTimeout(() => {
        items.forEach((el) => el.classList.remove('just-updated'));
      }, 15000);
    }
  }

  function start() {
    // Only run on pages that show the list.
    if (!document.querySelector('.list-panel')) return;
    makeToast();
    applyHighlights();
    setTimeout(poll, 1500);
    setInterval(poll, pollMs);
    document.addEventListener('visibilitychange', () => {
      if (!document.hidden) poll();
    });
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', start);
  } else {
    start();
  }
})();

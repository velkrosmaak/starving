(() => {
  const QUEUE_KEY = 'starving:offlineQueue';
  const TEMP_PREFIX = 'tmp_';

  function loadQueue() {
    try {
      const v = JSON.parse(localStorage.getItem(QUEUE_KEY) || '[]');
      return Array.isArray(v) ? v : [];
    } catch (_) { return []; }
  }
  function saveQueue(q) {
    try { localStorage.setItem(QUEUE_KEY, JSON.stringify(q)); } catch (_) {}
  }
  function uid() {
    return 'q_' + Date.now().toString(36) + '_' + Math.random().toString(36).slice(2, 8);
  }
  function tempId() {
    return TEMP_PREFIX + Date.now().toString(36) + '_' + Math.random().toString(36).slice(2, 8);
  }
  function isTempId(id) {
    return String(id || '').startsWith(TEMP_PREFIX);
  }

  function pendingCount() {
    return loadQueue().length;
  }

  function enqueue(action) {
    const q = loadQueue();
    q.push({ ...action, qid: action.qid || uid(), createdAt: new Date().toISOString() });
    saveQueue(q);
    window.dispatchEvent(new CustomEvent('starving:queue-changed'));
    return q[q.length - 1];
  }

  function removeByQid(qid) {
    saveQueue(loadQueue().filter((a) => a.qid !== qid));
    window.dispatchEvent(new CustomEvent('starving:queue-changed'));
  }

  function removeActionsForTempId(tempItemId) {
    const q = loadQueue().filter((a) => {
      if (a.type === 'add' && a.tempId === tempItemId) return false;
      if ((a.type === 'toggle' || a.type === 'delete') && a.itemId === tempItemId) return false;
      return true;
    });
    saveQueue(q);
    window.dispatchEvent(new CustomEvent('starving:queue-changed'));
  }

  function setTempAddChecked(tempItemId, checked) {
    const q = loadQueue();
    const a = q.find((x) => x.type === 'add' && x.tempId === tempItemId);
    if (a) {
      a.pendingChecked = !!checked;
      saveQueue(q);
    }
  }

  function getTempAdd(tempItemId) {
    return loadQueue().find((x) => x.type === 'add' && x.tempId === tempItemId) || null;
  }

  async function postJson(url, body) {
    const res = await fetch(url, {
      method: 'POST',
      headers: {
        'Accept': 'application/json',
        'X-Requested-With': 'fetch',
        ...(body !== undefined ? { 'Content-Type': 'application/json' } : {}),
      },
      credentials: 'same-origin',
      redirect: 'manual',
      body: body !== undefined ? JSON.stringify(body) : undefined,
    });
    return res;
  }

  let syncing = false;
  async function flushQueue() {
    if (syncing) return { ok: true, flushed: 0 };
    if (!navigator.onLine) return { ok: false, flushed: 0, offline: true };
    syncing = true;
    window.dispatchEvent(new CustomEvent('starving:sync-start'));
    let flushed = 0;
    try {
      // Process in order.
      while (true) {
        const q = loadQueue();
        if (!q.length) break;
        const action = q[0];
        let result;
        try {
          result = await runAction(action);
        } catch (_) {
          // Network error; stop and retry later.
          break;
        }
        if (result === 'retry') break;
        if (result === 'auth') {
          // Session expired; keep queue and let UI redirect on next real action.
          break;
        }
        // success or drop
        removeByQid(action.qid);
        flushed++;
      }
    } finally {
      syncing = false;
      window.dispatchEvent(new CustomEvent('starving:sync-end', { detail: { flushed } }));
      window.dispatchEvent(new CustomEvent('starving:queue-changed'));
    }
    return { ok: loadQueue().length === 0, flushed };
  }

  async function runAction(action) {
    if (action.type === 'add') {
      const res = await postJson('/items/add', { name: action.name, quantity: action.quantity || 1 });
      if (res.status === 401) return 'auth';
      if (!res.ok) {
        // Bad payload etc; drop it to avoid blocking queue forever.
        if (res.status >= 400 && res.status < 500) return 'drop';
        return 'retry';
      }
      const data = await res.json();
      const realItem = data && data.item;
      if (realItem) {
        // If the user toggled/deleted the temp item while waiting, respect that.
        const tempId = action.tempId;
        const stillWanted = !!document.querySelector('[data-item-id="' + CSS.escape(String(tempId)) + '"]');
        const tempEl = document.querySelector('[data-item-id="' + CSS.escape(String(tempId)) + '"]');
        const wantedChecked = !!(action.pendingChecked);
        const wasDeletedLocally = !stillWanted && action._deletedLocally;

        // Replace temp ID in DOM.
        if (tempEl) {
          tempEl.dataset.itemId = realItem.id;
          tempEl.dataset.pending = '0';
          tempEl.classList.remove('is-pending-sync');
          const toggleForm = tempEl.querySelector('.toggle-form');
          if (toggleForm) toggleForm.setAttribute('action', '/items/' + realItem.id + '/toggle');
          const deleteForm = tempEl.querySelector('form[action*="/delete"]');
          if (deleteForm) deleteForm.setAttribute('action', '/items/' + realItem.id + '/delete');
          const refreshForm = tempEl.querySelector('form[action*="/image-refresh"]');
          if (refreshForm) refreshForm.setAttribute('action', '/items/' + realItem.id + '/image-refresh');
          const checkbox = tempEl.querySelector('.checkbox');
          if (checkbox) checkbox.setAttribute('aria-label', 'Toggle ' + (realItem.name || 'item'));
        }

        // Update any queued actions that referenced the temp id.
        const q = loadQueue();
        let changed = false;
        for (const a of q) {
          if ((a.type === 'toggle' || a.type === 'delete') && a.itemId === tempId) {
            a.itemId = realItem.id;
            changed = true;
          }
        }
        if (changed) saveQueue(q);

        window.dispatchEvent(new CustomEvent('starving:item-synced', { detail: { tempId, item: realItem } }));

        // If user wanted it checked while offline, apply now (server item starts unchecked/reactivated).
        if (wantedChecked && realItem.checked !== true) {
          await postJson('/items/' + realItem.id + '/toggle');
        }
        // If user deleted it locally before sync completed, delete on server now.
        if (action._deletedLocally) {
          await postJson('/items/' + realItem.id + '/delete');
          return 'ok';
        }
      }
      return 'ok';
    }

    if (action.type === 'toggle') {
      // Skip if item no longer exists in DOM at all? Still try server; server 404 is harmless.
      const res = await postJson('/items/' + encodeURIComponent(action.itemId) + '/toggle');
      if (res.status === 401) return 'auth';
      if (res.status === 404) return 'drop';
      if (!res.ok) return res.status >= 400 && res.status < 500 ? 'drop' : 'retry';
      // If user toggled back-and-forth offline we may have queued redundant toggles.
      // Best-effort: if desired state is known, ensure final state matches.
      if (typeof action.desiredChecked === 'boolean') {
        try {
          const data = await res.json();
          const serverChecked = !!(data && data.item && data.item.checked);
          if (serverChecked !== action.desiredChecked) {
            await postJson('/items/' + encodeURIComponent(action.itemId) + '/toggle');
          }
        } catch (_) {}
      }
      return 'ok';
    }

    if (action.type === 'delete') {
      const res = await postJson('/items/' + encodeURIComponent(action.itemId) + '/delete');
      if (res.status === 401) return 'auth';
      if (res.status === 404) return 'drop';
      if (!res.ok) return res.status >= 400 && res.status < 500 ? 'drop' : 'retry';
      return 'ok';
    }

    if (action.type === 'clear_checked') {
      const res = await postJson('/items/clear-checked');
      if (res.status === 401) return 'auth';
      if (!res.ok) return res.status >= 400 && res.status < 500 ? 'drop' : 'retry';
      return 'ok';
    }

    return 'drop';
  }

  // Public API for live.js
  window.StarvingOffline = {
    loadQueue,
    saveQueue,
    enqueue,
    removeByQid,
    removeActionsForTempId,
    setTempAddChecked,
    getTempAdd,
    pendingCount,
    flushQueue,
    isTempId,
    tempId,
    postJson,
  };
})();

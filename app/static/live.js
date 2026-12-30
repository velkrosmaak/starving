(() => {
  const pollMs = 8000;
  const seenKey = 'starving:list:version';
  const seenAtKey = 'starving:list:seen-at';
  const highlightSinceKey = 'starving:list:highlight-since';
  const stateKey = 'starving:list:state';
  const offline = window.StarvingOffline;

  function loadJson(key) {
    try { const v = JSON.parse(localStorage.getItem(key) || 'null'); return v; } catch (_) { return null; }
  }
  function saveJson(key, value) {
    try { localStorage.setItem(key, JSON.stringify(value)); } catch (_) {}
  }

  function isOnline() { return navigator.onLine !== false; }

  function makeSyncBanner() {
    let el = document.querySelector('.sync-banner');
    if (el) return el;
    el = document.createElement('div');
    el.className = 'sync-banner';
    el.setAttribute('role', 'status');
    el.setAttribute('aria-live', 'polite');
    el.innerHTML = '<span class="sync-dot" aria-hidden="true"></span><span class="sync-text"></span><button type="button" class="sync-retry btn btn-ghost btn-small">Sync now</button>';
    el.querySelector('.sync-retry').addEventListener('click', async () => {
      await flushPending();
    });
    const main = document.querySelector('.main');
    if (main) main.insertBefore(el, main.firstChild);
    else document.body.appendChild(el);
    return el;
  }

  function updateSyncBanner(state) {
    const el = makeSyncBanner();
    const pending = offline ? offline.pendingCount() : 0;
    const online = isOnline();
    let text = '';
    let show = false;
    if (!online) {
      text = pending ? `Offline — ${pending} change${pending === 1 ? '' : 's'} will sync when you're back online.` : "Offline — you can still tick items off; changes will sync when you're back online.";
      show = true;
      el.classList.add('is-offline');
      el.classList.remove('is-syncing');
    } else if (state === 'syncing') {
      text = `Back online — syncing ${pending || ''} change${pending === 1 ? '' : 's'}…`.replace('  ', ' ');
      show = true;
      el.classList.remove('is-offline');
      el.classList.add('is-syncing');
    } else if (pending > 0) {
      text = `${pending} change${pending === 1 ? '' : 's'} waiting to sync.`;
      show = true;
      el.classList.remove('is-offline', 'is-syncing');
    } else {
      el.classList.remove('is-offline', 'is-syncing');
      show = false;
    }
    el.querySelector('.sync-text').textContent = text;
    el.querySelector('.sync-retry').style.display = (online && pending > 0 && state !== 'syncing') ? '' : 'none';
    el.classList.toggle('is-visible', show);
  }

  async function flushPending() {
    if (!offline) return;
    if (!isOnline()) { updateSyncBanner(); return; }
    if (offline.pendingCount() === 0) { updateSyncBanner(); return; }
    updateSyncBanner('syncing');
    const r = await offline.flushQueue();
    updateSyncBanner();
    if (r && r.flushed > 0) {
      // Clear local pending markers; then reload to get authoritative full list.
      document.querySelectorAll('.is-pending-sync').forEach((el) => {
        el.classList.remove('is-pending-sync');
        el.dataset.pending = '0';
      });
      if (offline.pendingCount() === 0) {
        const active = document.activeElement;
        const typing = active && (active.tagName === 'INPUT' || active.tagName === 'TEXTAREA' || active.isContentEditable);
        if (!typing) {
          window.location.reload();
          return;
        }
      }
      await poll(true);
    }
  }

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

  function describeChange(state, prevState) {
    const recent = Array.isArray(state.recent) ? state.recent[0] : null;
    if (recent && recent.name) {
      const by = recent.added_by_email && recent.added_by_email !== 'voice-assistant@local'
        ? ` by ${recent.added_by_email}`
        : (recent.added_by_email === 'voice-assistant@local' ? ' via voice assistant' : '');
      if (prevState && typeof prevState.count === 'number' && typeof state.count === 'number' && state.count < prevState.count) {
        return `${recent.name} was removed${by}.`;
      }
      if (recent.checked) return `${recent.name} was checked off${by}.`;
      return `${recent.name} was updated${by}.`;
    }
    if (prevState && typeof prevState.count === 'number' && typeof state.count === 'number' && state.count < prevState.count) {
      return 'An item was removed from the list.';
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

  function animateRemove(el) {
    if (!el || el.dataset.removing === '1') return Promise.resolve();
    el.dataset.removing = '1';
    const h = el.getBoundingClientRect().height;
    el.style.maxHeight = h + 'px';
    // force reflow then collapse
    el.getBoundingClientRect();
    el.classList.add('is-leaving');
    return new Promise((resolve) => {
      let done = false;
      const finish = () => {
        if (done) return;
        done = true;
        const group = el.closest('.group');
        el.remove();
        cleanupGroup(group);
        resolve();
      };
      el.addEventListener('transitionend', (e) => {
        if (e.propertyName === 'max-height') finish();
      }, { once: true });
      setTimeout(finish, 320);
    });
  }

  function cleanupGroup(group) {
    if (!group) return;
    const items = group.querySelectorAll('.item');
    const count = group.querySelector('.group-count');
    if (count) count.textContent = String(items.length);
    if (items.length === 0) group.remove();
    updateTotal();
    maybeShowEmpty();
  }

  function updateTotal() {
    const total = document.querySelectorAll('.item').length;
    const el = document.querySelector('.list-panel-head .muted.small');
    if (el) el.textContent = total + ' item' + (total === 1 ? '' : 's');
  }

  function maybeShowEmpty() {
    const listPanel = document.querySelector('.list-panel');
    if (!listPanel) return;
    if (document.querySelector('.item')) return;
    let empty = listPanel.querySelector('.empty');
    if (!empty) {
      const groups = listPanel.querySelector('.groups');
      if (groups) groups.remove();
      empty = document.createElement('div');
      empty.className = 'empty';
      empty.innerHTML = '<div class="empty-icon" aria-hidden="true">🧺</div><h3>Your list is empty</h3><p class="muted">Add something above — suggestions from your regulars appear as you type.</p>';
      listPanel.appendChild(empty);
    }
  }

  function getItemById(id) {
    return document.querySelector('.item[data-item-id="' + CSS.escape(String(id)) + '"]');
  }

  function escapeHtml(s) {
    return String(s).replace(/[&<>"']/g, (c) => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  }

  function ensureGroup(category, checked) {
    const groups = document.querySelector('.groups');
    if (!groups) return null;
    const existing = Array.from(groups.querySelectorAll('.group')).find((g) => {
      const name = g.querySelector('.group-name');
      return name && name.textContent.trim() === category && g.classList.contains('group-checked') === !!checked;
    });
    if (existing) return existing;
    const group = document.createElement('div');
    group.className = 'group' + (checked ? ' group-checked' : '');
    group.innerHTML = '<div class="group-head"><h3 class="group-name"></h3><span class="group-count">0</span></div><ul class="items"></ul>';
    group.querySelector('.group-name').textContent = category;
    if (checked) {
      groups.appendChild(group);
    } else {
      const checkedGroup = groups.querySelector('.group-checked');
      if (checkedGroup) groups.insertBefore(group, checkedGroup);
      else groups.appendChild(group);
    }
    return group;
  }

  function renderItem(item) {
    const li = document.createElement('li');
    li.className = 'item' + (item.checked ? ' is-checked' : '') + ' is-entering';
    li.dataset.itemId = item.id;
    li.dataset.updatedAt = item.updated_at || '';
    li.dataset.addedBy = item.added_by_email || '';
    const qty = item.quantity && item.quantity > 1 ? '<span class="qty-badge">×' + Number(item.quantity) + '</span>' : '';
    const by = item.added_by_email
      ? '<span class="meta-dot" aria-hidden="true">·</span><span class="meta-by">added by ' + escapeHtml(item.added_by_email === 'voice-assistant@local' ? 'voice assistant' : item.added_by_email) + '</span>'
      : '';
    const thumb = item.image_url
      ? '<img src="' + escapeHtml(item.image_url) + '" alt="" loading="lazy">'
      : '<div class="thumb-fallback" aria-hidden="true">' + escapeHtml((item.name || '?').slice(0, 1).toUpperCase()) + '</div>';
    li.innerHTML = `
      <form method="post" action="/items/${item.id}/toggle" class="toggle-form">
        <button class="checkbox" type="submit" aria-label="Toggle ${escapeHtml(item.name)}" aria-pressed="${item.checked ? 'true' : 'false'}">
          <span class="checkbox-box">${item.checked ? '✓' : ''}</span>
        </button>
      </form>
      <div class="item-thumb">${thumb}</div>
      <div class="item-body">
        <div class="item-name-row"><span class="item-name">${escapeHtml(item.name)}</span>${qty}</div>
        <div class="item-meta"><span class="meta-cat">${escapeHtml(item.category || 'Other')}</span>${by}</div>
      </div>
      <div class="item-actions">
        <form method="post" action="/items/${item.id}/image-refresh" class="inline-form">
          <button class="icon-btn" type="submit" title="Refresh image" aria-label="Refresh image">↻</button>
        </form>
        <form method="post" action="/items/${item.id}/delete" class="inline-form">
          <button class="icon-btn icon-btn-danger" type="submit" title="Delete" aria-label="Delete">✕</button>
        </form>
      </div>`;
    wireItem(li);
    return li;
  }

  function upsertItem(item, highlight) {
    const existing = getItemById(item.id);
    if (existing) {
      // If unchanged in place, just update attributes/content that matter.
      const sameGroup = (existing.closest('.group-name')?.textContent || '') === item.category; // not used; simpler to replace
      const wasChecked = existing.classList.contains('is-checked');
      const needsMove = existing.closest('.group')?.classList.contains('group-checked') !== !!item.checked ||
        existing.closest('.group')?.querySelector('.group-name')?.textContent.trim() !== item.category ||
        (existing.querySelector('.item-name')?.textContent || '') !== item.name ||
        (existing.querySelector('.qty-badge')?.textContent || '') !== (item.quantity && item.quantity > 1 ? '×' + item.quantity : '');
      if (!needsMove && wasChecked === !!item.checked) {
        existing.dataset.updatedAt = item.updated_at || '';
        if (highlight) markUpdated(existing);
        return;
      }
      const group = existing.closest('.group');
      const replacement = renderItem(item);
      existing.replaceWith(replacement);
      cleanupGroup(group);
      // ensure group counts for destination
      const dest = replacement.closest('.group');
      if (dest) { const c = dest.querySelector('.group-count'); if (c) c.textContent = String(dest.querySelectorAll('.item').length); }
      updateTotal();
      if (highlight) markUpdated(replacement);
      return;
    }
    const panel = document.querySelector('.list-panel');
    if (!panel) return;
    let groups = panel.querySelector('.groups');
    if (!groups) {
      const empty = panel.querySelector('.empty');
      if (empty) empty.remove();
      groups = document.createElement('div');
      groups.className = 'groups';
      panel.appendChild(groups);
    }
    const group = ensureGroup(item.category || 'Other', !!item.checked);
    if (!group) return;
    const ul = group.querySelector('.items');
    ul.appendChild(replacement = renderItem(item));
    const c = group.querySelector('.group-count');
    if (c) c.textContent = String(group.querySelectorAll('.item').length);
    updateTotal();
    if (highlight) markUpdated(replacement);
  }

  function markUpdated(el) {
    el.classList.add('just-updated');
    setTimeout(() => el.classList.remove('just-updated'), 15000);
  }

  function applyRemoteState(state, prevState) {
    const recent = Array.isArray(state.recent) ? state.recent : [];
    const recentIds = new Set(recent.map((i) => i.id));
    const prevIds = new Set(((prevState && prevState.recent) || []).map((i) => i.id));

    // Remove items that disappeared (checked off + cleared, or deleted).
    // We can only know exact IDs when we saw them before; otherwise reconcile by
    // removing DOM items not present in recent when counts dropped and recent is small.
    const prevRecent = (prevState && prevState.recent) || [];
    prevRecent.forEach((prevItem) => {
      if (!recentIds.has(prevItem.id) && getItemById(prevItem.id)) {
        // If the item is gone from recent, it may have been removed or just fallen out of top-5.
        // Only animate-remove when the overall count decreased or the item is no longer expected.
        const countDropped = prevState && typeof prevState.count === 'number' && typeof state.count === 'number' && state.count < prevState.count;
        if (countDropped) animateRemove(getItemById(prevItem.id));
      }
    });

    // If count dropped but we couldn't match by recent ID (e.g. deleted older item not in recent),
    // fall back to fetching full truth via a lightweight reload-less reconciliation: remove checked DOM
    // items that no longer appear after a state refetch by comparing counts via /items? not available.
    // Instead, when a drop is detected and no specific item matched, reload only if not typing.
    const countDropped = prevState && typeof prevState.count === 'number' && typeof state.count === 'number' && state.count < prevState.count;
    const removedSomething = prevRecent.some((p) => !recentIds.has(p.id) && !getItemById(p.id));
    if (countDropped && !prevRecent.some((p) => !recentIds.has(p.id))) {
      // No recent disappeared candidate; safest no-reload fallback: remove checked items visually when cleared-checked likely happened.
      if (state.unchecked_count === state.count) {
        document.querySelectorAll('.item.is-checked').forEach((el) => animateRemove(el));
      } else {
        // Can't map exact item; soft reload only when safe.
        scheduleSoftReload();
      }
    }

    // Upsert/update recent items (adds/renames/check toggles).
    recent.forEach((item) => {
      const el = getItemById(item.id);
      const changed = !el || (el.dataset.updatedAt || '') !== (item.updated_at || '') || el.classList.contains('is-checked') !== !!item.checked;
      if (changed) upsertItem(item, true);
    });
  }

  let reloadTimer = null;
  function scheduleSoftReload() {
    clearTimeout(reloadTimer);
    reloadTimer = setTimeout(() => {
      const active = document.activeElement;
      const typing = active && (active.tagName === 'INPUT' || active.tagName === 'TEXTAREA' || active.isContentEditable);
      if (typing) return;
      window.location.reload();
    }, 800);
  }

  function itemFromEl(el) {
    const name = el.querySelector('.item-name')?.textContent?.trim() || '';
    const qtyText = el.querySelector('.qty-badge')?.textContent || '';
    const quantity = qtyText ? parseInt(qtyText.replace(/[^0-9]/g, ''), 10) || 1 : 1;
    const img = el.querySelector('.item-thumb img');
    return {
      id: el.dataset.itemId,
      name,
      name_norm: name.toLowerCase(),
      category: el.querySelector('.meta-cat')?.textContent?.trim() || 'Other',
      image_url: img ? img.getAttribute('src') : null,
      checked: el.classList.contains('is-checked'),
      quantity,
      added_by_email: el.dataset.addedBy || null,
      updated_at: new Date().toISOString(),
    };
  }

  function markPending(el, pending) {
    if (!el) return;
    el.dataset.pending = pending ? '1' : '0';
    el.classList.toggle('is-pending-sync', !!pending);
  }

  async function postItemAction(form, animateEl) {
    const url = form.getAttribute('action') || '';
    const isToggle = /\/toggle\b/.test(url);
    const isDelete = /\/delete\b/.test(url);
    const itemId = animateEl ? animateEl.dataset.itemId : null;

    // Offline / temp-item handling.
    if (offline && itemId && offline.isTempId(itemId)) {
      if (isToggle) {
        const nowChecked = !animateEl.classList.contains('is-checked');
        animateEl.classList.toggle('is-checked', nowChecked);
        const box = animateEl.querySelector('.checkbox-box');
        if (box) box.textContent = nowChecked ? '✓' : '';
        const btn = animateEl.querySelector('.checkbox');
        if (btn) btn.setAttribute('aria-pressed', nowChecked ? 'true' : 'false');
        // Move to correct group visually.
        const item = itemFromEl(animateEl);
        item.checked = nowChecked;
        const group = animateEl.closest('.group');
        const replacement = renderItem(item);
        replacement.dataset.itemId = itemId;
        markPending(replacement, true);
        animateEl.replaceWith(replacement);
        cleanupGroup(group);
        const dest = replacement.closest('.group');
        if (dest) { const c = dest.querySelector('.group-count'); if (c) c.textContent = String(dest.querySelectorAll('.item').length); }
        offline.setTempAddChecked(itemId, nowChecked);
        updateSyncBanner();
        return true;
      }
      if (isDelete) {
        const tempAdd = offline.getTempAdd(itemId);
        if (tempAdd) { tempAdd._deletedLocally = true; offline.saveQueue(offline.loadQueue().map(a => a.qid === tempAdd.qid ? tempAdd : a)); }
        offline.removeActionsForTempId(itemId);
        await animateRemove(animateEl);
        updateSyncBanner();
        return true;
      }
    }

    if (offline && !isOnline()) {
      if (isToggle && animateEl) {
        const item = itemFromEl(animateEl);
        item.checked = !item.checked;
        const group = animateEl.closest('.group');
        const replacement = renderItem(item);
        replacement.dataset.itemId = itemId;
        markPending(replacement, true);
        animateEl.replaceWith(replacement);
        cleanupGroup(group);
        const dest = replacement.closest('.group');
        if (dest) { const c = dest.querySelector('.group-count'); if (c) c.textContent = String(dest.querySelectorAll('.item').length); }
        offline.enqueue({ type: 'toggle', itemId: itemId, desiredChecked: item.checked });
        updateSyncBanner();
        return true;
      }
      if (isDelete && animateEl) {
        offline.enqueue({ type: 'delete', itemId: itemId });
        await animateRemove(animateEl);
        updateSyncBanner();
        return true;
      }
      // Other actions (e.g. image refresh) need network.
      showToast("You're offline — this action needs a connection.");
      return true;
    }

    try {
      const res = await fetch(url, {
        method: 'POST',
        headers: { 'Accept': 'application/json', 'X-Requested-With': 'fetch' },
        credentials: 'same-origin',
      });
      if (!res.ok) {
        if (res.status === 401) { window.location.href = '/login'; return true; }
        form.submit();
        return true;
      }
      const data = await res.json();
      if (animateEl) await animateRemove(animateEl);
      if (data && data.list) {
        localStorage.setItem(seenKey, data.list.version || '');
        saveJson(stateKey, data.list);
      }
      if (data && data.item && !animateEl) {
        upsertItem(data.item, false);
      }
      if (data && data.item && animateEl) {
        upsertItem(data.item, false);
      }
      if (data && Array.isArray(data.deleted_ids)) {
        data.deleted_ids.forEach((id) => { const el = getItemById(id); if (el) animateRemove(el); });
      }
      updateTotal();
      return true;
    } catch (_) {
      // Network failure mid-request: queue it if possible.
      if (offline && (isToggle || isDelete) && itemId) {
        if (isToggle && animateEl) {
          const item = itemFromEl(animateEl);
          item.checked = !item.checked;
          const group = animateEl.closest('.group');
          const replacement = renderItem(item);
          replacement.dataset.itemId = itemId;
          markPending(replacement, true);
          animateEl.replaceWith(replacement);
          cleanupGroup(group);
          const dest = replacement.closest('.group');
          if (dest) { const c = dest.querySelector('.group-count'); if (c) c.textContent = String(dest.querySelectorAll('.item').length); }
          offline.enqueue({ type: 'toggle', itemId: itemId, desiredChecked: item.checked });
          updateSyncBanner();
          return true;
        }
        if (isDelete && animateEl) {
          offline.enqueue({ type: 'delete', itemId: itemId });
          await animateRemove(animateEl);
          updateSyncBanner();
          return true;
        }
      }
      form.submit();
      return true;
    }
  }

  function wireItem(itemEl) {
    const toggleForm = itemEl.querySelector('.toggle-form');
    if (toggleForm && !toggleForm.dataset.wired) {
      toggleForm.dataset.wired = '1';
      toggleForm.addEventListener('submit', async (e) => {
        e.preventDefault();
        if (toggleForm.dataset.busy) return;
        toggleForm.dataset.busy = '1';
        await postItemAction(toggleForm, itemEl);
        delete toggleForm.dataset.busy;
      });
    }
    const deleteForm = itemEl.querySelector('form[action*="/delete"]');
    if (deleteForm && !deleteForm.dataset.wired) {
      deleteForm.dataset.wired = '1';
      deleteForm.addEventListener('submit', async (e) => {
        e.preventDefault();
        if (deleteForm.dataset.busy) return;
        const name = itemEl.querySelector('.item-name')?.textContent?.trim() || 'this item';
        if (!confirm('Delete ' + name + '?')) return;
        deleteForm.dataset.busy = '1';
        await postItemAction(deleteForm, itemEl);
        delete deleteForm.dataset.busy;
      });
    }
  }

  function wireAddForm() {
    const addForm = document.querySelector('form.add-form[action="/items/add"]');
    if (!addForm || addForm.dataset.wired) return;
    addForm.dataset.wired = '1';
    addForm.addEventListener('submit', async (e) => {
      e.preventDefault();
      if (addForm.dataset.busy) return;
      const nameInput = addForm.querySelector('input[name="name"]');
      const qtyInput = addForm.querySelector('input[name="quantity"]');
      if (!nameInput || !nameInput.value.trim()) return;
      const rawName = nameInput.value.trim();
      const quantity = Math.max(1, parseInt((qtyInput && qtyInput.value) || '1', 10) || 1);
      addForm.dataset.busy = '1';

      const doLocalAdd = () => {
        const temp = offline ? offline.tempId() : ('tmp_' + Date.now());
        const item = {
          id: temp,
          name: rawName,
          name_norm: rawName.toLowerCase(),
          category: 'Other',
          image_url: null,
          checked: false,
          quantity,
          added_by_email: null,
          updated_at: new Date().toISOString(),
          _pending: true,
        };
        upsertItem(item, true);
        const el = getItemById(temp);
        if (el) markPending(el, true);
        if (offline) offline.enqueue({ type: 'add', tempId: temp, name: rawName, quantity });
        nameInput.value = '';
        if (qtyInput) qtyInput.value = '1';
        updateSyncBanner();
        window.dispatchEvent(new CustomEvent('starving:item-added', { detail: item }));
      };

      try {
        if (offline && !isOnline()) {
          doLocalAdd();
          return;
        }
        const res = await fetch(addForm.getAttribute('action') || '/items/add', {
          method: 'POST',
          body: new FormData(addForm),
          headers: { 'Accept': 'application/json', 'X-Requested-With': 'fetch' },
          credentials: 'same-origin',
        });
        if (!res.ok) {
          if (res.status === 401) { window.location.href = '/login'; return; }
          addForm.submit();
          return;
        }
        const data = await res.json();
        if (data && data.item) {
          nameInput.value = '';
          if (qtyInput) qtyInput.value = '1';
          if (data.list) {
            localStorage.setItem(seenKey, data.list.version || '');
            saveJson(stateKey, data.list);
          }
          upsertItem(data.item, true);
          window.dispatchEvent(new CustomEvent('starving:item-added', { detail: data.item }));
        } else {
          window.location.reload();
          return;
        }
      } catch (_) {
        // Network dropped mid-submit: keep the add locally.
        if (offline) {
          doLocalAdd();
          return;
        }
        addForm.submit();
        return;
      } finally {
        delete addForm.dataset.busy;
      }
      nameInput.focus();
    });
  }

  function wireExisting() {
    wireAddForm();
    document.querySelectorAll('.item').forEach(wireItem);
    // clear-checked: ajax + animate + offline queue
    const clearForm = document.querySelector('form[action="/items/clear-checked"]');
    if (clearForm && !clearForm.dataset.wired) {
      clearForm.dataset.wired = '1';
      clearForm.addEventListener('submit', async (e) => {
        e.preventDefault();
        if (clearForm.dataset.busy) return;
        if (!confirm('Remove all checked items?')) return;
        clearForm.dataset.busy = '1';
        const checked = Array.from(document.querySelectorAll('.item.is-checked'));
        try {
          if (offline && !isOnline()) {
            // Remove temp-id items locally; queue real deletions/clear as needed.
            const realIds = [];
            for (const el of checked) {
              const id = el.dataset.itemId;
              if (offline.isTempId(id)) {
                const tempAdd = offline.getTempAdd(id);
                if (tempAdd) { tempAdd._deletedLocally = true; offline.saveQueue(offline.loadQueue().map(a => a.qid === tempAdd.qid ? tempAdd : a)); }
                offline.removeActionsForTempId(id);
              } else {
                realIds.push(id);
              }
            }
            if (realIds.length) offline.enqueue({ type: 'clear_checked' });
            await Promise.all(checked.map((el) => animateRemove(el)));
            updateTotal();
            maybeShowEmpty();
            updateSyncBanner();
            return;
          }

          const res = await fetch('/items/clear-checked', {
            method: 'POST',
            headers: { 'Accept': 'application/json', 'X-Requested-With': 'fetch' },
            credentials: 'same-origin',
          });
          if (!res.ok) { clearForm.submit(); return; }
          const data = await res.json();
          await Promise.all(checked.map((el) => animateRemove(el)));
          if (data && data.list) {
            localStorage.setItem(seenKey, data.list.version || '');
            saveJson(stateKey, data.list);
          }
          updateTotal();
          maybeShowEmpty();
        } catch (_) {
          if (offline) {
            const realIds = [];
            for (const el of checked) {
              const id = el.dataset.itemId;
              if (offline.isTempId(id)) {
                offline.removeActionsForTempId(id);
              } else {
                realIds.push(id);
              }
            }
            if (realIds.length) offline.enqueue({ type: 'clear_checked' });
            await Promise.all(checked.map((el) => animateRemove(el)));
            updateTotal();
            maybeShowEmpty();
            updateSyncBanner();
          } else {
            clearForm.submit();
          }
        } finally {
          delete clearForm.dataset.busy;
        }
      });
    }
  }

  async function poll(force) {
    try {
      // When there are local pending changes, don't reconcile from server (it would fight local state).
      const hasPending = offline && offline.pendingCount() > 0;
      const res = await fetch('/api/list/state', {
        headers: { 'Accept': 'application/json' },
        credentials: 'same-origin',
        cache: 'no-store',
      });
      if (!res.ok) return; // not signed in / not available
      const state = await res.json();
      const prev = localStorage.getItem(seenKey);
      const prevState = loadJson(stateKey);
      if (!prev) {
        localStorage.setItem(seenKey, state.version || '');
        localStorage.setItem(seenAtKey, String(Date.now()));
        saveJson(stateKey, state);
        return;
      }
      if (state.version && state.version !== prev) {
        localStorage.setItem(seenKey, state.version);
        localStorage.setItem(seenAtKey, String(Date.now()));
        saveJson(stateKey, state);
        if (shouldNotify(state, prev)) {
          showToast(describeChange(state, prevState));
        }
        if (!hasPending || force) {
          applyRemoteState(state, prevState);
        }
      } else {
        saveJson(stateKey, state);
        if (force && !hasPending) applyRemoteState(state, prevState);
      }
    } catch (_) {
      // ignore transient network errors
      updateSyncBanner();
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
    makeSyncBanner();
    wireExisting();
    applyHighlights();
    updateSyncBanner();

    // Register service worker for offline support.
    if ('serviceWorker' in navigator) {
      navigator.serviceWorker.register('/sw.js', { scope: '/' }).catch(() => {});
    }

    // Flush any queued offline actions on load/return.
    flushPending();
    // Prime stored state so first remote change can be diffed.
    poll();
    setInterval(poll, pollMs);
    document.addEventListener('visibilitychange', () => {
      if (!document.hidden) { updateSyncBanner(); flushPending(); poll(); }
    });
    window.addEventListener('online', () => { updateSyncBanner('syncing'); flushPending(); });
    window.addEventListener('offline', () => { updateSyncBanner(); });
    window.addEventListener('starving:queue-changed', () => { updateSyncBanner(); });
    window.addEventListener('starving:sync-start', () => { updateSyncBanner('syncing'); });
    window.addEventListener('starving:sync-end', () => { updateSyncBanner(); });
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', start);
  } else {
    start();
  }
})();

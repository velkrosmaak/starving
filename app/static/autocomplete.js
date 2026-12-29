(() => {
  const input = document.getElementById('add-item-input');
  const listEl = document.getElementById('add-item-suggestions');
  const dataEl = document.getElementById('regulars-data');
  if (!input || !listEl || !dataEl) return;

  let regulars = [];
  try {
    const parsed = JSON.parse(dataEl.textContent || '[]');
    if (Array.isArray(parsed)) regulars = parsed.filter((r) => r && r.name);
  } catch (_) {
    regulars = [];
  }

  let matches = [];
  let activeIndex = -1;
  const MAX_RESULTS = 8;

  function escapeHtml(s) {
    return String(s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  }

  function findMatches(query) {
    const q = query.trim().toLowerCase();
    if (!q) return [];
    const scored = [];
    for (const item of regulars) {
      const name = (item.name_norm || item.name || '').toLowerCase();
      const idx = name.indexOf(q);
      if (idx === -1) continue;
      // Prefer prefix matches, then word-boundary matches, then earlier substring matches.
      const rank = idx === 0 ? 0 : (/\s/.test(name[idx - 1]) ? 1 : 2);
      scored.push({ item, rank, idx });
    }
    scored.sort((a, b) => {
      if (a.rank !== b.rank) return a.rank - b.rank;
      if (a.idx !== b.idx) return a.idx - b.idx;
      const ca = a.item.count || 0;
      const cb = b.item.count || 0;
      if (ca !== cb) return cb - ca;
      return String(a.item.name).localeCompare(String(b.item.name));
    });
    return scored.slice(0, MAX_RESULTS).map((s) => s.item);
  }

  function close() {
    matches = [];
    activeIndex = -1;
    listEl.hidden = true;
    listEl.innerHTML = '';
    input.setAttribute('aria-expanded', 'false');
    input.removeAttribute('aria-activedescendant');
  }

  function highlight(index) {
    activeIndex = index;
    const options = listEl.querySelectorAll('.ac-option');
    options.forEach((el, i) => {
      const active = i === activeIndex;
      el.classList.toggle('is-active', active);
      el.setAttribute('aria-selected', active ? 'true' : 'false');
      if (active) {
        input.setAttribute('aria-activedescendant', el.id);
        el.scrollIntoView({ block: 'nearest' });
      }
    });
    if (activeIndex < 0) input.removeAttribute('aria-activedescendant');
  }

  function choose(index) {
    const item = matches[index];
    if (!item) return;
    input.value = item.name;
    close();
    input.focus();
  }

  function render() {
    const q = input.value.trim();
    if (!q) {
      close();
      return;
    }
    matches = findMatches(q);
    activeIndex = -1;
    input.removeAttribute('aria-activedescendant');
    if (!matches.length) {
      close();
      return;
    }
    listEl.innerHTML = matches.map((item, i) => {
      const thumb = item.image_url
        ? '<img class="ac-thumb" src="' + escapeHtml(item.image_url) + '" alt="" loading="lazy">'
        : '<span class="ac-thumb ac-thumb-fallback" aria-hidden="true">' + escapeHtml((item.name || '?').slice(0, 1).toUpperCase()) + '</span>';
      const cat = item.category ? '<span class="ac-cat">' + escapeHtml(item.category) + '</span>' : '';
      return (
        '<li class="ac-option" role="option" id="ac-option-' + i + '" data-index="' + i + '" aria-selected="false">' +
          thumb +
          '<span class="ac-name">' + escapeHtml(item.name) + '</span>' +
          cat +
        '</li>'
      );
    }).join('');
    listEl.hidden = false;
    input.setAttribute('aria-expanded', 'true');

    listEl.querySelectorAll('.ac-option').forEach((el) => {
      // pointerdown + preventDefault keeps focus in the input and beats blur on mobile.
      el.addEventListener('pointerdown', (e) => {
        e.preventDefault();
        choose(Number(el.dataset.index));
      });
    });
  }

  input.addEventListener('input', render);
  input.addEventListener('focus', () => {
    if (input.value.trim()) render();
  });

  input.addEventListener('keydown', (e) => {
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
      if (listEl.hidden) {
        if (!input.value.trim()) return;
        e.preventDefault();
        render();
        if (!matches.length) return;
      } else {
        e.preventDefault();
      }
      if (!matches.length) return;
      if (e.key === 'ArrowDown') {
        highlight(activeIndex + 1 >= matches.length ? 0 : activeIndex + 1);
      } else {
        highlight(activeIndex <= 0 ? matches.length - 1 : activeIndex - 1);
      }
      return;
    }

    if (e.key === 'Enter') {
      if (!listEl.hidden && activeIndex >= 0) {
        e.preventDefault();
        choose(activeIndex);
      }
      return;
    }

    if (e.key === 'Tab') {
      if (!listEl.hidden && activeIndex >= 0) {
        input.value = matches[activeIndex].name;
      }
      close();
      return;
    }

    if (e.key === 'Escape') {
      if (!listEl.hidden) {
        e.preventDefault();
        e.stopPropagation();
        close();
      }
    }
  });

  document.addEventListener('pointerdown', (e) => {
    if (!listEl.hidden && !listEl.contains(e.target) && e.target !== input) {
      close();
    }
  });

  input.addEventListener('blur', () => {
    // Small delay so taps on suggestions still register on browsers without pointer events.
    setTimeout(() => {
      if (document.activeElement !== input) close();
    }, 120);
  });

  window.addEventListener('starving:item-added', (e) => {
    close();
    const item = e.detail;
    if (!item || !item.name) return;
    const norm = (item.name_norm || item.name).toLowerCase();
    const existing = regulars.find((r) => (r.name_norm || r.name || '').toLowerCase() === norm);
    if (existing) {
      existing.count = (existing.count || 1) + 1;
      if (item.image_url) existing.image_url = item.image_url;
      if (item.category) existing.category = item.category;
    } else {
      regulars.push({
        name: item.name,
        name_norm: norm,
        count: 1,
        image_url: item.image_url || null,
        category: item.category || 'Other',
      });
    }
  });
})();

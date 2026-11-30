/* Keep dropdowns inside the page: native OS popups block NI's windowless CEF. */
'use strict';
(() => {
  const enhanced = new WeakSet();
  let current = null, identity = 0, search = '', searchedAt = 0;
  const eligible = select => !select.multiple && select.size <= 1;
  const available = option => !!option && !option.disabled && !option.hidden && !option.closest('optgroup[disabled],optgroup[hidden]');
  const options = select => [...select.options].filter(available);

  function close(restoreFocus = false) {
    if (!current) return;
    const {select, menu} = current;
    current = null; menu.remove();
    select.setAttribute('aria-expanded', 'false');
    select.removeAttribute('aria-controls'); select.removeAttribute('aria-activedescendant');
    search = '';
    if (restoreFocus && select.isConnected && !select.disabled) select.focus({preventScroll: true});
  }
  function place() {
    if (!current) return;
    const {select, menu} = current, box = select.getBoundingClientRect();
    if (!select.isConnected || select.disabled || !eligible(select) || box.width < 1 || box.height < 1) { close(); return; }
    const margin = 8, below = innerHeight - box.bottom - margin - 4, above = box.top - margin - 4;
    const upward = below < 160 && above > below;
    const room = Math.max(64, upward ? above : below);
    menu.style.width = `${Math.min(Math.max(box.width, 200), innerWidth - margin * 2)}px`;
    menu.style.maxHeight = `${Math.min(300, room)}px`;
    menu.style.left = `${Math.max(margin, Math.min(box.left, innerWidth - menu.offsetWidth - margin))}px`;
    menu.style.top = `${upward ? Math.max(margin, box.top - menu.offsetHeight - 4) : box.bottom + 4}px`;
  }
  function highlight(option, scroll = true) {
    if (!current || !option) return;
    current.active = option;
    for (const node of current.menu.querySelectorAll('[role="option"]')) {
      const active = Number(node.dataset.index) === option.index;
      node.classList.toggle('active', active);
      if (active) {
        current.select.setAttribute('aria-activedescendant', node.id);
        if (scroll) node.scrollIntoView({block: 'nearest'});
      }
    }
  }
  function render() {
    if (!current) return;
    const {select, menu} = current, previousValue = current.active?.value;
    menu.replaceChildren();
    let lastGroup = null;
    for (const option of select.options) {
      if (option.hidden || option.closest('optgroup[hidden]')) continue;
      const group = option.parentElement.tagName === 'OPTGROUP' ? option.parentElement : null;
      if (group && group !== lastGroup) {
        const heading = document.createElement('div'); heading.className = 'select-menu-group'; heading.textContent = group.label; menu.append(heading);
      }
      lastGroup = group;
      const node = document.createElement('div'); node.className = 'select-menu-option'; node.id = `select-choice-${identity}-${option.index}`;
      node.setAttribute('role', 'option'); node.setAttribute('aria-selected', String(option.selected));
      node.setAttribute('aria-disabled', String(!available(option))); node.dataset.index = option.index; node.textContent = option.label;
      menu.append(node);
    }
    const choices = options(select);
    if (!choices.length) {
      const empty = document.createElement('div'); empty.className = 'select-menu-empty'; empty.textContent = 'No options available'; menu.append(empty);
    }
    const active = choices.find(option => option.value === previousValue) || choices.find(option => option.selected) || choices[0];
    place(); highlight(active);
  }
  function choose(option) {
    if (!current || !option || !available(option) || current.select.disabled) return;
    const select = current.select, changed = select.selectedIndex !== option.index;
    select.selectedIndex = option.index;
    close(true);
    if (changed) {
      select.dispatchEvent(new Event('input', {bubbles: true}));
      select.dispatchEvent(new Event('change', {bubbles: true}));
    }
  }
  function open(select) {
    if (select.disabled || !eligible(select)) return;
    close(); search = ''; identity++;
    const menu = document.createElement('div'); menu.id = 'in-page-select-menu'; menu.className = 'select-menu';
    menu.setAttribute('role', 'listbox'); menu.dataset.selectId = select.id;
    const label = select.getAttribute('aria-label') || select.labels?.[0]?.firstChild?.textContent?.trim() || 'Choose an option';
    menu.setAttribute('aria-label', label);
    current = {select, menu, active: select.selectedOptions[0] || null};
    select.setAttribute('aria-expanded', 'true'); select.setAttribute('aria-controls', menu.id);
    (select.closest('dialog[open]') || document.body).append(menu);
    select.focus({preventScroll: true});
    menu.addEventListener('pointerdown', event => event.preventDefault());
    menu.addEventListener('mousedown', event => event.preventDefault());
    menu.addEventListener('pointermove', event => {
      const node = event.target.closest('[role="option"]');
      if (node && available(select.options[Number(node.dataset.index)])) highlight(select.options[Number(node.dataset.index)], false);
    });
    menu.addEventListener('click', event => {
      const node = event.target.closest('[role="option"]'); if (node) choose(select.options[Number(node.dataset.index)]);
    });
    render();
  }
  function keydown(event, select) {
    if (select.disabled || !eligible(select) || event.ctrlKey || event.metaKey) return;
    const opened = current?.select === select, key = event.key;
    if (key === 'Tab') { if (opened) close(); return; }
    if (key === 'Escape') { if (opened) { event.preventDefault(); close(true); } return; }
    if (key === 'F4' || event.altKey && ['ArrowDown', 'ArrowUp'].includes(key)) {
      event.preventDefault(); if (opened) close(true); else open(select); return;
    }
    if (['ArrowDown', 'ArrowUp', 'Home', 'End', 'PageDown', 'PageUp'].includes(key)) {
      event.preventDefault(); if (!opened) open(select);
      const choices = options(select); if (!choices.length) return;
      const index = Math.max(0, choices.indexOf(current.active));
      const next = key === 'Home' ? 0 : key === 'End' ? choices.length - 1 : index + (key === 'PageDown' ? 10 : key === 'PageUp' ? -10 : key === 'ArrowDown' ? 1 : -1);
      highlight(choices[Math.max(0, Math.min(choices.length - 1, next))]); return;
    }
    if (key === 'Enter' || key === ' ') {
      event.preventDefault(); if (opened) choose(current.active); else open(select); return;
    }
    if (!event.altKey && key.length === 1) {
      event.preventDefault();
      const now = performance.now(); search = now - searchedAt < 700 ? search + key.toLocaleLowerCase() : key.toLocaleLowerCase(); searchedAt = now;
      const choices = options(select);
      const match = choices.find(option => option.label.toLocaleLowerCase().startsWith(search));
      if (match) {
        if (opened) highlight(match);
        else {
          const changed = select.selectedIndex !== match.index; select.selectedIndex = match.index;
          if (changed) { select.dispatchEvent(new Event('input', {bubbles: true})); select.dispatchEvent(new Event('change', {bubbles: true})); }
        }
      }
    }
  }
  function enhance(select) {
    if (enhanced.has(select)) return;
    enhanced.add(select); select.classList.add('in-page-select'); select.dataset.inpageSelect = 'true';
    select.setAttribute('aria-haspopup', 'listbox'); select.setAttribute('aria-expanded', 'false');
    select.addEventListener('pointerdown', event => {
      if (!eligible(select) || select.disabled || event.button !== 0) return;
      event.preventDefault();
      if (current?.select === select) close(true); else open(select);
    });
    // Prevent every native-popup activation path, including programmatic/AT click.
    select.addEventListener('mousedown', event => { if (eligible(select)) event.preventDefault(); });
    select.addEventListener('click', event => {
      if (!eligible(select)) return; event.preventDefault();
      if (!event.detail && !select.disabled) { if (current?.select === select) close(true); else open(select); }
    });
    select.addEventListener('keydown', event => keydown(event, select));
    select.addEventListener('change', () => { if (current?.select === select) close(); });
  }
  function discover(node) {
    if (node.nodeType !== Node.ELEMENT_NODE) return;
    if (node.matches('select')) enhance(node);
    node.querySelectorAll('select').forEach(enhance);
  }
  discover(document.documentElement);
  new MutationObserver(records => {
    let refresh = false;
    for (const record of records) {
      for (const node of record.addedNodes) discover(node);
      if (current && (record.target === current.select || current.select.contains(record.target))) refresh = true;
    }
    if (current && (!current.select.isConnected || current.select.disabled || !eligible(current.select))) close();
    else if (refresh) render();
  }).observe(document.documentElement, {childList: true, subtree: true, attributes: true, attributeFilter: ['disabled', 'hidden', 'label']});
  document.addEventListener('pointerdown', event => { if (current && event.target !== current.select && !current.menu.contains(event.target)) close(); }, true);
  document.addEventListener('focusin', event => { if (current && event.target !== current.select && !current.menu.contains(event.target)) close(); }, true);
  document.addEventListener('scroll', event => { if (current && event.target !== current.menu && !current.menu.contains(event.target)) place(); }, true);
  window.addEventListener('resize', place);
  window.addEventListener('blur', () => close());
  window.addEventListener('pagehide', () => close());
})();

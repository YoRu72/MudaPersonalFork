// Behaviour-only controls (switch, text/number field, collapsible choice, chip list, JSON box, snackbar,
// dialog). They carry class names only; each interface styles them in its own CSS at its own size
// (48 dp on Android, 40 px on PC) and builds its own rows, pages and layouts around them.
import { h, icon, uid, clear } from './dom.js';
import { t, duration } from './strings.js';
import { parseInput } from './model/schema.js';

/** A switch (role=switch), never a checkbox. */
export function switchControl({ checked, label, onChange, id }) {
  const btn = h('button', {
    class: 'switch', type: 'button', id,
    attrs: { role: 'switch', 'aria-checked': String(!!checked), 'aria-label': label },
  }, h('span', { class: 'switch-track' }, h('span', { class: 'switch-handle' }, icon('check', 16))));
  btn.addEventListener('click', (ev) => {
    ev.stopPropagation();
    set(btn.getAttribute('aria-checked') !== 'true', true);
  });
  function set(v, fire) {
    btn.setAttribute('aria-checked', String(!!v));
    if (fire && onChange) onChange(!!v);
  }
  return { el: btn, set, toggle: () => set(btn.getAttribute('aria-checked') !== 'true', true) };
}

/** Text or number field with inline validation; reports parsed values only. */
export function textField({ field, value, onValue, label }) {
  const id = uid('f');
  const errId = `${id}-err`;
  const isNumber = field.kind === 'number';
  const input = h('input', {
    class: 'field-input', id, type: 'text',
    attrs: { inputmode: isNumber ? 'decimal' : 'text', autocomplete: 'off', spellcheck: 'false', 'aria-label': label, 'aria-describedby': errId, dir: 'auto' },
  });
  input.value = value === undefined || value === null ? '' : String(value);
  const err = h('div', { class: 'field-error', id: errId, attrs: { 'aria-live': 'polite' } });
  const wrap = h('div', { class: `field${isNumber ? ' field-number' : ''}` }, input, err);
  function check(fire) {
    const r = parseInput(field, input.value);
    wrap.classList.toggle('invalid', !r.ok);
    input.setAttribute('aria-invalid', String(!r.ok));
    err.textContent = r.ok ? '' : t(r.error, r.params);
    if (fire) onValue(r.ok ? r.value : undefined, r.ok);
    return r.ok;
  }
  input.addEventListener('input', () => check(true));
  input.addEventListener('blur', () => check(false));
  return { el: wrap, input, set: (v) => { input.value = v === undefined || v === null ? '' : String(v); check(false); }, check };
}

/** JSON (object) box. */
export function jsonField({ field, value, onValue, label }) {
  const area = h('textarea', { class: 'field-input field-json', attrs: { rows: 3, spellcheck: 'false', 'aria-label': label, dir: 'ltr' } });
  area.value = value === undefined ? '' : JSON.stringify(value, null, 1);
  const err = h('div', { class: 'field-error', attrs: { 'aria-live': 'polite' } });
  const wrap = h('div', { class: 'field' }, area, err);
  area.addEventListener('input', () => {
    const r = parseInput({ ...field, kind: 'json' }, area.value);
    wrap.classList.toggle('invalid', !r.ok);
    err.textContent = r.ok ? '' : t(r.error);
    onValue(r.ok ? r.value : undefined, r.ok);
  });
  return { el: wrap, set: (v) => { area.value = JSON.stringify(v, null, 1); } };
}

/**
 * Collapsible choice: a row showing the current choice; activating it opens the option list in place
 * (no native select element). Arrow keys move, Enter/Space pick, Escape closes.
 */
export function choiceControl({ label, options, value, onChange, startOpen = false }) {
  const id = uid('c');
  const current = h('span', { class: 'choice-current' });
  const head = h('button', { class: 'choice-head', type: 'button', attrs: { 'aria-expanded': 'false', 'aria-controls': id } },
    h('span', { class: 'choice-texts' }, h('span', { class: 'choice-label', text: label }), current),
    h('span', { class: 'choice-chevron' }, icon('expand', 20)));
  const list = h('div', { class: 'choice-list', id, attrs: { role: 'radiogroup', 'aria-label': label }, hidden: true });
  const wrap = h('div', { class: 'choice' }, head, list);
  let selected = value;
  let built = false;

  function build() {
    clear(list);
    for (const opt of options()) {
      const b = h('button', {
        class: 'choice-option', type: 'button',
        attrs: { role: 'radio', 'aria-checked': String(opt.value === selected), tabindex: opt.value === selected ? '0' : '-1' },
        dataset: { value: opt.value },
        on: { click: (ev) => { ev.stopPropagation(); pick(opt.value); } },
      }, h('span', { class: 'choice-dot' }), h('span', { class: 'choice-option-text', text: opt.label }));
      list.append(b);
    }
    built = true;
  }
  function labelOf(v) { const o = options().find((x) => x.value === v); return o ? o.label : String(v ?? ''); }
  function sync() {
    current.textContent = labelOf(selected);
    for (const b of list.children) {
      const on = b.dataset.value === String(selected);
      b.setAttribute('aria-checked', String(on));
      b.setAttribute('tabindex', on ? '0' : '-1');
    }
  }
  function open(v) {
    if (v && !built) build();
    list.hidden = !v;
    head.setAttribute('aria-expanded', String(v));
    wrap.classList.toggle('open', v);
    sync();
  }
  function pick(v) {
    selected = v;
    sync();
    onChange(v);
    open(false);
    head.focus();
  }
  head.addEventListener('click', (ev) => { ev.stopPropagation(); open(list.hidden); if (!list.hidden) { const sel = list.querySelector('[aria-checked="true"]') || list.firstChild; if (sel) sel.focus(); } });
  list.addEventListener('keydown', (ev) => {
    const items = [...list.children];
    const i = items.indexOf(document.activeElement);
    if (ev.key === 'ArrowDown' || ev.key === 'ArrowRight') { ev.preventDefault(); items[(i + 1) % items.length].focus(); }
    else if (ev.key === 'ArrowUp' || ev.key === 'ArrowLeft') { ev.preventDefault(); items[(i - 1 + items.length) % items.length].focus(); }
    else if (ev.key === 'Escape') { ev.preventDefault(); open(false); head.focus(); }
  });
  sync();
  if (startOpen) open(true);
  return { el: wrap, open, set: (v) => { selected = v; sync(); }, rebuild: () => { if (built) build(); sync(); } };
}

/** Chip list for JSON arrays of strings: add with Enter or comma, remove with the chip's button. */
export function chipList({ value, onValue, label }) {
  let items = Array.isArray(value) ? value.map(String) : [];
  const chips = h('div', { class: 'chips', attrs: { role: 'list', 'aria-label': label } });
  const input = h('input', { class: 'field-input chip-input', type: 'text', attrs: { placeholder: t('settings.listPlaceholder'), 'aria-label': `${label}: ${t('settings.listAdd')}`, autocomplete: 'off', dir: 'auto' } });
  const wrap = h('div', { class: 'chiplist' }, chips, input);
  function render() {
    clear(chips);
    if (!items.length) chips.append(h('span', { class: 'chips-empty', text: t('settings.listEmpty') }));
    items.forEach((item, i) => {
      chips.append(h('span', { class: 'chip', attrs: { role: 'listitem' } },
        h('span', { class: 'chip-text', text: item, attrs: { dir: 'auto' } }),
        h('button', { class: 'chip-remove', type: 'button', attrs: { 'aria-label': t('settings.listRemove', { item }) }, on: { click: () => { items.splice(i, 1); render(); onValue(items.slice()); } } }, icon('close', 16))));
    });
  }
  function addFromInput() {
    const parts = input.value.split(',').map((s) => s.trim()).filter(Boolean);
    if (!parts.length) return;
    for (const p of parts) if (!items.includes(p)) items.push(p);
    input.value = '';
    render();
    onValue(items.slice());
  }
  input.addEventListener('keydown', (ev) => { if (ev.key === 'Enter' || ev.key === ',') { ev.preventDefault(); addFromInput(); } });
  input.addEventListener('blur', addFromInput);
  render();
  return { el: wrap, set: (v) => { items = Array.isArray(v) ? v.map(String) : []; render(); } };
}

/**
 * Toggle chips for picking accounts of a profile (main, alt 1, …). Stores their indexes (1 = main),
 * sorted. accounts: () => [{index, label}] (re-read on each render, so the profile's current list).
 */
export function accountToggles({ value, accounts, onValue, label }) {
  let picked = new Set(Array.isArray(value) ? value.map(Number).filter((n) => Number.isInteger(n) && n >= 1) : []);
  const group = h('div', { class: 'chips account-toggles', attrs: { role: 'group', 'aria-label': label } });
  function render() {
    clear(group);
    const list = accounts();
    const known = new Set(list.map((a) => a.index));
    // a stored index the profile no longer has stays visible, so it can be removed
    const all = [...list, ...[...picked].filter((i) => !known.has(i)).map((i) => ({ index: i, label: t('dash.alt', { n: i - 1 }) }))];
    for (const a of all) {
      const on = picked.has(a.index);
      group.append(h('button', {
        class: `fchip${on ? ' on' : ''}`, type: 'button', dataset: { index: String(a.index) },
        attrs: { 'aria-pressed': String(on) },
        on: { click: () => { if (picked.has(a.index)) picked.delete(a.index); else picked.add(a.index); render(); onValue([...picked].sort((x, y) => x - y)); } },
      }, on ? icon('check', 18) : null, h('span', { class: 'fchip-text', text: a.label, attrs: { dir: 'auto' } })));
    }
  }
  render();
  return { el: group, set: (v) => { picked = new Set(Array.isArray(v) ? v.map(Number) : []); render(); } };
}

/**
 * The shop's perks behind one collapsible row: a switch for each, always in the shop's order, and below them the
 * chosen ones in the order they are bought (arrows). levels: {5: {level, left}} as last seen, {} when not read yet;
 * ofMain: say that they are the main's (the profile has alts too).
 */
export function orderedPick({ value, items, onValue, label, levels = {}, ofMain = false, startOpen = false }) {
  const id = uid('o');
  const known = new Set(items.map((x) => x.id));
  const clean = (v) => [...new Set(Array.isArray(v) ? v.map(Number) : [])].filter((n) => known.has(n));
  const nameOf = (n) => t('settings.perkName', { n });
  let picked = clean(value);
  const current = h('span', { class: 'choice-current' });
  const head = h('button', { class: 'choice-head', type: 'button', attrs: { 'aria-expanded': 'false', 'aria-controls': id } },
    h('span', { class: 'choice-texts' }, h('span', { class: 'choice-label', text: label }), current),
    h('span', { class: 'choice-chevron' }, icon('expand', 20)));

  const anyLevel = Object.keys(levels).length > 0;
  function levelText(n) {
    const at = levels[n];
    if (!at) return anyLevel ? t('settings.perkUnread') : '';
    return at.left > 0 ? t('settings.perkLevel', { level: at.level, left: at.left.toLocaleString('en') }) : t('settings.perkMax');
  }
  const switches = new Map();
  const rows = items.map((item) => {
    const toggle = switchControl({ checked: false, label: `${nameOf(item.id)}: ${item.label}`, onChange: (x) => change(x ? [...picked, item.id] : picked.filter((n) => n !== item.id)) });
    const level = levelText(item.id);
    const done = !!levels[item.id] && !levels[item.id].left;
    const row = h('div', { class: `pick${done ? ' done' : ''}${level ? ' has-level' : ''}`, dataset: { id: String(item.id) } },
      h('span', { class: 'pick-name', text: nameOf(item.id) }),
      h('span', { class: 'pick-label', text: item.label }),
      h('span', { class: 'pick-gain', text: item.detail }),
      level ? h('span', { class: 'pick-level', text: level }) : null,
      toggle.el);
    row.addEventListener('click', (ev) => { if (!ev.target.closest('button')) toggle.toggle(); });
    switches.set(item.id, { row, toggle });
    return row;
  });
  const order = h('ol', { class: 'order-list', attrs: { 'aria-label': t('settings.order') } });
  const orderBox = h('div', { class: 'order-box', hidden: true }, h('div', { class: 'pick-head', text: t('settings.order') }), order);
  const list = h('div', { class: 'pick-list', id, attrs: { role: 'group', 'aria-label': label }, hidden: true },
    h('div', { class: 'pick-head', text: t(anyLevel ? 'settings.perkOfMain' : 'settings.perkNoLevels'), hidden: anyLevel && !ofMain }),
    rows, orderBox);
  const wrap = h('div', { class: 'choice' }, head, list);

  function change(next) { picked = next; render(); onValue(picked.slice()); }
  function arrow(n, part, step) {
    const at = picked.indexOf(n);
    const to = at + step;
    return h('button', {
      class: `icon-btn order-move order-${part}`, type: 'button', disabled: to < 0 || to >= picked.length,
      attrs: { 'aria-label': t(step < 0 ? 'settings.moveUp' : 'settings.moveDown', { name: nameOf(n) }) },
      on: { click: () => {
        const next = picked.slice();
        next.splice(to, 0, next.splice(at, 1)[0]);
        change(next);
        // the row has moved: the focus goes with it, and all of the row stays in sight
        const row = order.querySelector(`[data-id="${n}"]`);
        const target = row && (row.querySelector(`.order-${part}:not(:disabled)`) || row.querySelector('.order-move:not(:disabled)'));
        if (!target) return;
        target.focus({ preventScroll: true });
        if (row.scrollIntoView) row.scrollIntoView({ block: 'nearest' });
      } },
    }, icon(step < 0 ? 'collapse' : 'expand', 22));
  }
  function render() {
    current.textContent = picked.length ? [nameOf(picked[0]), ...picked.slice(1)].join(t('settings.pickThen')) : t('settings.pickNone');
    for (const [n, { row, toggle }] of switches) { const on = picked.includes(n); row.classList.toggle('on', on); toggle.set(on); }
    orderBox.hidden = picked.length < 2;
    clear(order);
    for (const n of picked) {
      order.append(h('li', { class: 'order-row', dataset: { id: String(n) } },
        h('span', { class: 'order-name', text: nameOf(n) }), arrow(n, 'up', -1), arrow(n, 'down', 1)));
    }
  }
  function open(v) {
    list.hidden = !v;
    head.setAttribute('aria-expanded', String(v));
    wrap.classList.toggle('open', v);
  }
  head.addEventListener('click', (ev) => { ev.stopPropagation(); open(list.hidden); });
  render();
  if (startOpen) open(true);
  return { el: wrap, open, set: (v) => { picked = clean(v); render(); } };
}

/** What an account's shop saves for, with a thin bar: {text, have, cost} from the engine (null: nothing to show). */
export function shopLine(shop, now = Date.now()) {
  if (!shop || !shop.text) return null;
  const share = shop.cost > 0 && typeof shop.have === 'number' ? Math.min(100, Math.max(0, (100 * shop.have) / shop.cost)) : null;
  const time = shop.again > now ? duration(shop.again - now) : '';
  return h('div', { class: 'shop-line' }, h('span', { text: shop.text }),
    share === null ? null : h('span', { class: 'shop-bar', attrs: { 'aria-hidden': 'true' } }, h('span', { style: { 'inline-size': `${share}%` } })),
    time ? h('span', { class: 'shop-pause', text: shop.why ? t('dash.shopPausedWhy', { why: shop.why, time }) : t('dash.shopPaused', { time }) }) : null);
}

/** Snackbar host: one message at a time, polite live region. */
export function snackbarHost() {
  const el = h('div', { class: 'snackbar', attrs: { role: 'status', 'aria-live': 'polite' }, hidden: true });
  let timer = 0;
  return {
    el,
    show(text, ms = 3200) {
      el.textContent = text;
      el.hidden = false;
      el.classList.remove('leaving');
      clearTimeout(timer);
      timer = setTimeout(() => { el.classList.add('leaving'); setTimeout(() => { el.hidden = true; }, 200); }, ms);
    },
  };
}

/**
 * Modal dialog built from nodes. buttons: [{label, value, primary, danger}] (equal widths by CSS grid).
 * Resolves with the clicked value (or null on Escape / scrim).
 */
export function dialog({ title, body = [], buttons, className = '' }) {
  return new Promise((resolve) => {
    const titleId = uid('d');
    const actions = h('div', { class: 'dialog-actions', style: { '--n': String(buttons.length) } });
    const box = h('div', { class: `dialog ${className}`, attrs: { role: 'dialog', 'aria-modal': 'true', 'aria-labelledby': titleId } },
      h('h2', { class: 'dialog-title', id: titleId, text: title }),
      h('div', { class: 'dialog-body' }, body),
      actions);
    const scrim = h('div', { class: 'scrim' }, box);
    const prev = document.activeElement;
    function close(v) { scrim.remove(); document.removeEventListener('keydown', onKey, true); if (prev && prev.focus) prev.focus(); resolve(v); }
    function onKey(ev) { if (ev.key === 'Escape') { ev.preventDefault(); close(null); } }
    for (const b of buttons) {
      actions.append(h('button', { class: `btn ${b.primary ? 'btn-filled' : b.danger ? 'btn-danger' : 'btn-tonal'}`, type: 'button', text: b.label, on: { click: () => close(typeof b.value === 'function' ? b.value() : b.value) } }));
    }
    scrim.addEventListener('click', (ev) => { if (ev.target === scrim) close(null); });
    document.addEventListener('keydown', onKey, true);
    document.body.append(scrim);
    const first = box.querySelector('input, textarea') || actions.lastChild;
    if (first) first.focus();
  });
}

/** Ask for one line of text (names); a password-type box for tokens (write-only, never read back). */
export async function promptText({ title, message, placeholder, value = '', secret = false, okLabel }) {
  const input = h('input', { class: 'field-input', type: secret ? 'password' : 'text', attrs: { placeholder, autocomplete: 'off', spellcheck: 'false', 'aria-label': title, dir: 'auto' } });
  input.value = value;
  const body = [message ? h('p', { class: 'dialog-text', text: message }) : null, h('div', { class: 'field' }, input)];
  input.addEventListener('keydown', (ev) => { if (ev.key === 'Enter') { ev.preventDefault(); input.closest('.dialog').querySelector('.btn-filled').click(); } });
  const result = await dialog({ title, body, buttons: [{ label: t('common.cancel'), value: null }, { label: okLabel || t('common.ok'), primary: true, value: () => input.value }] });
  input.value = '';
  return result;
}

/** The Run/Stop button of ONE account on Home (6.2): icon-only, with its words as aria-label and tooltip.
 *  `who` names the account («Alt 1 · Main garden»). Busy (starting/stopping): disabled, so a double tap
 *  changes nothing. Returns null for an account without a token, or when the host cannot run single accounts. */
export function accountRunButton({ bridge, profileId, index, state, who, size = 20, onResult }) {
  if (!bridge.has('runtime.start_account') || state === 'no_token') return null;   // the «No token» chip says what to do
  const running = state === 'running' || state === 'rolling' || state === 'waiting';
  const busy = state === 'starting' || state === 'stopping';
  const label = t(running || state === 'stopping' ? 'dash.stopAccount' : 'dash.startAccount', { name: who });
  const btn = h('button', {
    class: `icon-btn acc-run ${running || state === 'stopping' ? 'acc-run-stop' : 'acc-run-start'}`, type: 'button',
    disabled: busy,
    attrs: { 'aria-label': label, title: label, 'aria-busy': String(busy) },
  }, icon(running || state === 'stopping' ? 'stop' : 'play', size));
  btn.addEventListener('click', async (ev) => {
    ev.stopPropagation();
    if (btn.disabled) return;
    btn.disabled = true;   // one request per tap; the next status event redraws the row
    try {
      const r = await bridge.call(running ? 'runtime.stop_account' : 'runtime.start_account', { id: profileId, index });
      if (!r || !r.accepted) btn.disabled = false;   // nothing changed (already so): no status event follows
      if (onResult) onResult(running ? 'stop' : 'start', r);
    } catch (e) {
      btn.disabled = false;
      if (onResult) onResult('error', e);
    }
  });
  return btn;
}

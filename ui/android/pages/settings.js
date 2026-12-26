// Android Settings: profile chip (sheet picker) + search + accounts + section list; a section opens full
// screen, its rows in groups with a jump bar, and only its rows are built (lazy). Choices are collapsible rows; visible_when hides what the choice does not need.
import { h, icon, clear } from '../../shared/dom.js';
import { t, saveErrorText } from '../../shared/strings.js';
import { searchFields, conditionsOf } from '../../shared/model/schema.js';
import { groupsOf } from '../../shared/model/groups.js';
import { openSheet } from '../sheet.js';
import { tokenBox, tokenView } from '../../shared/token-box.js';

const SECTION_ICONS = {
  connection: 'link', 'main-and-alts': 'profiles', rolling: 'dice', claiming: 'heart', 'character-sniping': 'target',
  'kakera-reactions': 'gem', 'kakera-loot': 'chest', 'wishlist-and-farming': 'star', 'spheres-and-emoji': 'sphere',
  'timing-and-humanization': 'clock', advanced: 'tune',
};

/** A long text shows three lines; a tap on it shows the rest. `watch` measures it once it is on the screen. */
function description(text, watch) {
  const words = h('div', { class: 'clamp', text });
  const more = h('div', { class: 'row-more', text: t('settings.more'), hidden: true });
  const el = h('div', { class: 'row-desc' }, words, more);
  const flip = (ev) => {
    if (more.hidden) return;
    ev.stopPropagation();   // the row's own tap turns its switch
    const open = !el.classList.contains('open');
    el.classList.toggle('open', open);
    el.setAttribute('aria-expanded', String(open));
    more.textContent = t(open ? 'settings.less' : 'settings.more');
  };
  el.addEventListener('click', flip);
  el.addEventListener('keydown', (ev) => { if (ev.key === 'Enter' || ev.key === ' ') { ev.preventDefault(); flip(ev); } });
  watch(words, () => {
    if (el.classList.contains('open')) return;
    const long = words.scrollHeight > words.clientHeight + 2;
    if (long === !more.hidden) return;
    more.hidden = !long;
    if (long) { el.setAttribute('role', 'button'); el.setAttribute('tabindex', '0'); el.setAttribute('aria-expanded', 'false'); }
    else for (const name of ['role', 'tabindex', 'aria-expanded']) el.removeAttribute(name);
  });
  return el;
}

export async function settingsPage(app, sectionArg) {
  const { core, bridge } = app;
  const { schema } = core;
  if (!app.settingsProfile || !core.profiles.some((p) => p.id === app.settingsProfile)) app.settingsProfile = (core.profiles[0] || {}).id;
  let draft = await core.draftFor(app.settingsProfile);
  const section = sectionArg ? schema.sections.find((s) => s.id === sectionArg) : null;
  let query = section ? '' : (app.settingsQuery || '');

  const el = h('div');
  const body = h('div');
  const rows = new Map();
  let groups = [];        // [{heading, chip, keys}] of an open section
  let jump = null;
  const measured = new Map();
  const sizes = new ResizeObserver((list) => { for (const x of list) { const fn = measured.get(x.target); if (fn) fn(); } });
  const watch = (node, fn) => { measured.set(node, fn); sizes.observe(node); };
  const saveText = h('span', { class: 'savebar-text' });
  const saveBtn = h('button', { class: 'btn btn-filled', type: 'button', text: t('settings.save'), on: { click: () => save() } });
  const savebar = h('div', { class: 'savebar', hidden: true }, saveText,
    h('button', { class: 'btn btn-outlined', type: 'button', text: t('settings.discard'), on: { click: () => { draft.discard(); renderBody(); } } }), saveBtn);
  let offDraft = draft.on(onDraftChange);

  const chipText = h('span');
  const profileChip = h('button', { class: 'profile-chip', type: 'button', attrs: { 'aria-haspopup': 'dialog', 'aria-label': t('settings.profile') }, on: { click: pickProfile } }, chipText, icon('expand', 18));
  function syncChip() { const p = core.profiles.find((x) => x.id === app.settingsProfile); chipText.textContent = p ? p.name : ''; }
  syncChip();

  async function pickProfile() {
    const id = await openSheet({ title: t('settings.profile'), content: (close) => core.profiles.map((p) => h('button', {
      class: 'choice-option', type: 'button', attrs: { role: 'radio', 'aria-checked': String(p.id === app.settingsProfile) }, on: { click: () => close(p.id) },
    }, h('span', { class: 'choice-dot' }), h('span', { text: p.name }))) });
    if (!id || id === app.settingsProfile) return;
    app.settingsProfile = id;
    offDraft();
    draft = await core.draftFor(id);
    offDraft = draft.on(onDraftChange);
    syncChip();
    renderTokens();
    renderBody();
  }

  // «Account token» (the main's bar) and «Account Tokens (multi-account)» (its alts) above the sections. One shared component (ui/shared/token-box.js); it saves on each action.
  // Closed they are one line; without a token, or when Home leads here, they are open.
  const tokenHost = h('div', { class: 'token-host' });
  if (app.focusTokens) app.tokensOpen = true;
  let box = null;
  const importSecrets = bridge.has('secrets.import') ? async () => {
    try {
      const r = await bridge.call('secrets.import');
      if (r.cancelled) return;
      app.snackbar.show(t('io.secretsImported', { n: r.imported }) + (r.encrypted_skipped ? ` · ${t('io.secretsSkipped', { n: r.encrypted_skipped })}` : ''));
      await core.refreshProfiles(); renderTokens();
    } catch (e) { app.snackbar.show(t('common.error', { msg: e.message })); }
  } : null;
  function renderTokens() {
    if (box) { box.destroy(); box = null; }
    clear(tokenHost);
    const p = core.profiles.find((x) => x.id === app.settingsProfile);
    if (!p || section) return;
    const view = tokenView(p);
    if (!view.mainSet) app.tokensOpen = true;
    if (app.tokensOpen) box = tokenBox(p, { bridge, id: 'account-token', importSecrets, notify: (m) => app.snackbar.show(m), refresh: async () => { await core.refreshProfiles(); renderTokens(); } });
    tokenHost.append(h('div', { class: 'list' },
      h('button', { class: 'list-item', type: 'button', attrs: { 'aria-expanded': String(!!box) }, on: { click: () => { app.tokensOpen = !box; renderTokens(); } } },
        h('span', { class: 'list-icon' }, icon('key')),
        h('span', {}, h('div', { class: 'list-title', text: t('settings.accounts') }), h('div', { class: 'list-sub', text: view.summary })),
        icon(box ? 'collapse' : 'expand', 20)),
      box && box.el,
      h('button', { class: 'list-item', type: 'button', on: { click: () => app.go('more/profiles') } },
        h('span', { class: 'list-icon' }, icon('profiles')),
        h('span', {}, h('div', { class: 'list-title', text: t('settings.manageProfiles') }), h('div', { class: 'list-sub', text: t('settings.manageProfilesSub') })),
        icon('chevron', 20))));
  }
  const offProfiles = bridge.on('profiles', () => { syncChip(); if (!(box && box.editing())) renderTokens(); });

  function rowFor(field, inSearch) {
    const ctl = core.control(field, draft, { snackbar: app.snackbar, redraw: renderBody });
    const pill = h('span', { class: 'changed-pill', text: t('settings.changed'), hidden: !draft.isDirty(field.key) });
    const visible = core.visible(field.key, draft);
    const cond = conditionsOf(field).length ? core.conditionText(field) : '';
    // What a button does is read whole before it is pressed.
    const desc = !field.description ? null : ctl.kind === 'action' ? h('div', { class: 'row-desc', text: field.description }) : description(field.description, watch);
    const note = ctl.noteEl || ((ctl.note || (inSearch && !visible && cond)) ? h('div', { class: 'row-note', text: ctl.note || cond }) : null);
    let row;
    if (ctl.kind === 'choice') {
      ctl.el.querySelector('.choice-label').append(pill);
      row = h('div', { class: 'row is-choice' }, ctl.el, desc, note);
    } else {
      // phones: everything but a switch or a short number stacks under its label, full width
      const stack = !(ctl.kind === 'switch' || ctl.kind === 'number');
      const texts = h('div', { class: 'row-texts' }, h('div', { class: 'row-label' }, h('span', { text: field.label }), pill), desc, note);
      row = h('div', { class: `row${stack ? ' stack' : ''}${ctl.kind === 'switch' ? ' is-switch' : ''}` }, texts, h('div', { class: 'row-control' }, ctl.el));
      if (ctl.kind === 'switch') row.addEventListener('click', (ev) => { if (!ev.target.closest('button, input')) ctl.toggle(); });
    }
    if (conditionsOf(field).length) row.classList.add('dependent');
    if (inSearch && !visible) row.classList.add('is-hidden-match');
    if (!inSearch) row.hidden = !visible;
    rows.set(field.key, { row, ctl, pill });
    return row;
  }

  function renderBody() {
    clear(body);
    rows.clear();
    sizes.disconnect(); measured.clear();
    groups = []; jump = null;
    if (section) {
      body.append(h('p', { class: 'sec-intro', text: section.description }));
      const parts = groupsOf(section);
      if (parts.length > 1) body.append(jump = h('div', { class: 'jump hscroll', attrs: { role: 'navigation', 'aria-label': t('settings.jump') } }));
      for (const g of parts) {
        const list = h('div', { class: 'rows' }, g.keys.map((key) => rowFor(schema.fields[key], false)));
        if (jump) {
          const heading = h('h2', { class: 'result-group', text: t(`group.${g.id}`) });
          const chip = h('button', { class: 'fchip', type: 'button', text: t(`group.${g.id}`), on: { click: () => bringUp(heading) } });
          jump.append(chip);
          body.append(heading);
          groups.push({ heading, chip, keys: g.keys });
        }
        body.append(list);
      }
      syncGroups();
    } else if (query.trim()) {
      const keys = searchFields(schema.fields, query);
      const found = h('div');
      let list = null;
      let last = null;
      for (const key of schema.sections.flatMap((s) => s.keys.filter((k) => keys.includes(k))).slice(0, 150)) {
        const f = schema.fields[key];
        if (f.section !== last) { list = h('div', { class: 'rows' }); found.append(h('h3', { class: 'result-group', text: f.section }), list); last = f.section; }
        list.append(rowFor(f, true));
      }
      body.append(h('p', { class: 'sec-intro', text: keys.length ? t('settings.searchResults', { n: keys.length }) : t('settings.noResults', { q: query }) }), found);
    } else {
      body.append(h('div', { class: 'sec-list' }, schema.sections.map((s) => h('button', { class: 'sec-item', type: 'button', on: { click: () => app.go(`settings/${s.id}`) } },
        h('span', { class: 'sec-icon' }, icon(SECTION_ICONS[s.id] || 'settings')),
        h('span', {}, h('div', { class: 'sec-title', text: s.title }), s.description ? h('div', { class: 'sec-desc', text: s.description }) : null),
        h('span', { class: 'sec-count' }, String(s.keys.length), icon('chevron', 20))))));
    }
    syncSavebar();
  }

  /** Rows off the screen have no real height until they are shown, so the place is corrected as they come in. */
  function bringUp(heading, tries = 6) {
    heading.scrollIntoView({ block: 'start' });
    if (tries && heading.isConnected) requestAnimationFrame(() => bringUp(heading, tries - 1));
  }
  /** A group with nothing to show has no heading and no chip. */
  function syncGroups() {
    for (const g of groups) { const none = g.keys.every((k) => rows.get(k).row.hidden); g.heading.hidden = none; g.chip.hidden = none; }
    markGroup();
  }
  /** The chip of the group in sight is marked and kept in view. */
  function markGroup() {
    if (!jump || !jump.isConnected) return;
    const line = jump.getBoundingClientRect().bottom + 24;
    const open = groups.filter((g) => !g.heading.hidden);
    const now = open.filter((g) => g.heading.getBoundingClientRect().top <= line).pop() || open[0];
    for (const g of groups) {
      if (g.chip.classList.contains('on') === (g === now)) continue;
      g.chip.classList.toggle('on', g === now);
      if (g !== now) { g.chip.removeAttribute('aria-current'); continue; }
      g.chip.setAttribute('aria-current', 'true');
      const box = jump.getBoundingClientRect(); const c = g.chip.getBoundingClientRect();
      if (c.left < box.left || c.right > box.right) jump.scrollBy({ left: c.left + c.width / 2 - box.left - box.width / 2 });
    }
  }
  let marking = 0;
  const onScroll = () => { if (!marking) marking = requestAnimationFrame(() => { marking = 0; markGroup(); }); };
  let host = null;

  function onDraftChange(key) {
    for (const r of rows.values()) if (r.ctl.sync) r.ctl.sync();
    if (key === null) { for (const [k, r] of rows) r.pill.hidden = !draft.isDirty(k); syncSavebar(); return; }
    const r = rows.get(key);
    if (r) r.pill.hidden = !draft.isDirty(key);
    if (section) for (const k of core.affected(key)) { const d = rows.get(k); if (d) d.row.hidden = !core.visible(k, draft); }
    if (section) syncGroups();
    syncSavebar();
  }
  function syncSavebar() {
    const n = draft.dirtyKeys.length;
    const bad = core.invalidCount(draft);
    savebar.hidden = n === 0 && bad === 0;
    saveText.textContent = (n === 1 ? t('settings.unsavedOne') : t('settings.unsaved', { n })) + (bad ? ` · ${t('settings.toFix', { n: bad })}` : '');
    saveBtn.disabled = bad > 0;
  }
  async function save() {
    if (draft.invalid && Object.keys(draft.invalid).length) { app.snackbar.show(t('settings.fixErrors')); return; }
    saveBtn.disabled = true;
    try { const res = await core.save(draft); app.snackbar.show(t(res.applied === 'live' ? 'settings.savedLive' : 'settings.saved', { name: draft.name })); }
    catch (e) { app.snackbar.show(saveErrorText(e)); renderBody(); }
    finally { saveBtn.disabled = false; }
  }

  let timer = 0;
  if (!section) {
    const input = h('input', { type: 'search', attrs: { placeholder: t('settings.search'), 'aria-label': t('settings.search'), autocomplete: 'off', enterkeyhint: 'search', dir: 'auto' } });
    input.value = query;
    const clearBtn = h('button', { class: 'icon-btn', type: 'button', hidden: !query, attrs: { 'aria-label': t('common.close') }, on: { click: () => { input.value = ''; setQ(''); } } }, icon('close', 20));
    function setQ(q) { query = q; app.settingsQuery = q; clearBtn.hidden = !q; tokenHost.hidden = !!q.trim(); renderBody(); const host = el.closest('.page'); if (host) host.scrollTop = 0; }
    input.addEventListener('input', () => { clearTimeout(timer); timer = setTimeout(() => setQ(input.value), 150); });
    el.append(h('label', { class: 'searchbar' }, icon('search', 22), input, clearBtn), tokenHost);
    tokenHost.hidden = !!query.trim();
  }
  el.append(body, savebar);
  renderTokens();
  renderBody();
  return {
    el,
    title: section ? section.title : t('settings.title'),
    back: section ? 'settings' : null,
    actions: [profileChip],
    destroy() { clearTimeout(timer); cancelAnimationFrame(marking); if (host) host.removeEventListener('scroll', onScroll); sizes.disconnect(); offDraft(); offProfiles(); if (box) { box.destroy(); box = null; } },
    mounted() {
      if (section) { host = el.closest('.page'); host.addEventListener('scroll', onScroll, { passive: true }); markGroup(); }
      if (!app.focusTokens) return;
      app.focusTokens = false;
      if (box) box.focusBar();
    },
  };
}

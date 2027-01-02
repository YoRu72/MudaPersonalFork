// Settings logic shared by both interfaces: drafts per profile, save with merge, the control for each
// field kind, visible_when wiring and «Shown when …» text. Rows, sections and pages are per interface.
import { h, clear } from './dom.js';
import { t } from './strings.js';
import { normalizeSchema, isVisible, dependentsMap, conditionsOf, ownList } from './model/schema.js';
import { Draft } from './model/draft.js';
import { chosenPerks, leftOut, shopNext } from './model/shop.js';
import { switchControl, textField, jsonField, choiceControl, chipList, accountToggles, orderedPick } from './widgets.js';

const ACTIONS = {
  fast_setup_round: 'fast_setup_again',
  give_kakera_now_round: 'give_kakera_now',
  give_spheres_now_round: 'give_spheres_now',
  perk10_now_round: 'perk10_now',
  max_perks_now_round: 'max_perks_now',
  shop_now_round: 'shop_now',
};
// Buttons that spend a lot and cannot be undone run only with the settings in sight; what has to be chosen first.
const SPENDS = { max_perks_now_round: null, shop_now_round: chosenPerks };

export async function createSettingsCore(bridge) {
  const raw = await bridge.call('schema.get');
  const schema = normalizeSchema(raw);
  const deps = dependentsMap(schema.fields);
  const drafts = new Map();
  let profiles = await bridge.call('profiles.list');
  bridge.on('profiles', (list) => { profiles = list; });
  // The bot read the shop or its stock changed while a page is open: the levels and the amount follow.
  const shopSeen = new Map();
  bridge.on('status', (s) => {
    for (const d of drafts.values()) {
      const account = (((s && s.profiles) || {})[d.id] || {}).accounts;
      const now = JSON.stringify((account && account[0] && account[0].shop) || null);
      if (shopSeen.get(d.id) === now) continue;
      shopSeen.set(d.id, now);
      bridge.call('profile.get', { id: d.id }).then((p) => { d.notes = p.notes || {}; d.emit(null); }).catch(() => {});
    }
  });

  async function draftFor(id) {
    const p = await bridge.call('profile.get', { id });
    let d = drafts.get(id);
    if (!d) drafts.set(id, d = new Draft(p, schema.fields));
    else if (!d.isDirty()) { d.stored = p.values; d.revision = p.revision; }
    d.name = p.name;
    d.notes = p.notes || {};   // read-only facts from the engine (e.g. «Sent once (date)» for Fast setup)
    return d;
  }

  /** The stored profile once more, with the user's unsaved edits on top. */
  async function reload(draft) {
    const pending = { ...draft.patch };
    const fresh = await bridge.call('profile.get', { id: draft.id });
    draft.stored = fresh.values; draft.revision = fresh.revision; draft.patch = {};
    draft.restore(pending);
  }

  /** Sends only the patch; on a conflict reloads and re-applies the user's edits. */
  async function save(draft) {
    if (!draft.isDirty()) return { applied: 'none' };
    try {
      const res = await bridge.call('profile.save', draft.saveRequest());
      draft.committed(res.revision);
      return res;
    } catch (e) {
      if (e.code === 'conflict') { await reload(draft); e.reloaded = true; }
      throw e;
    }
  }

  /** Keys whose visibility may change when `key` changes (transitive). */
  function affected(key) {
    const out = new Set();
    const stack = [...(deps[key] || [])];
    while (stack.length) { const k = stack.pop(); if (out.has(k)) continue; out.add(k); stack.push(...(deps[k] || [])); }
    return out;
  }

  function visible(key, draft) { return isVisible(key, draft.values(), schema.fields); }

  function valueText(field, v) {
    if (field.kind === 'switch') return v ? t('settings.on') : t('settings.off');
    if (field.choices) return field.choices[v] ?? String(v);
    if (Array.isArray(v)) return v.length ? v.join(', ') : t('settings.empty');
    if (v === '' || v === undefined || v === null) return t('settings.empty');
    return typeof v === 'object' ? JSON.stringify(v) : String(v);
  }

  /** «Shown when «Auto give harem» is on and «Give when» is Pages». */
  function conditionText(field) {
    const parts = conditionsOf(field).map((c) => {
      const ctl = schema.fields[c.field];
      const name = ctl ? ctl.label : c.field;
      const wanted = Array.isArray(c.equals) ? c.equals : [c.equals];
      if (wanted.length === 1 && wanted[0] === true) return t('settings.condOn', { field: name });
      if (wanted.length === 1 && wanted[0] === false) return t('settings.condOff', { field: name });
      return t('settings.condIs', { field: name, value: wanted.map((w) => (ctl ? valueText(ctl, w) : String(w))).join(t('settings.condOr')) });
    });
    return parts.length ? t('settings.shownWhen', { cond: parts.join(t('settings.condJoin')) }) : '';
  }

  function profileUsesAlts(id) {
    const p = profiles.find((x) => x.id === id);
    return !!p && p.accounts.length > 1;
  }

  /** The accounts of a profile as a player knows them: «Main · name», «Alt 1 · name». */
  function accountNames(id) {
    const p = profiles.find((x) => x.id === id);
    return (p && p.accounts.length ? p.accounts : [{ index: 1 }]).map((a) => ({
      index: a.index,
      label: (a.index === 1 ? t('dash.main') : t('dash.alt', { n: a.index - 1 })) + (a.name ? ` · ${a.name}` : ''),
    }));
  }

  /**
   * The control for one field. Returns {el, set, toggle?, kind, noteEl?, sync?}. Every change goes to draft.set;
   * the page calls sync() after any change of the draft. ctx: {snackbar, compact, redraw}
   */
  function control(field, draft, ctx = {}) {
    const v = draft.get(field.key);
    const label = field.label;
    switch (field.kind) {
      case 'switch': {
        const c = switchControl({ checked: !!v, label, onChange: (x) => draft.set(field.key, x) });
        if (field.key !== 'shop_save_up') return { ...c, kind: 'switch' };
        // What it saves for and how much is still to go stands with the option itself.
        const noteEl = h('div', { class: 'row-note shop-next', attrs: { 'aria-live': 'polite' } });
        let shown = '';
        // One line for the main, and one for each alt while the alts' shop is on.
        const sync = () => {
          const notes = draft.notes || {};
          const names = accountNames(draft.id);
          const alts = draft.get('side_shop') ? names.slice(1).map((a) => `${a.label}: ${shopNext(draft, t, (notes.alt_shops || {})[a.index] || {}, 'side_shop')}`) : [];
          const main = (profileUsesAlts(draft.id) && (notes.shop_perks || alts.length) ? `${names[0].label}: ` : '') + shopNext(draft, t);
          const lines = [main, ...alts];
          if (lines.join('\n') === shown) return;
          shown = lines.join('\n');
          clear(noteEl);
          for (const text of lines) noteEl.append(h('div', { text }));
        };
        sync();
        return { ...c, kind: 'switch', noteEl, sync };
      }
      case 'choice':
        if (field.picker === 'own_list') {
          // The bot's choices, then the commands the player added; adding one picks it.
          const own = () => draft.get('max_perks_own_lists') || [];
          const ctl = choiceControl({
            label, value: v, startOpen: ctx.startOpen,
            options: () => [
              ...field.choiceOrder.map((k) => ({ value: k, label: field.choices[k] })),
              ...[...new Set([...own(), ...(draft.get(field.key) in field.choices ? [] : [draft.get(field.key)])])].map((x) => ({ value: x, label: x, own: true })),
            ],
            onChange: (x) => draft.set(field.key, x),
            own: {
              add(text) {
                const command = ownList(text);
                if (!command) return { error: t('settings.ownBad') };
                const same = field.choiceOrder.find((k) => field.choices[k].endsWith(`(${command})`));
                if (!same && !own().includes(command) && own().length >= 20) return { error: t('settings.ownFull', { n: 20 }) };
                draft.set(field.key, same || command, same || own().includes(command) ? own() : [...own(), command]);
                return { value: same || command };
              },
              remove(command) {
                const next = draft.get(field.key) === command ? field.default : draft.get(field.key);
                draft.set(field.key, next, own().filter((x) => x !== command));
                return next;
              },
            },
          });
          return { ...ctl, set: (x) => { ctl.set(x); ctl.rebuild(); }, kind: 'choice' };
        }
        return { ...choiceControl({ label, value: v, options: () => field.choiceOrder.map((k) => ({ value: k, label: field.choices[k] })), onChange: (x) => draft.set(field.key, x), startOpen: ctx.startOpen }), kind: 'choice' };
      case 'profile':
        return {
          ...choiceControl({
            label, value: v || '',
            options: () => [{ value: '', label: t('settings.profileNone') }, ...profiles.filter((p) => p.id !== draft.id).map((p) => ({ value: p.id, label: p.name }))],
            onChange: (x) => draft.set(field.key, x),
          }),
          kind: 'choice',
        };
      case 'number':
      case 'text':
        // A read-only engine fact next to the field (e.g. the detected Server Reset Minute).
        return { ...textField({ field, value: v, label, onValue: (x, ok) => { draft.invalid = draft.invalid || {}; if (ok) { delete draft.invalid[field.key]; draft.set(field.key, x); } else { draft.invalid[field.key] = true; draft.emit(field.key); } } }), kind: field.kind, note: (draft.notes && draft.notes[field.key]) || '' };
      case 'list':
        return { ...chipList({ value: v, label, onValue: (x) => draft.set(field.key, x) }), kind: 'list' };
      case 'accounts': {
        // One toggle per account of this profile (main, alt 1, …); the value is their indexes (1 = main).
        const accounts = () => accountNames(draft.id);
        return { ...accountToggles({ value: v, label, accounts, onValue: (x) => draft.set(field.key, x) }), kind: 'accounts' };
      }
      case 'order':
        // The shop's perks: the value is their numbers, the first to buy first (all of them, or the player's choice).
        return { ...orderedPick({ value: () => chosenPerks(draft), auto: () => !!draft.get('shop_auto_pick'), facts: () => ({ levels: (draft.notes || {})[field.key] || {}, order: ((draft.notes || {}).shop || {}).order || [], of: profileUsesAlts(draft.id) ? accountNames(draft.id)[0].label : '' }), label, labelAuto: field.label_auto || label, items: field.items || [], onValue: (x) => draft.set(field.key, x, leftOut(draft)), startOpen: ctx.startOpen }), kind: 'choice' };
      case 'json':
        return { ...jsonField({ field, value: v, label, onValue: (x, ok) => { if (ok) draft.set(field.key, x); } }), kind: 'json' };
      case 'action': {
        const needsAlts = field.side_only && !profileUsesAlts(draft.id);
        const spends = field.key in SPENDS;
        const say = (text) => ctx.snackbar && ctx.snackbar.show(text);
        let busy = false;
        const press = async () => {
          if (busy) return;
          busy = true;
          const request = { id: draft.id, action: ACTIONS[field.key] || field.key };
          if (spends) request.revision = draft.revision;
          const setupWas = draft.get('fast_setup');
          try {
            const res = await bridge.call('profile.action', request);
            // The press is stored in the profile too: without this the next Save would conflict.
            await reload(draft).catch(() => {});
            say(t(field.widget === 'request_now' && res.applied !== 'live' ? 'settings.actionNotRunning' : 'settings.actionQueued'));
            if (draft.get('fast_setup') !== setupWas && ctx.redraw) ctx.redraw();
          } catch (e) {
            if (e.code !== 'conflict') { say(t('common.error', { msg: e.message })); return; }
            await reload(draft);
            say(t('settings.actionConflict'));
            if (ctx.redraw) ctx.redraw();
          } finally { busy = false; }
        };
        const btn = h('button', { class: 'btn btn-tonal', type: 'button', text: field.label, disabled: needsAlts, on: { click: press } });
        const fact = field.key === 'fast_setup_round' && draft.notes ? draft.notes.fast_setup : '';
        if (!spends) return { el: btn, set: () => {}, kind: 'action', note: needsAlts ? t('settings.noAlts') : (fact || '') };
        const noteEl = h('div', { class: 'row-note', attrs: { 'aria-live': 'polite' } });
        // It runs with the stored settings, so it waits until they are the ones in sight.
        const sync = () => {
          const pick = SPENDS[field.key];
          const why = pick && !draft.get('shop_auto_pick') && !pick(draft).length ? 'settings.actionPickFirst'
            : draft.isDirty() || Object.keys(draft.invalid || {}).length ? 'settings.actionSaveFirst' : '';
          btn.disabled = !!why;
          noteEl.textContent = why ? t(why) : '';
          noteEl.hidden = !why;
        };
        sync();
        return { el: btn, set: () => {}, kind: 'action', noteEl, sync };
      }
      default:
        return { el: h('span', { text: valueText(field, v) }), set: () => {}, kind: 'unknown' };
    }
  }

  return {
    schema, drafts, draftFor, save, affected, visible, valueText, conditionText, control,
    invalidCount: (draft) => Object.keys(draft.invalid || {}).length,
    get profiles() { return profiles; },
    refreshProfiles: async () => { profiles = await bridge.call('profiles.list'); return profiles; },
  };
}

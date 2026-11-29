// «Account token» group: one row per account of a profile (the main, then each alt), shown as
// set / not set only, with Set / Replace, Remove and «Add alt account». The ONE implementation of the
// token actions: Home, Settings (both interfaces) and Profiles all call these, so a change made in
// one place is seen in the others (each refreshes from profiles.list after a change).
// A token goes from the password box straight to secrets.set and is dropped; it is never put in the
// DOM, in a log line or in page state, and the bridge never sends one back.
import { h, icon } from './dom.js';
import { t } from './strings.js';
import { promptText, dialog } from './widgets.js';

export function accountName(a) { return a.index === 1 ? t('dash.main') : t('dash.alt', { n: a.index - 1 }); }

/** Pure: what each row shows. No token text exists here, only {set, last4}. */
export function accountRows(profile) {
  return (profile && profile.accounts ? profile.accounts : []).map((a) => {
    const set = !!(a.token && a.token.set);
    return {
      index: a.index,
      slot: a.index === 1 ? 'main' : 'alt',
      name: accountName(a),
      label: a.label || '',
      set,
      state: set ? t('tokens.stateSet') : t('tokens.stateNotSet'),
      masked: set ? `••••••••${a.token.last4 ? ` ${a.token.last4}` : ''}` : '',
      // the main row of a profile without a token has nothing to remove; an alt row can always go
      canRemove: set || a.index > 1,
    };
  });
}

/**
 * The token actions. deps: {bridge, notify(text), refresh(), ask?(opts), confirm?(opts)}.
 * ask/confirm default to the shared dialogs (tests pass their own).
 */
export function tokenActions(deps) {
  const { bridge } = deps;
  const notify = deps.notify || (() => {});
  const refresh = deps.refresh || (async () => {});
  const ask = deps.ask || ((o) => promptText(o));
  const confirm = deps.confirm || (async ({ title, text, ok }) => !!(await dialog({
    title, body: [h('p', { class: 'dialog-text', text })],
    buttons: [{ label: t('common.cancel'), value: false }, { label: ok, danger: true, value: true }],
  })));
  const guard = (fn) => async (...a) => {
    try { return await fn(...a); } catch (e) { notify(t('common.error', { msg: e.message })); return false; }
  };

  /** a: an account of p, or null for a new alt. Resolves true when a token was saved. */
  const set = guard(async (p, a) => {
    const name = a ? `${p.name} · ${accountName(a)}` : `${p.name} · ${t('dash.alt', { n: p.accounts.length })}`;
    let token = await ask({ title: t('profiles.tokenDialogTitle', { account: name }), message: t('profiles.tokenDialogBody'), placeholder: t('profiles.tokenPlaceholder'), secret: true, okLabel: t('common.save') });
    if (!token || !String(token).trim()) return false;
    const params = { profile_id: p.id, slot: a && a.index === 1 ? 'main' : 'alt', token };
    if (a) params.index = a.index;
    try { await bridge.call('secrets.set', params); } finally { token = null; params.token = null; }
    notify(t('profiles.tokenSaved', { account: name }));
    await refresh();
    return true;
  });

  const remove = guard(async (p, a) => {
    const ok = await confirm(a.index === 1
      ? { title: t('profiles.removeToken'), text: t('profiles.removeMainConfirm', { name: p.name }), ok: t('profiles.removeToken') }
      : { title: t('profiles.removeToken'), text: t('tokens.removeAltConfirm', { name: p.name, account: accountName(a) }), ok: t('profiles.removeToken') });
    if (!ok) return false;
    await bridge.call('secrets.remove', { profile_id: p.id, index: a.index });
    notify(t('tokens.removed', { account: `${p.name} · ${accountName(a)}` }));
    await refresh();
    return true;
  });

  return { set, add: (p) => set(p, null), remove };
}

/**
 * The «Account token» group for one profile. opts: {id (DOM id), importSecrets?: fn}.
 * Each row: name, state chip (Set ••••1234 / Not set), Set|Replace, Remove.
 */
export function tokenGroup(profile, actions, opts = {}) {
  const rows = accountRows(profile);
  const list = h('ul', { class: 'token-list' }, rows.map((r) => {
    const acc = profile.accounts.find((x) => x.index === r.index);
    return h('li', { class: `token-row${r.set ? ' is-set' : ''}`, dataset: { index: r.index, slot: r.slot } },
      h('div', { class: 'token-texts' },
        h('div', { class: 'token-name' }, h('span', { class: 'token-acc', text: r.name }), r.label && r.label !== 'not signed in' ? h('span', { class: 'token-label', text: r.label, attrs: { dir: 'auto' } }) : null),
        h('div', { class: 'token-state' }, h('span', { class: `state ${r.set ? 'state-running' : 'state-no_token'}`, text: r.state }), r.masked ? h('span', { class: 'token-mask', text: r.masked, attrs: { 'aria-hidden': 'true' } }) : null)),
      h('div', { class: 'token-actions' },
        h('button', { class: 'btn btn-tonal token-set', type: 'button', attrs: { 'aria-label': `${r.set ? t('profiles.replaceShort') : t('profiles.setShort')} ${r.name}` }, on: { click: () => actions.set(profile, acc) } }, icon('key', 18), h('span', { text: r.set ? t('profiles.replaceShort') : t('profiles.setShort') })),
        r.canRemove ? h('button', { class: 'btn btn-outlined token-remove', type: 'button', attrs: { 'aria-label': `${t('profiles.removeToken')} ${r.name}` }, on: { click: () => actions.remove(profile, acc) } }, icon('delete', 18), h('span', { text: t('profiles.removeToken') })) : null));
  }));
  return h('section', { class: 'card token-card', id: opts.id || null, attrs: { 'aria-label': t('tokens.title') } },
    h('div', { class: 'token-head' }, h('h2', { text: t('tokens.title') }), h('span', { class: 'state', text: t('tokens.badge') })),
    h('p', { text: t('tokens.body') }),
    list,
    h('div', { class: 'btn-row token-more' },
      h('button', { class: 'btn btn-outlined token-add', type: 'button', on: { click: () => actions.add(profile) } }, icon('add', 18), h('span', { text: t('tokens.addAlt') })),
      opts.importSecrets ? h('button', { class: 'btn btn-text token-import', type: 'button', on: { click: opts.importSecrets } }, icon('download', 18), h('span', { text: t('io.importSecrets') })) : null));
}

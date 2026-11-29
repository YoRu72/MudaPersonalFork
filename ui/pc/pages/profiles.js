// PC Profiles: a dense table of profiles × accounts. Tokens are write-only (set / not set · last 4).
import { h, icon, clear } from '../../shared/dom.js';
import { t } from '../../shared/strings.js';
import { dialog, promptText } from '../../shared/widgets.js';
import { stateChip, accountLabel } from './dashboard.js';

export async function profilesPage(app) {
  const { bridge, core } = app;
  const tbody = h('tbody');
  const el = h('div', { class: 'pane pane-main', style: { flex: '1' } }, h('div', { class: 'table-wrap' }, h('table', { class: 'table' },
    h('thead', {}, h('tr', {}, ['profiles.colName', 'profiles.colAccount', 'profiles.colToken', 'profiles.colState', 'profiles.colActions'].map((k, i) => h('th', { text: t(k), style: i === 4 ? { 'text-align': 'end' } : {} })))),
    tbody)));

  const guard = (fn) => async (...a) => { try { await fn(...a); } catch (e) { app.snackbar.show(e.message); } };

  const setToken = guard(async (p, a) => {
    const name = a ? `${p.name} · ${accountLabel(a)}` : `${p.name} · ${t('dash.alt', { n: p.accounts.length })}`;
    const token = await promptText({ title: t('profiles.tokenDialogTitle', { account: name }), message: t('profiles.tokenDialogBody'), placeholder: t('profiles.tokenPlaceholder'), secret: true, okLabel: t('common.save') });
    if (token === null || !token.trim()) return;
    await bridge.call('secrets.set', { profile_id: p.id, slot: a && a.index === 1 ? 'main' : 'alt', index: a ? a.index : undefined, token });
    app.snackbar.show(t('profiles.tokenSaved', { account: name }));
    await refresh();
  });
  const removeToken = guard(async (p, a) => { await bridge.call('secrets.remove', { profile_id: p.id, index: a.index }); await refresh(); });
  const askName = (title, value) => promptText({ title, placeholder: t('profiles.namePlaceholder'), value, okLabel: t('common.save') });
  const create = guard(async () => { const n = await askName(t('profiles.new'), ''); if (n) { await bridge.call('profile.create', { name: n }); app.snackbar.show(t('profiles.created', { name: n })); await refresh(); } });
  const duplicate = guard(async (p) => { const n = await askName(t('profiles.duplicate'), `${p.name} copy`); if (n) { await bridge.call('profile.duplicate', { id: p.id, name: n }); app.snackbar.show(t('profiles.created', { name: n })); await refresh(); } });
  const rename = guard(async (p) => { const n = await askName(t('profiles.rename'), p.name); if (n && n !== p.name) { await bridge.call('profile.rename', { id: p.id, name: n }); core.drafts.delete(p.id); app.snackbar.show(t('profiles.renamed', { name: n })); await refresh(); } });
  const remove = guard(async (p) => {
    const ok = await dialog({ title: t('profiles.delete'), body: [h('p', { class: 'dialog-text', text: t('profiles.deleteConfirm', { name: p.name }) })], buttons: [{ label: t('common.cancel'), value: false }, { label: t('profiles.delete'), danger: true, value: true }] });
    if (ok) { await bridge.call('profile.delete', { id: p.id }); core.drafts.delete(p.id); app.snackbar.show(t('profiles.deleted', { name: p.name })); await refresh(); }
  });
  const exportOne = guard(async (p) => { const r = await bridge.call('profile.export', { id: p.id }); await navigator.clipboard.writeText(r.json); app.snackbar.show(t('profiles.exported', { name: p.name })); });

  function iconBtn(name, label, fn) { return h('button', { class: 'icon-btn', type: 'button', attrs: { title: label, 'aria-label': label }, on: { click: fn } }, icon(name, 20)); }

  function render() {
    clear(tbody);
    for (const p of core.profiles) {
      const st = (app.status.profiles[p.id] || {}).state || 'stopped';
      tbody.append(h('tr', { class: 'group-row' },
        h('td', { attrs: { colspan: '3' } }, p.name),
        h('td', {}, stateChip(st)),
        h('td', {}, h('div', { class: 'cell-actions' },
          h('button', { class: 'btn btn-text', type: 'button', on: { click: () => setToken(p, null) } }, icon('add', 18), t('profiles.addAlt')),
          iconBtn('copy', t('profiles.duplicate'), () => duplicate(p)),
          iconBtn('edit', t('profiles.rename'), () => rename(p)),
          iconBtn('download', t('profiles.export'), () => exportOne(p)),
          iconBtn('delete', t('profiles.delete'), () => remove(p))))));
      for (const a of p.accounts) {
        tbody.append(h('tr', {},
          h('td', { class: 'muted', text: '' }),
          h('td', {}, h('span', { class: 'acc-name', text: accountLabel(a) }), h('span', { class: 'muted', text: `  ${a.label}`, attrs: { dir: 'auto' } })),
          h('td', { class: a.token.set ? 'mono' : 'muted', text: a.token.set ? t('profiles.tokenSet', { last4: `…${a.token.last4}` }) : t('profiles.tokenNotSet') }),
          h('td', {}, stateChip(((app.status.profiles[p.id] || {}).accounts || []).find((x) => x.index === a.index)?.state || (a.token.set ? 'stopped' : 'no_token'))),
          h('td', {}, h('div', { class: 'cell-actions' },
            h('button', { class: 'btn btn-tonal', type: 'button', style: { 'inline-size': '160px' }, on: { click: () => setToken(p, a) } }, icon('key', 18), a.token.set ? t('profiles.replaceToken') : t('profiles.setToken')),
            h('button', { class: 'btn btn-outlined', type: 'button', style: { 'inline-size': '112px' }, disabled: !a.token.set && a.index === 1, on: { click: () => removeToken(p, a) } }, t('profiles.removeToken'))))));
      }
    }
  }
  async function refresh() { await core.refreshProfiles(); render(); }
  const off = bridge.on('status', render);
  render();
  const actions = [
    h('button', { class: 'btn btn-outlined', type: 'button', style: { 'min-width': '128px' }, on: { click: () => app.snackbar.show(t('profiles.import')) } }, t('profiles.import')),
    h('button', { class: 'btn btn-filled', type: 'button', style: { 'min-width': '128px' }, on: { click: create } }, icon('add', 18), t('profiles.new')),
  ];
  return { el, title: t('profiles.title'), sub: t('profiles.subtitle'), actions, destroy: off };
}

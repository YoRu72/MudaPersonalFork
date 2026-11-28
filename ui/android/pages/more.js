// Android More: Profiles (tokens write-only), Keep running, Updates, About, theme.
import { h, icon, clear } from '../../shared/dom.js';
import { t, duration } from '../../shared/strings.js';
import { switchControl, promptText, dialog } from '../../shared/widgets.js';
import { toggleTheme } from '../../shared/theme.js';
import { accountLabel, stateChip } from './home.js';

function listItem(iconName, title, sub, onClick, trailing) {
  return h('button', { class: 'list-item', type: 'button', on: { click: onClick } },
    h('span', { class: 'list-icon' }, icon(iconName)), h('span', {}, h('div', { class: 'list-title', text: title }), sub ? h('div', { class: 'list-sub', text: sub }) : null),
    trailing || icon('chevron', 20));
}

export async function morePage(app) {
  const theme = () => (document.documentElement.dataset.theme === 'light' ? t('theme.light') : t('theme.dark'));
  const themeSub = h('span', { text: theme() });
  const el = h('div', {},
    h('div', { class: 'list' },
      listItem('profiles', t('nav.profiles'), t('more.profilesSub', { n: app.core.profiles.length }), () => app.go('more/profiles')),
      listItem('battery', t('nav.keepRunning'), t('keep.battery'), () => app.go('more/keep')),
      listItem('updates', t('nav.updates'), t('updates.installed', { v: app.bridge.info.app_version }), () => app.go('more/updates')),
      listItem('about', t('nav.about'), t('app.tagline'), () => app.go('more/about'))),
    h('div', { class: 'list' },
      h('button', { class: 'list-item', type: 'button', on: { click: () => { toggleTheme(); themeSub.textContent = theme(); } } },
        h('span', { class: 'list-icon' }, icon('theme')), h('span', {}, h('div', { class: 'list-title', text: t('theme.toggle') }), h('div', { class: 'list-sub' }, themeSub)), h('span'))));
  return { el, title: t('nav.more') };
}

export async function profilesPage(app) {
  const { bridge, core } = app;
  const el = h('div');
  const guard = (fn) => async (...a) => { try { await fn(...a); } catch (e) { app.snackbar.show(e.message); } };
  const askName = (title, value) => promptText({ title, placeholder: t('profiles.namePlaceholder'), value, okLabel: t('common.save') });
  const refresh = async () => { await core.refreshProfiles(); render(); };

  const setToken = guard(async (p, a) => {
    const name = a ? `${p.name} · ${accountLabel(a)}` : `${p.name} · ${t('dash.alt', { n: p.accounts.length })}`;
    const token = await promptText({ title: t('profiles.tokenDialogTitle', { account: name }), message: t('profiles.tokenDialogBody'), placeholder: t('profiles.tokenPlaceholder'), secret: true, okLabel: t('common.save') });
    if (!token || !token.trim()) return;
    await bridge.call('secrets.set', { profile_id: p.id, slot: a && a.index === 1 ? 'main' : 'alt', index: a ? a.index : undefined, token });
    app.snackbar.show(t('profiles.tokenSaved', { account: name }));
    await refresh();
  });
  const removeAlt = guard(async (p, a) => { await bridge.call('secrets.remove', { profile_id: p.id, index: a.index }); await refresh(); });
  const actions = {
    duplicate: guard(async (p) => { const n = await askName(t('profiles.duplicate'), `${p.name} copy`); if (n) { await bridge.call('profile.duplicate', { id: p.id, name: n }); await refresh(); } }),
    rename: guard(async (p) => { const n = await askName(t('profiles.rename'), p.name); if (n && n !== p.name) { await bridge.call('profile.rename', { id: p.id, name: n }); core.drafts.delete(p.id); await refresh(); } }),
    export: guard(async (p) => { const r = await bridge.call('profile.export', { id: p.id }); await navigator.clipboard.writeText(r.json); app.snackbar.show(t('profiles.exported', { name: p.name })); }),
    delete: guard(async (p) => {
      const ok = await dialog({ title: t('profiles.delete'), body: [h('p', { class: 'dialog-text', text: t('profiles.deleteConfirm', { name: p.name }) })], buttons: [{ label: t('common.cancel'), value: false }, { label: t('profiles.delete'), danger: true, value: true }] });
      if (ok) { await bridge.call('profile.delete', { id: p.id }); core.drafts.delete(p.id); await refresh(); }
    }),
  };

  function render() {
    clear(el);
    for (const p of core.profiles) {
      const st = (app.status.profiles[p.id] || {}).state || 'stopped';
      el.append(h('section', { class: 'pcard', attrs: { 'aria-label': p.name } },
        h('div', { class: 'pcard-head' }, h('span', { class: 'pcard-name', text: p.name }), stateChip(st)),
        h('ul', { class: 'acc-list' }, p.accounts.map((a) => h('li', { class: 'acc' },
          h('span', { class: 'acc-name', text: `${accountLabel(a)} · ${a.label}`, attrs: { dir: 'auto' } }),
          h('span', { class: 'acc-actions' },
            a.index > 1 ? h('button', { class: 'icon-btn', type: 'button', attrs: { 'aria-label': `${t('profiles.removeToken')} ${accountLabel(a)}` }, on: { click: () => removeAlt(p, a) } }, icon('delete', 20)) : null,
            h('button', { class: 'btn btn-tonal', type: 'button', style: { 'inline-size': '120px' }, on: { click: () => setToken(p, a) } }, icon('key', 18), a.token.set ? t('profiles.replaceShort') : t('profiles.setShort'))),
          h('span', { class: 'acc-sub token-line', text: a.token.set ? t('profiles.tokenSet', { last4: `…${a.token.last4}` }) : t('profiles.tokenNotSet') })))),
        h('div', { class: 'btn-row', style: { '--n': '2' } },
          h('button', { class: 'btn btn-outlined', type: 'button', on: { click: () => setToken(p, null) } }, icon('add', 18), t('profiles.addAlt')),
          h('button', { class: 'btn btn-outlined', type: 'button', text: t('profiles.duplicate'), on: { click: () => actions.duplicate(p) } }),
          h('button', { class: 'btn btn-outlined', type: 'button', text: t('profiles.rename'), on: { click: () => actions.rename(p) } }),
          h('button', { class: 'btn btn-outlined', type: 'button', text: t('profiles.export'), on: { click: () => actions.export(p) } })),
        h('div', { class: 'btn-row', style: { '--n': '1', 'margin-block-start': '8px' } },
          h('button', { class: 'btn btn-danger-text', type: 'button', on: { click: () => actions.delete(p) } }, icon('delete', 18), t('profiles.delete')))));
    }
    el.append(h('div', { class: 'btn-row', style: { '--n': '1' } }, h('button', { class: 'btn btn-filled btn-lg', type: 'button', on: { click: guard(async () => { const n = await askName(t('profiles.new'), ''); if (n) { await bridge.call('profile.create', { name: n }); await refresh(); } }) } }, icon('add', 20), t('profiles.new'))));
  }
  render();
  return { el, title: t('profiles.title'), back: 'more' };
}

function switchRow(label, desc, checked) {
  const s = switchControl({ checked, label, onChange: () => {} });
  const row = h('div', { class: 'row is-switch' }, h('div', {}, h('div', { class: 'row-label', text: label }), desc ? h('div', { class: 'row-desc', text: desc }) : null), h('div', { class: 'row-control' }, s.el));
  row.addEventListener('click', (ev) => { if (!ev.target.closest('button')) s.toggle(); });
  return row;
}

export async function keepRunningPage(app) {
  const st = await app.bridge.call('keepalive.state');
  const line = (iconName, title, ok, okText, badText) => h('div', { class: 'list-item', attrs: { role: 'group' } }, h('span', { class: 'list-icon' }, icon(ok ? 'check' : iconName)), h('span', {}, h('div', { class: 'list-title', text: title }), h('div', { class: 'list-sub', text: ok ? okText : badText })), h('button', { class: `btn ${ok ? 'btn-outlined' : 'btn-tonal'}`, type: 'button', style: { 'min-width': '96px' }, text: t('keep.open') }));
  const el = h('div', {},
    h('div', { class: 'list' },
      line('battery', t('keep.battery'), st.battery_ok, t('keep.batteryOk'), t('keep.batteryBad')),
      line('about', t('keep.notifications'), st.notifications_ok, t('keep.notificationsOk'), t('keep.notificationsBad')),
      line('about', t('keep.background'), st.background_ok, t('keep.notificationsOk'), t('keep.backgroundBad'))),
    h('div', { class: 'rows' }, switchRow(t('keep.resumeAfterBoot'), '', st.resume_after_boot)));
  return { el, title: t('keep.title'), back: 'more' };
}

export async function updatesPage(app) {
  const st = await app.bridge.call('updates.state');
  const el = h('div', {},
    h('section', { class: 'card' }, h('h2', { text: t('updates.app') }), h('p', { text: `${t('updates.installed', { v: st.app.installed })} · ${t('updates.lastCheck', { t: duration(Date.now() - st.app.last_check) })}` }),
      h('div', { class: 'rows' }, switchRow(t('updates.autoCheck'), '', st.app.auto_check), switchRow(t('updates.betaSwitch'), '', st.app.beta))),
    h('section', { class: 'card' }, h('h2', { text: t('updates.engine') }), h('p', { text: t('updates.installed', { v: st.engine.version }) }),
      h('div', { class: 'rows' }, switchRow(t('updates.betaSwitch'), '', st.engine.channel === 'beta'))),
    h('div', { class: 'btn-row', style: { '--n': '1' } }, h('button', { class: 'btn btn-filled btn-lg', type: 'button', on: { click: async () => { await app.bridge.call('updates.check'); app.snackbar.show(t('updates.upToDate')); } } }, icon('updates', 20), t('updates.check'))));
  return { el, title: t('updates.title'), back: 'more' };
}

export async function aboutPage(app) {
  const el = h('div', {}, h('section', { class: 'card' }, h('h2', { text: t('app.name') }), h('p', { text: t('about.version', { v: app.bridge.info.app_version }) }), h('p', { text: t('about.body') }),
    app.bridge.info.platform === 'fake' ? h('p', { class: 'row-note', text: t('about.fake') }) : null));
  return { el, title: t('about.title'), back: 'more' };
}

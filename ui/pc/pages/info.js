// PC Updates and About (fake-bridge state in W0; W2 wires the real updater).
import { h, icon } from '../../shared/dom.js';
import { t, duration } from '../../shared/strings.js';
import { switchControl } from '../../shared/widgets.js';

function switchRow(label, desc, checked) {
  const s = switchControl({ checked, label, onChange: () => {} });
  const row = h('div', { class: 'row is-switch' }, h('div', { class: 'row-texts' }, h('div', { class: 'row-label', text: label }), desc ? h('div', { class: 'row-desc', text: desc }) : null), h('div', { class: 'row-control' }, s.el));
  row.addEventListener('click', (ev) => { if (!ev.target.closest('button')) s.toggle(); });
  return row;
}

export async function updatesPage(app) {
  const st = await app.bridge.call('updates.state');
  const check = async () => { await app.bridge.call('updates.check'); app.snackbar.show(t('updates.upToDate')); };
  const el = h('div', { class: 'pane pane-main', style: { flex: '1' } }, h('div', { class: 'cards' },
    h('section', { class: 'card' }, h('h2', { text: t('updates.app') }), h('p', { class: 'hint', text: `${t('updates.installed', { v: st.app.installed })} · ${t('updates.lastCheck', { t: duration(Date.now() - st.app.last_check) })}` }),
      h('div', { style: { display: 'flex', 'flex-direction': 'column', gap: '8px' } }, switchRow(t('updates.autoCheck'), '', st.app.auto_check), switchRow(t('updates.betaSwitch'), '', st.app.beta)),
      h('div', { class: 'btn-row', style: { '--n': '1' } }, h('button', { class: 'btn btn-filled', type: 'button', on: { click: check } }, icon('updates', 18), t('updates.check')))),
    h('section', { class: 'card' }, h('h2', { text: t('updates.engine') }), h('p', { class: 'hint', text: t('updates.installed', { v: st.engine.version }) }),
      h('div', { style: { display: 'flex', 'flex-direction': 'column', gap: '8px' } }, switchRow(t('updates.betaSwitch'), '', st.engine.channel === 'beta')),
      h('div', { class: 'btn-row', style: { '--n': '1' } }, h('button', { class: 'btn btn-filled', type: 'button', on: { click: check } }, icon('updates', 18), t('updates.check'))))));
  return { el, title: t('updates.title'), sub: '', actions: [] };
}

export async function aboutPage(app) {
  const el = h('div', { class: 'pane pane-main', style: { flex: '1' } }, h('div', { class: 'cards' },
    h('section', { class: 'card' }, h('h2', { text: t('app.name') }), h('p', { class: 'hint', text: t('about.version', { v: app.bridge.info.app_version }) }), h('p', { text: t('about.body') }),
      app.bridge.info.platform === 'fake' ? h('p', { class: 'row-note', text: t('about.fake') }) : null)));
  return { el, title: t('about.title'), sub: t('app.tagline'), actions: [] };
}

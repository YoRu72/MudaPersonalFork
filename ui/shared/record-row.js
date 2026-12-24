// «Record button presses» on the Logs page, for both interfaces: one switch for every profile (it stays on
// over a restart), what it is doing now, and one tap to export only what it wrote.
import { h, icon } from './dom.js';
import { t } from './strings.js';
import { switchControl } from './widgets.js';

const ONLY = { feature: 'buttons' };

/** `null` when the engine cannot record. `notify(text)` shows a short message. */
export async function recordRow({ bridge, logs, notify }) {
  if (!bridge.has('logs.record')) return null;
  let state;
  try { state = await bridge.call('logs.record'); } catch { return null; }

  const note = h('div', { class: 'row-note', attrs: { 'aria-live': 'polite' } });
  const control = switchControl({ checked: state.on, label: t('record.title'), onChange: change });
  const save = h('button', { class: 'btn btn-tonal', type: 'button', on: { click: exportLines } }, icon('download', 18), t('record.export'));
  const row = h('div', { class: 'row is-switch' },
    h('div', { class: 'row-texts' },
      h('div', { class: 'row-label' }, h('span', { text: t('record.title') })),
      h('div', { class: 'row-desc', text: t('record.hint') }), note),
    h('div', { class: 'row-control' }, control.el), save);
  row.addEventListener('click', (ev) => { if (!ev.target.closest('button')) control.toggle(); });

  function sync() {
    const n = logs.all.filter((e) => e.feature === ONLY.feature).length;
    note.hidden = !state.on;
    note.textContent = state.running ? t('record.on', { n: n.toLocaleString('en') }) : t('record.waiting');
    save.hidden = n === 0;
  }
  async function change(on) {
    try { state = await bridge.call('logs.record', { on }); } catch (e) { notify(t('common.error', { msg: e.message })); }
    control.set(state.on);
    sync();
  }
  async function exportLines(ev) {
    ev.stopPropagation();
    try { const n = await logs.exportTxt(ONLY); if (n !== null) notify(t('logs.exported', { n })); } catch (e) { notify(t('common.error', { msg: e.message })); }
  }

  const offs = [logs.on(sync), bridge.on('status', (s) => {
    state.running = Object.values((s && s.profiles) || {}).some((p) => p.state === 'running');
    sync();
  })];
  sync();
  return { el: h('div', { class: 'logs-record' }, row), destroy() { for (const off of offs) off(); } };
}

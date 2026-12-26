// «Record button presses» on the Logs page, for both interfaces: one switch for every profile (it stays on
// over a restart), what it is doing now, and one tap to export only what it wrote:
// all of it, or without the bot's own presses.
import { h, icon } from './dom.js';
import { t } from './strings.js';
import { switchControl } from './widgets.js';

const ALL = { feature: 'buttons' };
const MINE = { feature: 'buttons.mine' };

/** `null` when the engine cannot record. `notify(text)` shows a short message. */
export async function recordRow({ bridge, logs, notify }) {
  if (!bridge.has('logs.record')) return null;
  let state;
  try { state = await bridge.call('logs.record'); } catch { return null; }

  const note = h('div', { class: 'row-note', attrs: { 'aria-live': 'polite' } });
  const control = switchControl({ checked: state.on, label: t('record.title'), onChange: change });
  const button = (only, text) => h('button', { class: 'btn btn-tonal', type: 'button', on: { click: (ev) => exportLines(ev, only) } }, icon('download', 18), text);
  const saveMine = button(MINE, t('record.exportMine'));
  const saveAllText = h('span');
  const saveAll = button(ALL, saveAllText);
  const save = h('div', { class: 'record-save' }, saveMine, saveAll);
  const row = h('div', { class: 'row is-switch' },
    h('div', { class: 'row-texts' },
      h('div', { class: 'row-label' }, h('span', { text: t('record.title') })),
      h('div', { class: 'row-desc', text: t('record.hint') }), note),
    h('div', { class: 'row-control' }, control.el), save);
  row.addEventListener('click', (ev) => { if (!ev.target.closest('button')) control.toggle(); });

  function sync() {
    let n = 0; let m = 0;
    for (const e of logs.all) { if (e.feature === MINE.feature) n += 1; else if (e.feature === 'buttons.bot') m += 1; }
    note.hidden = !state.on;
    note.textContent = state.running ? t('record.on', { n: n.toLocaleString('en'), m: m.toLocaleString('en') }) : t('record.waiting');
    save.hidden = n + m === 0;
    saveMine.hidden = n === 0 || m === 0;
    saveAllText.textContent = t(saveMine.hidden ? 'record.exportOne' : 'record.exportAll');
  }
  async function change(on) {
    try { state = await bridge.call('logs.record', { on }); } catch (e) { notify(t('common.error', { msg: e.message })); }
    control.set(state.on);
    sync();
  }
  async function exportLines(ev, only) {
    ev.stopPropagation();
    try { const n = await logs.exportTxt(only); if (n !== null) notify(t('logs.exported', { n })); } catch (e) { notify(t('common.error', { msg: e.message })); }
  }

  const offs = [logs.on(sync), bridge.on('status', (s) => {
    state.running = Object.values((s && s.profiles) || {}).some((p) => p.state === 'running');
    sync();
  })];
  sync();
  /** On, or with lines to export: worth its place on a small screen. */
  const inUse = () => state.on || !save.hidden;
  return { el: h('div', { class: 'logs-record' }, row), inUse, destroy() { for (const off of offs) off(); } };
}

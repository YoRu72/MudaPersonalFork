// Android Home: how much runs with Start all / Stop all, then one card per profile (accounts, next action,
// its settings and logs, a big Start/Stop low in the card).
import { h, icon, clear } from '../../shared/dom.js';
import { t, duration } from '../../shared/strings.js';
import { accountRunButton, shopLine } from '../../shared/widgets.js';

export function stateChip(state, text) { return h('span', { class: `state state-${state}`, text: text || t(`state.${state}`) }); }
/** «1 of 2 running» when a profile runs only some of its accounts (per-account Run/Stop), else the state. */
export function profileChip(st) {
  const partial = st.state === 'running' && st.total > 1 && st.running >= 1 && st.running < st.total;
  return stateChip(st.state, partial ? t('dash.runningOf', { running: st.running, total: st.total }) : '');
}
export function accountLabel(a) { return a.index === 1 ? t('dash.main') : t('dash.alt', { n: a.index - 1 }); }

const iconButton = (name, label, click) => h('button', { class: 'icon-btn tonal', type: 'button', attrs: { 'aria-label': label, title: label }, on: { click } }, icon(name, 24));

export async function homePage(app) {
  const { bridge, core } = app;
  const el = h('div');

  async function startStop(p, running) {
    try {
      if (running) { await bridge.call('runtime.stop', { ids: [p.id] }); app.snackbar.show(t('dash.stopped', { name: p.name })); }
      else { const r = await bridge.call('runtime.start', { ids: [p.id] }); app.snackbar.show(r.skipped.length ? t('dash.skippedNoToken', { name: p.name }) : t('dash.started', { name: p.name })); }
    } catch (e) { app.snackbar.show(t('common.error', { msg: e.message })); }
  }

  // First run: no profile has a token yet. One card says what to do, with the two ways to do it.
  // «Add token» opens the same «Account token» bar as each profile's settings (ui/shared/token-box.js).
  function addFirstToken() {
    const p = core.profiles[0];
    if (p) openTokenRow(p);
  }
  /** Straight to the «Account token» group at the top of this profile's settings. */
  function openTokenRow(p) { app.settingsProfile = p.id; app.settingsQuery = ''; app.focusTokens = true; app.go('settings'); }
  async function importPresets() {
    try {
      const r = await bridge.call('presets.import');
      if (r.cancelled) return;
      app.snackbar.show(t('io.imported', { n: (r.imported || []).length }));
      await core.refreshProfiles(); render();
    } catch (e) { app.snackbar.show(t('common.error', { msg: e.message })); }
  }
  function firstRunCard() {
    if (core.profiles.some((p) => p.accounts.some((a) => a.token.set))) return null;
    return h('section', { class: 'card first-run', attrs: { 'aria-label': t('first.title') } },
      h('h2', { text: t('first.title') }), h('p', { text: t('first.body') }),
      h('div', { class: 'btn-row', style: { '--n': bridge.has('presets.import') ? '2' : '1' } },
        bridge.has('presets.import') ? h('button', { class: 'btn btn-outlined btn-lg', type: 'button', on: { click: importPresets } }, icon('download', 20), h('span', { text: t('first.import') })) : null,
        h('button', { class: 'btn btn-filled btn-lg', type: 'button', on: { click: addFirstToken } }, icon('key', 20), h('span', { text: t('first.token') }))));
  }

  const guarded = (fn) => async () => { try { await fn(); } catch (e) { app.snackbar.show(t('common.error', { msg: e.message })); } };
  const when = (ms) => (ms < 60000 ? t('dash.now') : t('dash.in', { t: duration(ms) }));
  const fact = (name, text, cls = '') => h('span', { class: `fact${cls}` }, icon(name, 14), h('span', { text }));

  function render() {
    clear(el);
    const first = firstRunCard();
    if (first) el.append(first);
    const ps = Object.values(app.status.profiles);
    const running = ps.filter((x) => x.state === 'running').length;
    const accounts = ps.reduce((n, x) => n + x.accounts.length, 0);
    // One profile needs no totals: its card says the same and has the same buttons.
    if (core.profiles.length > 1) {
      el.append(h('section', { class: 'hero', attrs: { 'aria-label': t('dash.title') } },
        h('div', { class: 'hero-title', text: t('dash.profilesRunning', { running, total: ps.length }) }),
        h('div', { class: 'hero-sub', text: t('dash.accountsCount', { n: accounts }) }),
        h('div', { class: 'btn-row' },
          h('button', { class: 'btn btn-tonal', type: 'button', disabled: ps.every((x) => x.state === 'stopped'), on: { click: guarded(() => bridge.call('runtime.stop', { all: true })) } }, icon('stop', 20), h('span', { text: t('dash.stopAll') })),
          h('button', { class: 'btn btn-run', type: 'button', on: { click: guarded(() => bridge.call('runtime.start', { ids: core.profiles.map((p) => p.id) })) } }, icon('play', 20), h('span', { text: t('dash.startAll') })))));
    }
    const now = Date.now();
    for (const p of core.profiles) {
      const st = app.status.profiles[p.id] || { state: 'stopped', accounts: [] };
      const isRunning = st.state === 'running' || st.state === 'starting';
      const hasToken = p.accounts.some((a) => a.token.set);
      const next = (st.accounts || []).flatMap((a) => (a.next || []).map((n) => ({ ...n, index: a.index }))).sort((a, b) => a.at - b.at)[0];
      const accList = h('ul', { class: 'acc-list' }, p.accounts.map((a) => {
        const ra = (st.accounts || []).find((x) => x.index === a.index) || {};
        const roll = (ra.next || []).find((n) => n.what === 'roll');
        const sub = ra.rolls ? [
          fact('dice', t('dash.rollsShort', ra.rolls)),
          fact('heart', `${t('dash.claim')} ${ra.claim === 'ready' ? t('dash.claimReady') : t('dash.claimCooldown')}`, ra.claim === 'ready' ? ' good' : ''),
          roll ? fact('clock', `${t('dash.nextRoll')} ${when(roll.at - now)}`) : null,
        ] : (a.token.set ? a.label : t('dash.noTokenHint'));
        const chipState = ra.state || (a.token.set ? 'stopped' : 'no_token');
        const chip = chipState === 'no_token'
          ? h('button', { class: 'state state-no_token state-link', type: 'button', attrs: { 'aria-label': t('dash.addToken', { name: `${p.name} · ${accountLabel(a)}` }) }, on: { click: () => openTokenRow(p) } }, t('state.no_token'))
          : stateChip(chipState);
        const who = `${accountLabel(a)} · ${p.name}`;
        const run = accountRunButton({ bridge, profileId: p.id, index: a.index, state: chipState, who, size: 24,
          onResult: (what, r) => {
            if (what === 'error') app.snackbar.show(t('common.error', { msg: r.message }));
            else if (r && r.accepted) app.snackbar.show(t(what === 'stop' ? 'dash.stopped' : 'dash.started', { name: who }));
          } });
        return h('li', { class: `acc${run ? ' has-run' : ''}` }, h('span', { class: 'acc-name', text: accountLabel(a), attrs: { dir: 'auto' } }), chip, run, h('span', { class: `acc-sub${ra.rolls ? ' facts' : ''}`, attrs: { dir: 'auto' } }, sub), shopLine(ra.shop));
      }));
      el.append(h('section', { class: `pcard${isRunning ? ' running' : ''}`, attrs: { 'aria-label': p.name } },
        h('div', { class: 'pcard-head' }, h('span', { class: 'pcard-name', text: p.name }), profileChip(st)),
        accList,
        next ? h('p', { class: 'next-line' }, icon('clock', 18), h('span', { text: `${t(next.what === 'roll' ? 'dash.nextRoll' : next.what === 'claim_reset' ? 'dash.nextClaim' : 'dash.nextDaily')} · ${accountLabel({ index: next.index })} ` }), h('strong', { text: when(next.at - now) })) : null,
        h('div', { class: 'pcard-actions' },
          iconButton('settings', t('dash.editSettings'), () => { app.settingsProfile = p.id; app.go('settings'); }),
          iconButton('logs', t('dash.openLogs'), () => { app.logsProfile = p.name; app.go('logs'); }),
          h('button', { class: `btn btn-lg ${isRunning ? 'btn-tonal' : 'btn-run'}`, type: 'button', disabled: !hasToken && !isRunning, on: { click: () => startStop(p, isRunning) } }, icon(isRunning ? 'stop' : 'play', 20), h('span', { text: isRunning ? t('dash.stop') : t('dash.start') })))));
    }
  }
  const off = bridge.on('status', render);
  const off2 = bridge.on('profiles', render);
  render();
  return { el, title: t('app.name'), destroy() { off(); off2(); } };
}

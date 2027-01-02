// FAKE bridge for development, screenshots and tests. Made-up data only: no real ids, names or tokens.
// URL switches: ?logs=N initial log lines (default 1200) · ?rows=N adds a «Stress test» section of N rows
// · ?seed=N · ?frozen=1 (no live ticking, for stable screenshots) · ?pressed=1 (button presses recorded, switch on).
import fixture from './fixture.schema.js';
import { mergeSave, clone } from './model/draft.js';
import { FEATURES } from './model/logs.js';

function rng(seed) {
  let a = seed >>> 0;
  return () => { a = (a + 0x6d2b79f5) >>> 0; let t = a; t = Math.imul(t ^ (t >>> 15), t | 1); t ^= t + Math.imul(t ^ (t >>> 7), t | 61); return ((t ^ (t >>> 14)) >>> 0) / 4294967296; };
}

const CHARACTERS = ['Asuna Yuuki', 'Rem', 'Mikasa Ackerman', 'Holo', 'Violet Evergarden', 'Megumin', 'Kurisu Makise', 'Saber', 'Zero Two', 'Nezuko Kamado', 'Frieren', 'Makima', 'Marin Kitagawa', 'Mai Sakurajima'];
const SERIES = ['Spice and Wolf', 'Steins;Gate', 'Fate/stay night', 'Frieren', 'Konosuba'];

function makeMessage(feature, r) {
  const ch = CHARACTERS[Math.floor(r() * CHARACTERS.length)];
  const ka = 60 + Math.floor(r() * 900);
  switch (feature) {
    case 'roll': return [`Rolled ${1 + Math.floor(r() * 10)} of 10: best was ${ch} (${ka} ka), below the minimum`, null];
    case 'claim': return [`Claimed ${ch} (${ka} ka) on the first heart`, `claim right used · next claim reset in ${1 + Math.floor(r() * 3)}h ${Math.floor(r() * 60)}m`];
    case 'snipe.character': return [`Sniped ${ch}: on the wishlist, claimed after 0.8 s`, null];
    case 'snipe.series': return [`Series wish ${SERIES[Math.floor(r() * SERIES.length)]}: ${ch} claimed`, null];
    case 'kakera.react': return [`Reacted to kakeraP on ${ch}: +${ka} ka, power ${100 - Math.floor(r() * 40)}% left`, null];
    case 'kakera.loot': return [`$kl spent ${ka * 10} ka`, null];
    case 'give.kakera': return [`Gave ${(ka * 50).toLocaleString('en')} kakera to the main`, 'reason: threshold reached · daily cap 2 of 3'];
    case 'give.spheres': return [`Gave 3 spheres to the main (kept 1)`, null];
    case 'give.harem': return [`Gave harem pages 1-3 to the main (${12 + Math.floor(r() * 30)} characters)`, null];
    case 'perk10': return ['Perk 10 upgraded once (2 spheres)', null];
    case 'max_perks': return [`Max perks: spent 15,000 spheres: 1 character(s) finished (${ch}); 400 left (1 today).`, null];
    case 'shop': return ['Shop perk 5: level 7 bought for 28,000 spheres.', null];
    case 'fast_setup': return ['Fast setup sent: 6 commands', null];
    case 'sphere.oh': return ['$oh: 4 clicks, found 2 spheres', null];
    case 'sphere.oc': return ['$oc: collected the red reward', null];
    case 'sphere.oq': return ['$oq: 3 of 5 solved', null];
    case 'sphere.ot': return ['$ot: daily done', null];
    case 'divorce': return [`Divorced ${ch} (${ka} ka, not protected)`, null];
    case 'status': return [`$tu: claim ${r() > 0.5 ? 'ready' : 'in 47m'}, ${Math.floor(r() * 11)} rolls left, $dk ${r() > 0.5 ? 'ready' : 'in 6h'}`, null];
    case 'updater': return ['Engine is up to date (v6.1.0-dev)', null];
    case 'keepalive': return ['Heartbeat ok', null];
    default: return ['Account loop running', null];
  }
}

// What mudae_core/button_record.py writes for a made-up card.
const PRESSED = [
  'main: buttons command 1 typed by hand: text="$shop" message=1330000000000000100 channel=888000000000000001 guild=777000000000000001',
  'main: buttons card 1 new (1/4) answers command 1, 0.9 s after it: message=1330000000000000101 channel=888000000000000001 guild=777000000000000001 type=0 flags=32768 (components v2)',
  'main: buttons card 1 new (2/4) [0] section type=9 id=1',
  'main: buttons card 1 new (3/4)   [0.0] text type=10 text="**[LVL 3]** Garden perk 1\\n15% > **20%** chance of early rain" id=2',
  'main: buttons card 1 new (4/4)   [0.a] button 1 type=2 style=2(grey) label="16K" emoji="sp1" emoji_id=1437140700604137001 custom_id="garden|buy|1" disabled=no id=3',
  'main: buttons card 1 change (1/4) 6.5 s after the change before: message=1330000000000000101 edited=2026-01-02T03:05:01.000000+00:00',
  'main: buttons card 1 change (2/4) [0.0] text: "**[LVL 3]** Garden perk 1\\n15% > **20%** chance of early rain" → "**[LVL 4]** Garden perk 1\\n20% > **25%** chance of early rain"',
  'main: buttons card 1 change (3/4) [0.a] button 1 (custom_id="garden|buy|1") label: "16K" → "20K"',
  'main: buttons card 1 change (4/4) likely: button 1 [0.a] label="16K" emoji="sp1" custom_id="garden|buy|1" — the text beside it went LVL 3 → LVL 4',
  'main: buttons press 1 by the bot at 18:29:41.183 on "Garden Fairy": button 1 [0.0] emoji="kakeraP" custom_id="garden|k|1" message=1330000000000000201 → accepted after 183 ms; the message: button 1 is greyed out; Mudae: ":kakeraP: Gardener +402 ($k)"',
  'main: buttons press 2 by the bot at 18:29:44.020 on "Moss Knight": button 1 [0.0] emoji="kakeraY" custom_id="garden|k|2" message=1330000000000000202 → refused after 340 ms: "Gardener, you can\'t react to kakera for 45 min."; Discord accepted after 162 ms',
  'alt 1: buttons press 3 by the bot at 18:29:47.551 on "Rain Sprite": button 1 [0.0] label="Marry" custom_id="garden|c|3" message=1330000000000000203 → failed after 95 ms: NotFound: 404 Not Found (error code: 10008): Unknown Message',
];

function pad(n) { return String(n).padStart(2, '0'); }
function stamp(ms) { const d = new Date(ms); return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`; }

export function createFakeTransport(params = new URLSearchParams()) {
  const r = rng(Number(params.get('seed') || 7));
  const frozen = params.has('frozen');
  const stressRows = Math.min(Number(params.get('rows') || 0), 2000);
  const NOW = frozen ? Date.UTC(2026, 10, 28, 18, 30, 0) : Date.now();

  const schema = clone(fixture);
  if (stressRows > 0) {
    schema.sections.push({ id: 'stress-test', title: 'Stress test', description: 'Made-up rows for the scroll measurement.', order: 99 });
    const kinds = ['boolean', 'number', 'text', 'choice'];
    for (let i = 0; i < stressRows; i += 1) {
      const kind = kinds[i % kinds.length];
      const key = `stress_${String(i).padStart(3, '0')}`;
      const f = { label: `Stress row ${i + 1}`, description: i % 3 ? 'A made-up row so the list has real weight while it scrolls.' : '', section: 'Stress test', order: i, type: kind === 'choice' ? 'text' : kind };
      if (kind === 'boolean') f.default = i % 2 === 0;
      if (kind === 'number') { f.default = i; f.min = 0; }
      if (kind === 'text') f.default = '';
      if (kind === 'choice') { f.default = 'a'; f.choices = { a: 'First way', b: 'Second way', c: 'Third way' }; f.choice_order = ['a', 'b', 'c']; }
      schema.fields[key] = f;
    }
  }

  // The main's shop as last read: perk -> level and the spheres to level 10 (perk 8 could not be read).
  // ?shop=auto: the bot chooses, and every level was read.
  const autoShop = params.get('shop') === 'auto';
  const SHOP_LEVELS = Object.fromEntries(Object.entries(autoShop ? { 1: 5, 2: 1, 3: 1, 4: 10, 5: 1, 6: 10, 7: 3, 8: 2, 9: 4, 10: 10 } : { 1: 0, 2: 2, 3: 3, 4: 10, 5: 6, 6: 10, 7: 2, 9: 1, 10: 4 })
    .map(([perk, level]) => [perk, { level, next: level < 10 ? 4000 * (level + 1) : 0, left: 220000 - 2000 * level * (level + 1) }]));
  const SHOP_FACTS = autoShop ? { order: [1, 9, 7, 8, 2, 3, 5, 4, 6, 10], stock: 13050 } : { order: [5, 10, 3, 2, 7, 9, 1, 8, 4, 6], stock: 84000 };
  const tok = (last4) => (last4 ? { set: true, last4 } : { set: false, last4: '' });
  const profiles = [
    { id: 'p-01', name: 'Main garden', revision: 3, accounts: [{ index: 1, label: 'kirin_main', token: tok('x7Qa') }, { index: 2, label: 'kirin_alt1', token: tok('M2pe') }, { index: 3, label: 'kirin_alt2', token: tok('9fRt') }],
      values: { channel_id: '', roll_command: 'wa', auto_give_harem: true, harem_give_trigger: 'pages', harem_give_pages: 3, loot_mode: 'kl', kl_amount: 5000, min_kakera: 180, snipe_mode: true, wishlist: ['Rem', 'Holo', 'Frieren'], auto_shop: true, side_shop: true, shop_auto_pick: autoShop, shop_perks: autoShop ? [] : [5, 3, 7] } },
    { id: 'p-02', name: 'Night shift', revision: 1, accounts: [{ index: 1, label: 'owl_runner', token: tok('Lw0c') }], values: { roll_command: 'ha', inactive_hours: '', min_kakera: 120 } },
    { id: 'p-03', name: 'Kakera farm', revision: 5, accounts: [{ index: 1, label: 'farm_one', token: tok('Ab12') }, { index: 2, label: 'farm_two', token: tok('') }], values: { roll_command: 'wg', auto_give_kakera: true, give_kakera_threshold: 45000 } },
    { id: 'p-04', name: 'Spare (no token)', revision: 1, accounts: [{ index: 1, label: 'not signed in', token: tok('') }], values: {} },
  ];
  // Token values the fake «stores» (made up; never in profiles.list): set ones, or a dummy ending in last4.
  const held = new WeakMap();
  let reveals = 0;
  const valueOf = (a) => (held.has(a) ? held.get(a) : a.token.set ? `fake.dev.token.for.screens.only.${a.token.last4}` : '');
  const runtime = { 'p-01': 'running', 'p-02': 'stopped', 'p-03': 'running', 'p-04': 'stopped' };
  // Per-account Run/Stop (6.2): accounts of a RUNNING profile that are stopped on their own, and
  // accounts between a tap and its effect. «Main garden» runs 2 of its 3 accounts (Alt 2 stopped).
  const off = { 'p-01': new Set([3]) };
  const busy = {};
  const offOf = (id) => (off[id] || (off[id] = new Set()));
  const busyOf = (id) => (busy[id] || (busy[id] = new Map()));
  const tokenIndexes = (p) => p.accounts.filter((a) => a.token.set).map((a) => a.index);
  // ?notokens: a fresh install after importing presets (every account without a token, all stopped).
  if (params.has('notokens')) {
    for (const p of profiles) { for (const a of p.accounts) { a.token = tok(''); a.label = 'not signed in'; } runtime[p.id] = 'stopped'; offOf(p.id).clear(); }
  }

  function accountRuntime(p, a, state) {
    const seed = (p.id.charCodeAt(3) * 7 + a.index * 13) % 60;
    const running = state === 'running' && !offOf(p.id).has(a.index);
    const moving = busyOf(p.id).get(a.index);
    const have = [84000, 31500][a.index - 1];
    const shop = have && p.values[a.index === 1 ? 'auto_shop' : 'side_shop']
      ? { text: `Shop perk 5: level 6 → 10, ${have.toLocaleString('en')} of 136,000 spheres.`, have, cost: 136000,
        ...(a.index === 2 ? { why: 'the game bot refused', again: Date.now() + (23 * 60 + 40) * 60000 } : {}) } : null;
    return {
      index: a.index,
      state: !a.token.set ? 'no_token' : moving || (running ? (a.index === 1 ? 'rolling' : 'waiting') : state === 'running' ? 'stopped' : state),
      claim: running ? (seed % 2 ? 'ready' : 'cooldown') : 'unknown',
      rolls: running ? { left: seed % 11, max: 10 } : null,
      next: running ? [
        { what: 'roll', at: NOW + (seed + 4) * 60000 },
        { what: 'claim_reset', at: NOW + (seed + 50) * 60000 },
        { what: 'daily', at: NOW + (seed + 300) * 60000 },
      ] : [],
      ...(shop ? { shop } : {}),
    };
  }

  function status() {
    const out = { state: Object.values(runtime).some((s) => s === 'running') ? 'running' : 'stopped', profiles: {} };
    for (const p of profiles) {
      const accounts = p.accounts.map((a) => accountRuntime(p, a, runtime[p.id]));
      const running = accounts.filter((a) => ['running', 'rolling', 'waiting'].includes(a.state)).length;
      out.profiles[p.id] = { state: runtime[p.id], since: NOW - 3600 * 1000, accounts, running, total: tokenIndexes(p).length };
    }
    return out;
  }

  // logs
  const RANDOM_FEATURES = FEATURES.filter((f) => f.split('.')[0] !== 'buttons');
  let recording = params.has('pressed');
  const logs = [];
  let seq = 0;
  function pushLog(ms, live) {
    const p = [profiles[0], profiles[0], profiles[2], profiles[1]][Math.floor(r() * 4)];
    const a = p.accounts[Math.floor(r() * p.accounts.length)];
    const feature = RANDOM_FEATURES[Math.floor(r() * RANDOM_FEATURES.length)];
    const roll = r();
    const level = roll > 0.97 ? 'ERROR' : roll > 0.9 ? 'WARN' : 'INFO';
    let [msg, detail] = makeMessage(feature, r);
    if (level === 'ERROR') { msg = `Discord answered 429 (rate limited) during ${feature}; retrying in 12 s`; detail = 'attempt 2 of 5'; }
    if (level === 'WARN') { msg = `No answer from Mudae within 8 s (${feature}); trying the text command`; detail = null; }
    seq += 1;
    const e = { seq, ts: stamp(ms), profile: p.name, account: a.index, level, feature, msg };
    if (detail) e.detail = detail;
    logs.push(e);
    return live ? e : null;
  }
  const initial = Math.min(Number(params.get('logs') || 1200), 200000);
  for (let i = 0; i < initial; i += 1) pushLog(NOW - (initial - i) * 3100, false);

  if (recording) {
    PRESSED.forEach((msg, i) => { seq += 1; logs.push({ seq, ts: stamp(NOW - (PRESSED.length - i) * 700), profile: profiles[0].name, account: msg.startsWith('alt') ? 2 : 1, level: 'INFO', feature: / buttons press \d+ by the bot /.test(msg) ? 'buttons.bot' : 'buttons.mine', msg }); });
  }

  const t = { onEvent: null };
  const emit = (event, data) => setTimeout(() => t.onEvent && t.onEvent(event, data), 0);
  if (!frozen && typeof setInterval === 'function') {
    setInterval(() => {
      if (!Object.values(runtime).includes('running')) return;
      const batch = [pushLog(Date.now(), true)];
      if (r() > 0.6) batch.push(pushLog(Date.now(), true));
      emit('log', { lines: batch });
    }, 1400);
  }

  const keep = { battery_ok: true, notifications_ok: true, background_ok: false, resume_after_boot: true, maker: 'Samsung',
    maker_steps: ['Settings > Apps > MudaFork > Battery: Unrestricted.', 'Settings > Battery > Background usage limits: never sleeping apps > add MudaFork.', 'Open recents, tap the app icon and choose «Keep open».'] };
  const find = (id) => profiles.find((p) => p.id === id);
  const fail = (code, message, fields) => ({ ok: false, error: { code, message, fields } });
  const publicProfile = (p) => ({ id: p.id, name: p.name, role: p.accounts.length > 1 ? 'main_with_alts' : 'main', accounts: clone(p.accounts) });
  const nameError = (name, ignoreId) => {
    const n = String(name || '').trim();
    if (!n) return 'Profile name cannot be empty.';
    if ([...n].length > 40) return 'Profile name must be at most 40 characters.';
    if (profiles.some((p) => p.id !== ignoreId && p.name.toLowerCase() === n.toLowerCase())) return `A profile named '${n}' already exists.`;
    return null;
  };

  const methods = {
    hello: () => ({ api: 1, platform: 'fake', app_version: '6.1.0-dev', engine_version: '6.1.0-dev', capabilities: Object.keys(methods) }),
    'schema.get': () => clone(schema),
    'profiles.list': () => profiles.map(publicProfile),
    'profile.get': ({ id }) => { const p = find(id); return p ? { id: p.id, name: p.name, revision: p.revision, values: clone(p.values), notes: { server_reset_minute: 'Detected: XX:44 past each hour (saved)', ...(id === 'p-01' ? { shop_perks: SHOP_LEVELS, shop: SHOP_FACTS, alt_shops: { 2: { shop_perks: { ...SHOP_LEVELS, 5: { level: 1, next: 8000, left: 216000 } }, shop: { order: SHOP_FACTS.order, stock: 9200 } } } } : {}) } } : fail('not_found', 'No such profile'); },
    'profile.save': ({ id, revision, patch, unset }) => {
      const p = find(id);
      if (!p) return fail('not_found', 'No such profile');
      if (revision !== p.revision) return fail('conflict', 'The profile changed elsewhere; reload it.');
      const errors = {};
      for (const [k, v] of Object.entries(patch || {})) {
        const f = schema.fields[k];
        if (!f && k !== 'shop_perks_off' && k !== 'max_perks_own_lists') errors[k] = 'unknown setting';
        else if (f && f.type === 'number' && (typeof v !== 'number' || !Number.isFinite(v))) errors[k] = 'must be a number';
      }
      if (Object.keys(errors).length) return fail('invalid', 'Some values are not valid.', errors);
      p.values = mergeSave(p.values, patch, unset);
      p.revision += 1;
      return { revision: p.revision, applied: runtime[id] === 'running' ? 'live' : 'stored', restart_required: [], errors: [] };
    },
    'profile.create': ({ name }) => {
      const err = nameError(name); if (err) return fail('invalid', err, { name: err });
      const p = { id: `p-${String(profiles.length + 1).padStart(2, '0')}x`, name: name.trim(), revision: 1, accounts: [{ index: 1, label: 'not signed in', token: tok('') }], values: {} };
      profiles.push(p); runtime[p.id] = 'stopped'; emit('profiles', profiles.map(publicProfile)); return publicProfile(p);
    },
    'profile.duplicate': ({ id, name }) => {
      const src = find(id); if (!src) return fail('not_found', 'No such profile');
      const err = nameError(name); if (err) return fail('invalid', err, { name: err });
      const p = { id: `p-${String(profiles.length + 1).padStart(2, '0')}d`, name: name.trim(), revision: 1, accounts: [{ index: 1, label: 'not signed in', token: tok('') }], values: clone(src.values) };
      profiles.push(p); runtime[p.id] = 'stopped'; emit('profiles', profiles.map(publicProfile)); return publicProfile(p);
    },
    'profile.rename': ({ id, name }) => {
      const p = find(id); if (!p) return fail('not_found', 'No such profile');
      const err = nameError(name, id); if (err) return fail('invalid', err, { name: err });
      p.name = name.trim(); emit('profiles', profiles.map(publicProfile)); return publicProfile(p);
    },
    'profile.delete': ({ id }) => {
      if (profiles.length <= 1) return fail('invalid', 'The last profile cannot be deleted.');
      const i = profiles.findIndex((p) => p.id === id); if (i < 0) return fail('not_found', 'No such profile');
      profiles.splice(i, 1); delete runtime[id]; emit('profiles', profiles.map(publicProfile)); return {};
    },
    'profile.action': ({ id, action, revision }) => {
      const p = find(id);
      if (!p) return fail('not_found', 'No such profile');
      if (revision !== undefined && revision !== p.revision) return fail('conflict', 'The profile changed elsewhere; reload it.');
      p.revision += 1;   // the press is counted in the stored profile
      return { queued: true, action, applied: runtime[id] === 'running' ? 'live' : 'stored', revision: p.revision };
    },
    'profile.export': ({ id }) => { const p = find(id); return p ? { name: p.name, json: JSON.stringify({ [p.name]: p.values }, null, 2) } : fail('not_found', 'No such profile'); },
    // Write-only: the token is never stored in page-visible state, only «set» and the last 4 characters.
    'secrets.set': ({ profile_id: pid, slot, index, token }) => {
      const p = find(pid); if (!p) return fail('not_found', 'No such profile');
      const value = String(token || '').trim();
      if (value.length < 20) return fail('invalid', 'That does not look like a token.', { token: 'too short' });
      let a;
      if (slot === 'main') a = p.accounts[0];
      else if (index) a = p.accounts.find((x) => x.index === index);
      if (!a) { a = { index: p.accounts.length + 1, label: 'new alt', token: tok('') }; p.accounts.push(a); }
      a.token = tok(value.slice(-4)); held.set(a, value);
      emit('profiles', profiles.map(publicProfile));
      return { index: a.index, token: clone(a.token) };
    },
    // «Account Tokens (multi-account)» + Add: all or none, in order (as mudae_core/ui_bridge.py).
    'secrets.add_alts': ({ profile_id: pid, tokens }) => {
      const p = find(pid); if (!p) return fail('not_found', 'No such profile');
      const wanted = (Array.isArray(tokens) ? tokens : []).map((x) => String(x || '').trim()).filter(Boolean);
      if (!wanted.length) return fail('invalid', 'Paste at least one token.', { tokens: 'empty' });
      if (!p.accounts[0].token.set) return fail('invalid', 'Set the account token (the main) first.', { tokens: 'no main' });
      const have = p.accounts.map((a) => valueOf(a));
      const seen = new Set();
      for (const [i, v] of wanted.entries()) {
        const label = wanted.length > 1 ? `Entry ${i + 1}` : 'That entry';
        if (v.length < 20 || /\s/.test(v)) return fail('invalid', `${label} does not look like a token.`, { tokens: 'not a token' });
        if (seen.has(v)) return fail('invalid', `${label} is pasted twice.`, { tokens: 'duplicate' });
        if (v === have[0]) return fail('invalid', `${label} is the main token of this profile.`, { tokens: 'duplicate' });
        if (have.includes(v)) return fail('invalid', `${label} is already an alt of this profile.`, { tokens: 'duplicate' });
        seen.add(v);
      }
      for (const v of wanted) { const a = { index: p.accounts.length + 1, label: 'new alt', token: tok(v.slice(-4)) }; held.set(a, v); p.accounts.push(a); }
      emit('profiles', profiles.map(publicProfile));
      return { added: wanted.length, accounts: p.accounts.length };
    },
    // The eye of the «Account token» bar: the main token only, on a user gesture.
    'secrets.reveal': ({ profile_id: pid }) => {
      const p = find(pid); if (!p) return fail('not_found', 'No such profile.');
      reveals += 1;
      return { index: 1, token: p.accounts[0].token.set ? valueOf(p.accounts[0]) : '' };
    },
    'secrets.remove': ({ profile_id: pid, index }) => {
      // as the engine: the account goes and the next one moves up (the first alt becomes the main)
      const p = find(pid); if (!p) return fail('not_found', 'No such profile');
      if (!p.accounts.some((a) => a.index === index)) return fail('not_found', 'No such account.');
      p.accounts = p.accounts.filter((a) => a.index !== index);
      p.accounts.forEach((a, i) => { a.index = i + 1; });
      if (!p.accounts.length) p.accounts = [{ index: 1, label: 'not signed in', token: tok('') }];
      emit('profiles', profiles.map(publicProfile)); return {};
    },
    'presets.export_text': ({ id } = {}) => {
      const chosen = id ? profiles.filter((p) => p.id === id) : profiles;
      if (id && !chosen.length) return fail('not_found', 'No such profile');
      const text = `${JSON.stringify(Object.fromEntries(chosen.map((p) => [p.name, clone(p.values)])), null, 2)}\n`;
      return { text, count: chosen.length, name: id ? `mudafork-preset-${chosen[0].name.replace(/[^A-Za-z0-9 _.-]+/g, '').trim() || 'profile'}.txt` : 'mudafork-presets.txt' };
    },
    'presets.export': (p) => { const r = methods['presets.export_text'](p); return r.ok === false ? r : { saved: true, count: r.count, name: r.name }; },
    'runtime.status': () => status(),
    'runtime.start': ({ ids }) => {
      const accepted = []; const skipped = [];
      for (const id of ids || []) {
        const p = find(id);
        if (!p) continue;
        if (!p.accounts.some((a) => a.token.set)) { skipped.push({ id, reason: 'no_token' }); continue; }
        if (runtime[id] === 'running' && offOf(id).size) { offOf(id).clear(); accepted.push(id); continue; }   // start the stopped ones
        if (runtime[id] === 'running') { skipped.push({ id, reason: 'already_running' }); continue; }
        offOf(id).clear(); runtime[id] = 'starting'; accepted.push(id);
        setTimeout(() => { runtime[id] = 'running'; emit('status', status()); }, frozen ? 0 : 900);
      }
      emit('status', status());
      return { accepted, skipped };
    },
    'runtime.stop': ({ ids, all }) => {
      const list = all ? Object.keys(runtime) : ids || [];
      for (const id of list) if (runtime[id] === 'running' || runtime[id] === 'starting') {
        runtime[id] = 'stopping'; offOf(id).clear();
        setTimeout(() => { runtime[id] = 'stopped'; emit('status', status()); }, frozen ? 0 : 700);
      }
      emit('status', status());
      return { accepted: list, skipped: [] };
    },
    // One account of a profile (Home's per-account button); a second tap while it moves changes nothing.
    'runtime.start_account': ({ id, index }) => {
      const p = find(id); if (!p) return fail('not_found', 'No such profile.');
      const a = p.accounts.find((x) => x.index === index); if (!a) return fail('not_found', 'No such account.');
      if (!a.token.set) return { accepted: false, reason: 'no_token', id, index };
      if (runtime[id] === 'running' && !offOf(id).has(index)) return { accepted: false, reason: 'already_running', id, index };
      if (runtime[id] !== 'running') { runtime[id] = 'running'; offOf(id).clear(); for (const i of tokenIndexes(p)) if (i !== index) offOf(id).add(i); }
      offOf(id).delete(index); busyOf(id).set(index, 'starting');
      setTimeout(() => { busyOf(id).delete(index); emit('status', status()); }, frozen ? 0 : 900);
      emit('status', status());
      return { accepted: true, id, index };
    },
    'runtime.stop_account': ({ id, index }) => {
      const p = find(id); if (!p) return fail('not_found', 'No such profile.');
      if (runtime[id] !== 'running' || offOf(id).has(index)) return { accepted: false, reason: 'not_running', id, index };
      busyOf(id).set(index, 'stopping');
      setTimeout(() => {
        busyOf(id).delete(index); offOf(id).add(index);
        if (tokenIndexes(p).every((i) => offOf(id).has(i))) { runtime[id] = 'stopped'; offOf(id).clear(); }
        emit('status', status());
      }, frozen ? 0 : 700);
      emit('status', status());
      return { accepted: true, id, index };
    },
    'logs.query': ({ after_seq: after = 0, limit = 50000 }) => {
      const out = after ? logs.filter((e) => e.seq > after) : logs.slice(-limit);
      return { lines: clone(out), last_seq: seq };
    },
    'logs.clear': () => { logs.length = 0; return {}; },
    'logs.record': ({ on } = {}) => { if (typeof on === 'boolean') recording = on; return { on: recording, running: Object.values(runtime).includes('running') }; },
    'updates.state': () => ({ app: { installed: '6.1.0-dev', phase: 'idle', auto_check: true, beta: false, last_check: NOW - 3 * 3600 * 1000 }, engine: { version: '6.1.0-dev', bundled: '6.1.0-dev', channel: 'stable' } }),
    'updates.check': () => ({ app: { phase: 'up_to_date' }, engine: { phase: 'up_to_date' } }),
    'keepalive.state': () => ({ ...keep }),
    'keepalive.open': () => ({}),
    'keepalive.set': ({ resume_after_boot: v }) => { if (typeof v === 'boolean') keep.resume_after_boot = v; return { ...keep }; },
    'updates.set': () => ({}),
    'updates.versions': () => ({ status: 'ok', releases: [{ tag: 'v6.1.0-dev', prerelease: true }, { tag: 'v6.0.3', prerelease: false }] }),
    'presets.import': () => ({ cancelled: true }),
    'secrets.import': () => ({ cancelled: true }),
  };

  t.request = async (method, p) => {
    const fn = methods[method];
    if (!fn) return fail('unknown_method', method);
    await null;
    const out = fn(p || {});
    if (out && out.ok === false) return out;
    return { ok: true, result: out };
  };
  t.__state = { profiles, logs, runtime, get reveals() { return reveals; } };
  return t;
}

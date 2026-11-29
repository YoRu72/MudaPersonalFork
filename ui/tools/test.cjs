#!/usr/bin/env node
// Small dependency-free tests for the W0 UI foundation:  node ui/tools/test.cjs
'use strict';
const fs = require('fs');
const path = require('path');
const assert = require('assert');
const { pathToFileURL } = require('url');

const UI = path.resolve(__dirname, '..');
const imp = (p) => import(pathToFileURL(path.join(UI, p)).href);
const results = [];
async function test(name, fn) {
  try { await fn(); results.push(['ok', name]); } catch (e) { results.push(['FAIL', name, e && e.stack ? e.stack.split('\n').slice(0, 3).join('\n    ') : String(e)]); }
}
function walk(dir, exts, out = []) {
  for (const e of fs.readdirSync(dir, { withFileTypes: true })) {
    const p = path.join(dir, e.name);
    if (e.isDirectory()) { if (e.name !== 'node_modules') walk(p, exts, out); } else if (exts.includes(path.extname(e.name))) out.push(p);
  }
  return out;
}
const rel = (p) => path.relative(UI, p);

(async () => {
  const schemaMod = await imp('shared/model/schema.js');
  const { Draft, mergeSave } = await imp('shared/model/draft.js');
  const fixture = (await imp('shared/fixture.schema.js')).default;
  const { createFakeTransport } = await imp('shared/bridge.fake.js');
  const { STRINGS } = await imp('shared/strings.js');
  const logsMod = await imp('shared/model/logs.js');
  const schema = schemaMod.normalizeSchema(fixture);
  const F = schema.fields;
  const vis = (key, values) => schemaMod.isVisible(key, { ...Object.fromEntries(Object.values(F).map((f) => [f.key, f.default])), ...values }, F);

  await test('visible_when: one condition on a switch', () => {
    assert.strictEqual(vis('give_kakera_threshold', { auto_give_kakera: false }), false);
    assert.strictEqual(vis('give_kakera_threshold', { auto_give_kakera: true }), true);
  });
  await test('visible_when: list of conditions (all must hold) + choice value', () => {
    const on = { auto_give_harem: true };
    assert.strictEqual(vis('harem_give_pages', { ...on, harem_give_trigger: 'pages' }), true);
    assert.strictEqual(vis('harem_give_characters', { ...on, harem_give_trigger: 'pages' }), false);
    assert.strictEqual(vis('harem_give_characters', { ...on, harem_give_trigger: 'characters' }), true);
    assert.strictEqual(vis('harem_give_pages', { auto_give_harem: false, harem_give_trigger: 'pages' }), false);
  });
  await test('visible_when: «equals» list means any of', () => {
    assert.strictEqual(vis('loot_min_cooldown', { loot_mode: 'off' }), false);
    assert.strictEqual(vis('loot_min_cooldown', { loot_mode: 'kl' }), true);
    assert.strictEqual(vis('loot_min_cooldown', { loot_mode: 'scrap' }), true);
    assert.strictEqual(vis('kl_amount', { loot_mode: 'scrap' }), false);
  });
  await test('visible_when: transitive (a field under a hidden controller is hidden)', () => {
    const fields = {
      a: { key: 'a', default: false },
      b: { key: 'b', default: 'x', visible_when: { field: 'a', equals: true } },
      c: { key: 'c', default: 1, visible_when: { field: 'b', equals: 'x' } },
    };
    assert.strictEqual(schemaMod.isVisible('c', { a: false, b: 'x' }, fields), false);
    assert.strictEqual(schemaMod.isVisible('c', { a: true, b: 'x' }, fields), true);
  });
  await test('visible_when: every condition names a real field', () => {
    for (const f of Object.values(F)) for (const c of schemaMod.conditionsOf(f)) assert.ok(F[c.field], `${f.key} -> ${c.field}`);
  });
  await test('schema: token keys never reach the page schema; choices keep schema order', () => {
    for (const k of ['token', 'tokens', 'additional_tokens', 'profile_id']) assert.ok(!(k in F), k);
    assert.deepStrictEqual(F.loot_mode.choiceOrder, ['off', 'kl', 'scrap']);
  });
  await test('validation: numbers, min, JSON', () => {
    const n = { kind: 'number', min: 0 };
    assert.deepStrictEqual(schemaMod.parseInput(n, '12'), { ok: true, value: 12 });
    assert.strictEqual(schemaMod.parseInput(n, '-1').error, 'validation.min');
    assert.strictEqual(schemaMod.parseInput(n, '1e3').error, 'validation.number');
    assert.strictEqual(schemaMod.parseInput(n, '').error, 'validation.required');
    assert.strictEqual(schemaMod.parseInput({ kind: 'json', default: {} }, '{x').error, 'validation.json');
  });

  await test('save-merge: the patch holds only edited keys; never-opened sections keep their values', async () => {
    const t = createFakeTransport(new URLSearchParams('frozen=1'));
    const call = async (m, p) => { const r = await t.request(m, p); if (!r.ok) throw new Error(JSON.stringify(r.error)); return r.result; };
    const before = await call('profile.get', { id: 'p-01' });
    const d = new Draft(before, F);
    d.set('min_kakera', 250);
    d.set('snipe_mode', true); // equal to stored -> not in the patch
    const req = d.saveRequest();
    assert.deepStrictEqual(Object.keys(req.patch), ['min_kakera']);
    const res = await call('profile.save', req);
    const after = await call('profile.get', { id: 'p-01' });
    for (const [k, v] of Object.entries(before.values)) if (k !== 'min_kakera') assert.deepStrictEqual(after.values[k], v, k);
    assert.strictEqual(after.values.min_kakera, 250);
    assert.strictEqual(res.revision, before.revision + 1);
    // a stale revision is refused, not merged blindly
    const stale = await t.request('profile.save', { id: 'p-01', revision: before.revision, patch: { min_kakera: 1 } });
    assert.strictEqual(stale.ok, false); assert.strictEqual(stale.error.code, 'conflict');
    assert.deepStrictEqual(mergeSave({ a: 1, b: 2 }, { b: 3 }, ['a']), { b: 3 });
  });
  await test('tokens are write-only: secrets.set answers set/last4 only; no method returns a token', async () => {
    const t = createFakeTransport(new URLSearchParams('frozen=1'));
    const secret = 'AAAAAAAAAAAAAAAAAAAAAAAA.BBBBBB.CCCCCCCCCCCCCCCCCCCCCCCCCCC_wxyz';
    const r = await t.request('secrets.set', { profile_id: 'p-02', slot: 'main', token: secret });
    assert.deepStrictEqual(r.result.token, { set: true, last4: 'wxyz' });
    for (const m of ['profiles.list', 'profile.get', 'runtime.status', 'profile.export']) {
      const out = await t.request(m, { id: 'p-02' });
      assert.ok(!JSON.stringify(out).includes(secret.slice(0, 20)), m);
    }
    assert.ok(!(await t.request('secrets.get', {})).ok, 'secrets.get must not exist');
  });
  await test('logs: old line shape parses; TXT keeps « | » columns plus the feature', () => {
    const e = logsMod.parseOldLine('2026-11-28 10:00:00 | Main garden #2 | CLAIM | Claimed Rem', 1);
    assert.strictEqual(e.profile, 'Main garden'); assert.strictEqual(e.account, 2); assert.strictEqual(e.feature, 'claim');
    assert.strictEqual(logsMod.toTxtLine(e), '2026-11-28 10:00:00 | Main garden #2 | INFO | claim | Claimed Rem');
    assert.ok(logsMod.matches(e, { feature: 'claim', account: 2 }));
    assert.ok(!logsMod.matches(e, { level: 'ERROR' }));
  });

  await test('logs 6.1: the engine line (LEVEL | feature) parses; feature ids match mudae_core/logs.py', () => {
    const e = logsMod.parseOldLine('2026-11-28 10:00:00 | Main garden #3 | WARN | give.kakera | Give all kakera: not given', 4);
    assert.deepStrictEqual([e.profile, e.account, e.level, e.feature, e.msg], ['Main garden', 3, 'WARN', 'give.kakera', 'Give all kakera: not given']);
    assert.strictEqual(logsMod.toTxtLine(e), '2026-11-28 10:00:00 | Main garden #3 | WARN | give.kakera | Give all kakera: not given');
    const py = fs.readFileSync(path.join(UI, '..', 'mudae_core', 'logs.py'), 'utf8');
    const block = /FEATURES = \(([\s\S]*?)\)\n/.exec(py)[1];
    const ids = [...block.matchAll(/"([a-z0-9_.]+)"/g)].map((m) => m[1]);
    assert.deepStrictEqual(logsMod.FEATURES, ids);
  });
  await test('android host: real bridge first, Back/insets events handled, fake bridge never packed', () => {
    const appJs = fs.readFileSync(path.join(UI, 'android', 'app.js'), 'utf8');
    for (const needle of ["bridge.on('back'", "bridge.on('insets'", "'app.exit'"]) assert.ok(appJs.includes(needle), needle);
    const gradle = fs.readFileSync(path.join(UI, '..', 'android', 'app', 'build.gradle.kts'), 'utf8');
    assert.ok(gradle.includes('include("shared/**", "android/**")'), 'only shared + android are packed');
    assert.ok(gradle.includes('exclude("shared/bridge.fake.js", "shared/fixture.schema.js")'), 'no fake data on a phone');
  });

  await test('android insets: safe fallback before the host answers; host sizes replace it; bad values ignored', async () => {
    const { createInsets, FALLBACK } = await imp('android/insets.js');
    const props = {};
    const style = { setProperty: (k, v) => { props[k] = v; } };
    const none = createInsets(style, { host: false });
    assert.strictEqual(none.source, 'none'); assert.deepStrictEqual(props, {});
    const ins = createInsets(style, { host: true });
    assert.strictEqual(ins.source, 'fallback');
    assert.ok(props['--inset-top'].includes(`${FALLBACK.top}px`) && props['--inset-top'].includes('env(safe-area-inset-top'));
    assert.ok(props['--inset-bottom'].includes(`${FALLBACK.bottom}px`));
    assert.strictEqual(ins.apply(null), false); assert.strictEqual(ins.apply({ top: NaN, bottom: -1 }), false);
    assert.strictEqual(ins.source, 'fallback');
    assert.strictEqual(ins.apply({ top: 24.5, bottom: 0, left: 0, right: 0 }), true);
    assert.deepStrictEqual([props['--inset-top'], props['--inset-bottom'], ins.source], ['24.5px', '0px', 'host']);
  });
  await test('bridge: an insets event sent before the page subscribes is replayed; moments (back) are not', async () => {
    const { Client } = await imp('shared/bridge.js');
    const transport = { onEvent: null, request: async () => ({ ok: true, result: {} }) };
    const bridge = new Client(transport);
    transport.onEvent('insets', { top: 10, bottom: 20 });   // early: the host answered hello first
    transport.onEvent('insets', { top: 24, bottom: 48 });   // a change before anyone listens
    transport.onEvent('back', {});
    const got = []; const backs = [];
    bridge.on('insets', (i) => got.push(i));
    bridge.on('back', () => backs.push(1));
    assert.deepStrictEqual(got, [{ top: 24, bottom: 48 }], 'only the latest early value, once');
    assert.deepStrictEqual(backs, [], 'a Back press is never replayed');
    transport.onEvent('insets', { top: 30, bottom: 0 });     // late: after subscribing
    assert.deepStrictEqual(got.at(-1), { top: 30, bottom: 0 }); assert.strictEqual(got.length, 2);
    const later = []; bridge.on('insets', (i) => later.push(i));
    assert.deepStrictEqual(later, [{ top: 30, bottom: 0 }]);
  });
  await test('android host: page asks for the bars itself and reports its layout; host answers hello before insets', () => {
    const appJs = fs.readFileSync(path.join(UI, 'android', 'app.js'), 'utf8');
    for (const needle of ["'app.insets'", "'app.layout'", 'createInsets(']) assert.ok(appJs.includes(needle), needle);
    const kt = fs.readFileSync(path.join(UI, '..', 'android', 'app', 'src', 'main', 'java', 'com', 'mudaremote', 'android', 'WebUiActivity.kt'), 'utf8');
    assert.ok(/forwardToPython\(id, method, params\) \{ postEvent\("insets", insets\) \}/.test(kt), 'insets follow the hello answer');
    for (const m of ['"app.insets"', '"app.layout"']) assert.ok(kt.includes(m), m);
    const css = fs.readFileSync(path.join(UI, 'android', 'app.css'), 'utf8');
    assert.ok(/\.filter-chips \{[^}]*flex-wrap: wrap/.test(css), 'the log filter chips wrap instead of clipping');
  });

  const jsFiles = walk(UI, ['.js']).filter((p) => !p.includes(`${path.sep}tools${path.sep}`));
  const allSource = walk(UI, ['.js', '.html', '.css']).filter((p) => !p.includes(`${path.sep}tools${path.sep}`));
  await test('strings table complete: every t(\'key\') used exists in every language', () => {
    const used = new Set();
    for (const f of jsFiles) for (const m of fs.readFileSync(f, 'utf8').matchAll(/\bt\(\s*'([a-zA-Z0-9_.]+)'/g)) used.add(m[1]);
    const missing = [];
    for (const [lang, table] of Object.entries(STRINGS)) for (const k of used) if (!(k in table)) missing.push(`${lang}:${k}`);
    assert.deepStrictEqual(missing, []);
    const base = Object.keys(STRINGS.en).sort();
    for (const [lang, table] of Object.entries(STRINGS)) assert.deepStrictEqual(Object.keys(table).sort(), base, `${lang} has the same keys as en`);
    assert.ok(used.size > 100, `only ${used.size} keys found`);
    for (const f of logsMod.FEATURES) assert.ok(`feature.${f}` in STRINGS.en, `feature.${f}`);
  });
  await test('no innerHTML / outerHTML / insertAdjacentHTML / document.write anywhere in ui/', () => {
    const bad = [];
    for (const f of allSource) if (/\binnerHTML\b|\bouterHTML\b|insertAdjacentHTML|document\.write/.test(fs.readFileSync(f, 'utf8'))) bad.push(rel(f));
    assert.deepStrictEqual(bad, []);
  });
  await test('RTL-safe CSS: logical properties only', () => {
    const bad = [];
    const re = /(^|[\s;{])(margin|padding|border)-(left|right)\b|(^|[\s;{])(left|right)\s*:|text-align\s*:\s*(left|right)|float\s*:\s*(left|right)/m;
    for (const f of walk(UI, ['.css'])) fs.readFileSync(f, 'utf8').split('\n').forEach((l, i) => { if (re.test(l)) bad.push(`${rel(f)}:${i + 1}`); });
    assert.deepStrictEqual(bad, []);
  });
  await test('no native selects or checkboxes; no remote URLs; CSP on every page', () => {
    const bad = [];
    for (const f of allSource) {
      const s = fs.readFileSync(f, 'utf8');
      if (/<select|'select'|type:\s*'checkbox'|type="checkbox"/.test(s)) bad.push(`${rel(f)}: native control`);
      if (/(src|href)=["']https?:|import\s.*https?:|url\(\s*["']?https?:/.test(s)) bad.push(`${rel(f)}: remote URL`);
    }
    for (const f of walk(UI, ['.html'])) if (!/Content-Security-Policy" content="default-src 'self'/.test(fs.readFileSync(f, 'utf8'))) bad.push(`${rel(f)}: no CSP`);
    assert.deepStrictEqual(bad, []);
  });
  await test('no yellow / amber / orange in the colour tokens', () => {
    const css = fs.readFileSync(path.join(UI, 'shared', 'tokens.css'), 'utf8');
    const bad = [];
    for (const m of css.matchAll(/#([0-9a-f]{6})\b/gi)) {
      const [r, g, b] = [0, 2, 4].map((i) => parseInt(m[1].slice(i, i + 2), 16) / 255);
      const max = Math.max(r, g, b), min = Math.min(r, g, b), d = max - min;
      if (d < 0.12) continue; // greys
      let hue = max === r ? ((g - b) / d) % 6 : max === g ? (b - r) / d + 2 : (r - g) / d + 4;
      hue = (hue * 60 + 360) % 360;
      if (hue >= 20 && hue <= 70) bad.push(`#${m[1]} hue ${hue.toFixed(0)}`);
    }
    assert.deepStrictEqual(bad, []);
  });
  await test('fixture has no long digit runs (ids) and no token-like strings', () => {
    const s = fs.readFileSync(path.join(UI, 'shared', 'fixture.schema.js'), 'utf8');
    assert.ok(!/\d{15,}/.test(s));
    assert.ok(!/[A-Za-z0-9_-]{18,}\.[A-Za-z0-9_-]{4,}\.[A-Za-z0-9_-]{20,}/.test(s));
  });

  // ---------------------------------------------------------------- 6.1.1: token rows, parity, presets TXT
  // A tiny DOM, enough for dom.js (h/icon) and the token group; no innerHTML path exists to fake.
  function installFakeDom() {
    class FakeNode { remove() { if (this.parent) { this.parent.children = this.parent.children.filter((c) => c !== this); this.parent = null; } } }
    class FakeText extends FakeNode { constructor(s) { super(); this.data = String(s); } get textContent() { return this.data; } }
    class FakeEl extends FakeNode {
      constructor(tag) {
        super(); this.tagName = tag.toUpperCase(); this.children = []; this.attrs = {}; this.listeners = {}; this.dataset = {}; this.className = '';
        const props = {}; this.style = { props, setProperty: (k, v) => { props[k] = v; } };
      }
      get firstChild() { return this.children[0] || null; }
      get textContent() { return this.children.map((c) => c.textContent).join(''); }
      set textContent(v) { this.children = []; if (v !== '') this.append(new FakeText(v)); }
      append(...nodes) { for (const n of nodes) { const c = n instanceof FakeNode ? n : new FakeText(n); c.remove(); c.parent = this; this.children.push(c); } }
      setAttribute(k, v) { this.attrs[k] = String(v); }
      getAttribute(k) { return k in this.attrs ? this.attrs[k] : null; }
      addEventListener(ev, fn) { (this.listeners[ev] ||= []).push(fn); }
      async click() { for (const fn of this.listeners.click || []) await fn({ target: this }); }
      all() { return this.children.flatMap((c) => (c instanceof FakeEl ? [c, ...c.all()] : [])); }
      byClass(cls) { return this.all().filter((e) => String(e.className).split(' ').includes(cls)); }
      dump() { return JSON.stringify({ t: this.tagName, a: this.attrs, d: this.dataset, s: this.style.props, x: this.children.map((c) => (c instanceof FakeEl ? c.dump() : c.data)), v: this.value }); }
    }
    globalThis.Node = FakeNode;
    globalThis.HTMLElement = FakeEl;
    globalThis.document = { createElement: (tag) => new FakeEl(tag), createElementNS: (_ns, tag) => new FakeEl(tag), createTextNode: (s) => new FakeText(s) };
    return { FakeEl };
  }
  installFakeDom();
  const tokenMod = await imp('shared/token-rows.js');
  const SECRET = 'AAAAAAAAAAAAAAAAAAAAAAAA.BBBBBB.CCCCCCCCCCCCCCCCCCCCCCCCCCC_t0k9';

  /** A fake bridge client that records every call (method + params as sent). */
  function recordingBridge(params = 'frozen=1') {
    const tr = createFakeTransport(new URLSearchParams(params));
    const calls = [];
    return {
      calls, tr,
      has: () => true,
      async call(m, p = {}) { calls.push({ m, p: JSON.parse(JSON.stringify(p)) }); const r = await tr.request(m, p); if (!r.ok) throw new Error(r.error.message); return r.result; },
    };
  }

  await test('token rows: each account shows only its state (Set ••••last4 / Not set), main first then alts', async () => {
    const b = recordingBridge();
    const list = await b.call('profiles.list');
    const rows = tokenMod.accountRows(list.find((p) => p.id === 'p-03'));
    assert.deepStrictEqual(rows.map((r) => [r.index, r.slot, r.name, r.set, r.state]), [[1, 'main', 'Main', true, 'Set'], [2, 'alt', 'Alt 1', false, 'Not set']]);
    assert.ok(rows[0].masked.includes('Ab12') && rows[0].masked.startsWith('••••'));
    assert.strictEqual(rows[1].masked, '');
    const spare = tokenMod.accountRows(list.find((p) => p.id === 'p-04'));
    assert.strictEqual(spare[0].canRemove, false, 'nothing to remove on an empty main');
  });

  await test('token row actions: set/replace/add/remove call secrets.* with the right profile, slot and index; state syncs', async () => {
    const b = recordingBridge();
    const notes = []; let refreshed = 0;
    const logged = [];
    const orig = { log: console.log, warn: console.warn, error: console.error, info: console.info };
    for (const k of Object.keys(orig)) console[k] = (...a) => { logged.push(a.map(String).join(' ')); };
    try {
      const actions = tokenMod.tokenActions({ bridge: b, notify: (m) => notes.push(m), refresh: async () => { refreshed += 1; }, ask: async () => SECRET, confirm: async () => true });
      let list = await b.call('profiles.list');
      let p = list.find((x) => x.id === 'p-04');
      const group = tokenMod.tokenGroup(p, actions, { id: 'account-token' });
      assert.strictEqual(group.byClass('token-row').length, 1);
      assert.ok(group.textContent.includes('Account token') && group.textContent.includes('Not set'));
      await group.byClass('token-set')[0].click();                       // Set the main
      assert.deepStrictEqual(b.calls.at(-1), { m: 'secrets.set', p: { profile_id: 'p-04', slot: 'main', index: 1, token: SECRET } });
      list = await b.call('profiles.list'); p = list.find((x) => x.id === 'p-04');
      assert.deepStrictEqual(p.accounts[0].token, { set: true, last4: 't0k9' }, 'state after the change');
      const again = tokenMod.tokenGroup(p, actions, {});
      assert.ok(again.textContent.includes('Replace') && again.textContent.includes('Set'));
      await again.byClass('token-add')[0].click();                       // add an alt
      assert.deepStrictEqual(b.calls.at(-1), { m: 'secrets.set', p: { profile_id: 'p-04', slot: 'alt', token: SECRET } });
      list = await b.call('profiles.list'); p = list.find((x) => x.id === 'p-04');
      assert.strictEqual(p.accounts.length, 2);
      const third = tokenMod.tokenGroup(p, actions, {});
      await third.byClass('token-set')[1].click();                       // replace the alt
      assert.deepStrictEqual(b.calls.at(-1).p, { profile_id: 'p-04', slot: 'alt', index: 2, token: SECRET });
      await third.byClass('token-remove')[1].click();                    // remove the alt
      assert.deepStrictEqual(b.calls.at(-1), { m: 'secrets.remove', p: { profile_id: 'p-04', index: 2 } });
      list = await b.call('profiles.list'); p = list.find((x) => x.id === 'p-04');
      assert.strictEqual(p.accounts.length, 1);
      assert.ok(refreshed >= 4, 'every change refreshes the shared profile list');
      // the token text is never in the DOM, a notice or a log line
      for (const el of [group, again, third, tokenMod.tokenGroup(p, actions, {})]) assert.ok(!el.dump().includes(SECRET.slice(0, 20)), 'DOM');
      assert.ok(!notes.join('\n').includes(SECRET.slice(0, 20)), 'notices');
      assert.ok(!logged.join('\n').includes(SECRET.slice(0, 20)), 'log lines');
      // cancelling the sheet sends nothing
      const n = b.calls.length;
      const cancel = tokenMod.tokenActions({ bridge: b, ask: async () => null, confirm: async () => false });
      await cancel.set(p, p.accounts[0]); await cancel.remove(p, p.accounts[0]);
      assert.strictEqual(b.calls.length, n);
    } finally { Object.assign(console, orig); }
  });

  await test('token row is wired into each profile settings page (android, pc), Home links its «No token» chip there; one implementation', () => {
    const src = (p) => fs.readFileSync(path.join(UI, p), 'utf8');
    for (const p of ['android/pages/settings.js', 'pc/pages/settings.js']) assert.ok(/tokenGroup\(/.test(src(p)) && /tokenActions\(/.test(src(p)), p);
    for (const p of ['android/pages/home.js', 'android/pages/more.js', 'pc/pages/profiles.js']) {
      assert.ok(src(p).includes('tokenActions('), `${p} uses the shared token actions`);
      assert.ok(!src(p).includes("'secrets.set'"), `${p} has no second secrets.set implementation`);
    }
    assert.ok(/openTokenRow\(p\)/.test(src('android/pages/home.js')) && src('android/pages/home.js').includes('focusTokens = true'), 'No token chip -> settings token row');
    assert.ok(src('android/pages/settings.js').includes("id: 'account-token'"));
  });

  await test('parity: every schema field is reachable in a settings section and has a real control', () => {
    const inSections = new Set(schema.sections.flatMap((s) => s.keys));
    const missing = Object.keys(F).filter((k) => !inSections.has(k));
    assert.deepStrictEqual(missing, [], 'fields in no section');
    for (const f of Object.values(F)) assert.ok(['switch', 'choice', 'profile', 'number', 'text', 'list', 'json', 'action'].includes(f.kind), `${f.key}: ${f.kind}`);
    // every field of the generator except the token keys (fixture = generator output)
    const rawKeys = Object.keys(fixture.fields).filter((k) => !schemaMod.SECRET_KEYS.has(k));
    assert.deepStrictEqual(rawKeys.filter((k) => !F[k]), []);
    // the «now» actions of the classic screen are buttons
    for (const k of ['fast_setup_round', 'give_kakera_now_round', 'give_spheres_now_round', 'perk10_now_round']) assert.strictEqual(F[k].kind, 'action', k);
    for (const title of ['Connection', 'Main & alts', 'Rolling', 'Claiming', 'Character Sniping', 'Kakera Reactions', 'Kakera Loot', 'Wishlist and Farming', 'Spheres and Emoji', 'Timing and Humanization', 'Advanced']) {
      assert.ok(schema.sections.some((s) => s.title === title), `section ${title}`);
    }
    // the separate-profile fields of the classic «Main & alts» group are there too
    for (const k of ['account_role', 'main_profile_id', 'side_order']) assert.ok(F[k] && F[k].section === 'Main & alts', k);
  });

  await test('parity: the classic screen\'s cards and buttons each have a place in the 6.1 interface', () => {
    const src = (p) => fs.readFileSync(path.join(UI, p), 'utf8');
    const android = ['android/app.js', 'android/pages/home.js', 'android/pages/settings.js', 'android/pages/more.js', 'android/pages/logs.js'].map(src).join('\n');
    const CHECKLIST = {
      'Account token (main) and Account Tokens (alts): set, replace, remove, add': ["tokenGroup(", "'secrets.remove'", 'add: (p)'],
      'Import secrets file': ["'secrets.import'"],
      'Profiles: New, Duplicate, Rename, Export, Delete, Import': ["'profile.create'", "'profile.duplicate'", "'profile.rename'", "'profile.export'", "'profile.delete'", "'presets.import'"],
      'Save presets as a .txt file': ["'presets.export'"],
      'Run / Stop per profile, Start all / Stop all': ["'runtime.start'", "'runtime.stop'", 'dash.startAll', 'dash.stopAll'],
      'Search settings and the section list': ['searchFields(', 'sec-list'],
      'Keep running': ['keepRunningPage', "'keepalive.open'"],
      'Engine and app updates': ['updatesPage', "'updates.check'", "'updates.versions'", "'updates.restore'"],
      'Log viewer and TXT export': ['logsPage', "'logs.export'"],
      'Classic screen still reachable': ["'app.classic'"],
    };
    const absent = [];
    const tokenSrc = src('shared/token-rows.js');
    for (const [card, needles] of Object.entries(CHECKLIST)) for (const n of needles) if (!android.includes(n) && !tokenSrc.includes(n)) absent.push(`${card}: ${n}`);
    assert.deepStrictEqual(absent, []);
    for (const route of ['settings', 'logs', 'more', "profiles: profilesPage", "keep: keepRunningPage", "updates: updatesPage", "io: ioPage"]) assert.ok(src('android/app.js').includes(route), route);
  });

  await test('presets TXT: one profile or all, .txt name, no token in the text, and it reads back as presets', async () => {
    const b = recordingBridge();
    await b.call('secrets.set', { profile_id: 'p-02', slot: 'main', token: SECRET });
    const one = await b.call('presets.export_text', { id: 'p-02' });
    assert.ok(one.name.endsWith('.txt') && one.count === 1, one.name);
    assert.ok(!one.text.includes(SECRET.slice(0, 20)) && !/"tokens?"\s*:/.test(one.text));
    assert.deepStrictEqual(Object.keys(JSON.parse(one.text)), ['Night shift']);
    const all = await b.call('presets.export_text', {});
    assert.strictEqual(all.name, 'mudafork-presets.txt'); assert.strictEqual(Object.keys(JSON.parse(all.text)).length, all.count);
    const saved = await b.call('presets.export', { id: 'p-02' });
    assert.deepStrictEqual([saved.saved, saved.name], [true, one.name]);
  });

  await test('layout check: counts overflowing boxes, ignores ellipsis / scroll boxes / hidden', async () => {
    const { countOverflow, clipsOnPurpose } = await imp('android/layout-check.js');
    assert.ok(clipsOnPurpose({ textOverflow: 'ellipsis' }) && clipsOnPurpose({ overflowX: 'auto' }) && !clipsOnPurpose({ textOverflow: 'clip', overflowX: 'visible' }));
    const mk = (props) => Object.assign(new HTMLElement('div'), { closest: () => null, getBoundingClientRect: () => props.rect, scrollWidth: props.sw, clientWidth: props.cw, _cs: props.cs || {} });
    const els = [
      mk({ rect: { left: 0, right: 100, width: 100, height: 20 }, sw: 140, cw: 100 }),            // label wider than its button
      mk({ rect: { left: 0, right: 100, width: 100, height: 20 }, sw: 140, cw: 100, cs: { textOverflow: 'ellipsis' } }),
      mk({ rect: { left: -20, right: 80, width: 100, height: 20 }, sw: 100, cw: 100 }),           // icon past the left edge
      mk({ rect: { left: 0, right: 0, width: 0, height: 0 }, sw: 0, cw: 0 }),                      // display: none
      mk({ rect: { left: 10, right: 350, width: 340, height: 20 }, sw: 340, cw: 340 }),
    ];
    const root = { querySelectorAll: () => els };
    const win = { innerWidth: 360, HTMLElement, getComputedStyle: (el) => ({ visibility: 'visible', ...el._cs }) };
    assert.strictEqual(countOverflow(root, win).count, 2);
  });

  await test('android CSS: buttons wrap or stack instead of overflowing; title clear of the bar; scroll ends past the tab bar', () => {
    const css = fs.readFileSync(path.join(UI, 'android', 'app.css'), 'utf8');
    const block = (sel) => (css.match(new RegExp(`(^|\\n)${sel.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')} \\{([^}]*)\\}`)) || [])[2] || '';
    assert.ok(/white-space: normal/.test(block('.btn')) && !/white-space: nowrap/.test(block('.btn')), '.btn label wraps');
    assert.ok(/flex-wrap: wrap/.test(block('.btn-row')), '.btn-row wraps');
    assert.ok(/min-inline-size: fit-content/.test(block('.btn-row > .btn')), 'a button is never narrower than its one-line label (up to the row)');
    assert.ok(/inset-top[^;]*\+ var\(--sp-2\)/.test(block('.appbar')), 'title spacing under the status bar');
    assert.ok(/80px \+ var\(--inset-bottom[^)]*\)\) \+ var\(--sp-6\)/.test(block('.page:not(.flush)::after')), 'bottom room = tab bar + inset + gap');
    assert.ok(!/style: \{ 'inline-size': '1\d\dpx'/.test(fs.readFileSync(path.join(UI, 'android', 'pages', 'more.js'), 'utf8')), 'no fixed button widths');
    const tokens = fs.readFileSync(path.join(UI, 'shared', 'tokens.css'), 'utf8');
    assert.ok(!/--type-[a-z-]+: [^;]*\d+px\/\d+px/.test(tokens), 'line heights scale with the text');
  });

  let failed = 0;
  for (const [status, name, err] of results) { console.log(`${status.padEnd(4)} ${name}`); if (err) { failed += 1; console.log(`    ${err}`); } }
  console.log(`\n${results.length - failed} passed, ${failed} failed`);
  process.exit(failed ? 1 : 0);
})();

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

  let failed = 0;
  for (const [status, name, err] of results) { console.log(`${status.padEnd(4)} ${name}`); if (err) { failed += 1; console.log(`    ${err}`); } }
  console.log(`\n${results.length - failed} passed, ${failed} failed`);
  process.exit(failed ? 1 : 0);
})();

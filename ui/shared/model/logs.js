// Log entries: the 6.1 record {seq, ts, profile, account, level, feature, msg, detail?},
// the old one-line shape «YYYY-MM-DD HH:MM:SS | profile | KIND | message», filters and TXT export.

export const LEVELS = ['INFO', 'WARN', 'ERROR', 'DEBUG'];
export const OLD_KINDS = ['ROLL', 'CLAIM', 'KAKERA', 'GIVE', 'PERK', 'SIDE', 'SETUP', 'SPHERE', 'STATUS', 'SYSTEM', 'WARN', 'ERROR'];
export const FEATURES = [
  'roll', 'claim', 'snipe.character', 'snipe.series', 'kakera.react', 'kakera.loot', 'give.kakera', 'give.spheres',
  'give.harem', 'perk10', 'fast_setup', 'sphere.oh', 'sphere.oc', 'sphere.oq', 'sphere.ot', 'divorce', 'status',
  'runtime', 'updater', 'keepalive',
];

const KIND_TO_FEATURE = {
  ROLL: 'roll', CLAIM: 'claim', KAKERA: 'kakera.react', GIVE: 'give.kakera', PERK: 'perk10', SIDE: 'claim',
  SETUP: 'fast_setup', SPHERE: 'sphere.oh', STATUS: 'status', SYSTEM: 'runtime', WARN: 'runtime', ERROR: 'runtime',
};

const LINE_RE = /^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}) \| (.*?) \| ([A-Z]+) \| (.*)$/;

/** An old-shape line -> record (profile «Name #2» -> account 2). Returns null if it is not in the shape. */
export function parseOldLine(line, seq = 0) {
  const m = LINE_RE.exec(line);
  if (!m) return null;
  const [, ts, who, kind, msg] = m;
  const am = /^(.*?) #(\d+)$/.exec(who);
  return {
    seq, ts, profile: am ? am[1] : who, account: am ? Number(am[2]) : 1,
    level: kind === 'ERROR' ? 'ERROR' : kind === 'WARN' ? 'WARN' : 'INFO',
    feature: KIND_TO_FEATURE[kind] || 'runtime', msg,
  };
}

export function matches(entry, f = {}) {
  if (f.profile && entry.profile !== f.profile) return false;
  if (f.account && entry.account !== Number(f.account)) return false;
  if (f.feature && !(entry.feature === f.feature || entry.feature.startsWith(f.feature + '.'))) return false;
  if (f.level && entry.level !== f.level) return false;
  if (f.search) {
    const q = f.search.toLowerCase();
    if (!entry.msg.toLowerCase().includes(q) && !(entry.detail || '').toLowerCase().includes(q)) return false;
  }
  return true;
}

export function accountName(entry) { return entry.account > 1 ? `${entry.profile} #${entry.account}` : entry.profile; }

/** One TXT line: the old 4 columns with the feature inserted, so « | » splitting still works. */
export function toTxtLine(e) {
  const detail = e.detail ? ` — ${String(e.detail).replace(/\s*\n\s*/g, ' / ')}` : '';
  return `${e.ts} | ${accountName(e)} | ${e.level} | ${e.feature} | ${e.msg}${detail}`;
}

export function toTxt(entries) { return entries.map(toTxtLine).join('\n') + (entries.length ? '\n' : ''); }

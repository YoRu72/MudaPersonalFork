// A profile draft: stored values + the user's pending patch. Save sends ONLY the patch;
// the engine merges it into what it stored, so sections that were never opened keep their values.

// Stored beside a setting and set, undone and saved with it; it is no setting of its own, so it is not counted.
const BESIDE = { shop_perks: 'shop_perks_off', max_perks_list: 'max_perks_own_lists' };
const COMPANIONS = new Map(Object.entries(BESIDE).map(([key, beside]) => [beside, key]));

export class Draft {
  constructor(profile, fields) {
    this.id = profile.id;
    this.revision = profile.revision;
    this.stored = { ...(profile.values || {}) };
    this.fields = fields;
    this.patch = {};
    this.listeners = new Set();
  }

  /** Effective value: patch, else stored, else the schema default. */
  get(key) {
    if (Object.prototype.hasOwnProperty.call(this.patch, key)) return this.patch[key];
    if (Object.prototype.hasOwnProperty.call(this.stored, key)) return this.stored[key];
    const f = this.fields[key];
    return f ? clone(f.default) : undefined;
  }

  /** Every effective value (used for visible_when). */
  values() {
    const out = {};
    for (const key of Object.keys(this.fields)) out[key] = this.get(key);
    return Object.assign(out, this.stored, this.patch);
  }

  put(key, value) {
    const base = Object.prototype.hasOwnProperty.call(this.stored, key) ? this.stored[key] : COMPANIONS.has(key) ? [] : (this.fields[key] || {}).default;
    if (same(base, value)) delete this.patch[key];
    else this.patch[key] = clone(value);
  }

  /** Without «beside», what the player left out of the shop is emptied and the commands they added stay. */
  set(key, value, beside = key === 'shop_perks' ? [] : this.get(BESIDE[key]) || []) {
    this.put(key, value);
    if (BESIDE[key]) this.put(BESIDE[key], beside);
    this.emit(key);
  }

  /** The user's edits once more, after the stored values changed under them. */
  restore(patch) {
    for (const [k, v] of Object.entries(patch)) this.put(k, v);
    for (const k of Object.keys(patch)) this.emit(k);
  }

  reset(key) { delete this.patch[key]; delete this.patch[BESIDE[key]]; this.emit(key); }

  discard() { const keys = Object.keys(this.patch); this.patch = {}; this.invalid = {}; keys.forEach((k) => this.emit(k)); this.emit(null); }

  get dirtyKeys() { return [...new Set(Object.keys(this.patch).map((k) => COMPANIONS.get(k) || k))]; }

  isDirty(key) { return key === undefined ? this.dirtyKeys.length > 0 : this.dirtyKeys.includes(key); }

  /** The save request body (bridge `profile.save`). */
  saveRequest() { return { id: this.id, revision: this.revision, patch: clone(this.patch), unset: [] }; }

  /** After a successful save. */
  committed(revision) {
    Object.assign(this.stored, this.patch);
    this.patch = {};
    this.revision = revision;
    this.emit(null);
  }

  on(fn) { this.listeners.add(fn); return () => this.listeners.delete(fn); }

  emit(key) { for (const fn of this.listeners) fn(key, this); }
}

/** The engine-side merge (the fake bridge uses it; W1/W2 port it): stored ∪ patch − unset. */
export function mergeSave(stored, patch, unset = []) {
  const out = { ...stored };
  for (const [k, v] of Object.entries(patch || {})) out[k] = clone(v);
  for (const k of unset || []) delete out[k];
  return out;
}

export function same(a, b) {
  if (a === b) return true;
  if (typeof a !== 'object' || typeof b !== 'object' || a === null || b === null) return false;
  return JSON.stringify(a) === JSON.stringify(b);
}

export function clone(v) { return v === undefined ? undefined : (typeof v === 'object' && v !== null ? JSON.parse(JSON.stringify(v)) : v); }

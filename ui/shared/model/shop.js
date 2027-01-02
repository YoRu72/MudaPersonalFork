// What the shop saves for next, from the levels the bot read and the settings in sight (saved or not). No DOM.

const ALL = [1, 2, 3, 4, 5, 6, 7, 8, 9, 10];
const stored = (draft) => [(draft.get('shop_perks') || []).map(Number), draft.get('shop_perks_off') || []];

/** The list as it counts now (chosen_perks in shop_upgrade.py): the priority while the bot chooses, else the perks to buy. */
export function chosenPerks(draft) {
  const [perks, off] = stored(draft);
  if (draft.get('shop_auto_pick') || !off.length || (perks.length && perks.length < ALL.length)) return perks;
  return (perks.length ? perks : ALL).filter((n) => !off.includes(n));
}

/** What is stored beside a new list: while the bot chooses, the perks whose switch was off before it did. */
export function leftOut(draft) {
  if (!draft.get('shop_auto_pick')) return [];
  const [perks, off] = stored(draft);
  return off.length && (!perks.length || perks.length === ALL.length) ? off : ALL.filter((n) => !perks.includes(n));
}

/** The perks nobody knows about, when all others are at their maximum: one line that says so, else ''. */
export function shopUnread(levels, t) {
  const hidden = ALL.filter((n) => !levels[n] || (levels[n].unread && levels[n].left > 0));
  return hidden.length ? t(hidden.length === 1 ? 'settings.shopOneHidden' : 'settings.shopSomeHidden', { n: hidden.join(', ') }) : '';
}

/** The perks in the order they are raised now; the bot leaves out the maxed and the unreadable ones. */
export function shopOrder(draft, notes = draft.notes || {}) {
  const levels = notes.shop_perks || {};
  const picked = chosenPerks(draft);
  if (!draft.get('shop_auto_pick')) return picked;
  const rest = ((notes.shop || {}).order || []).filter((n) => !picked.includes(n));
  return [...picked, ...rest].filter((n) => levels[n] && !levels[n].unread);
}

/** One short line for the settings page, for the main or (notes: an alt's {shop_perks, shop}) for one alt. */
export function shopNext(draft, t, notes = draft.notes || {}, on = 'auto_shop') {
  const levels = notes.shop_perks || {};
  const auto = !!draft.get('shop_auto_pick');
  const order = shopOrder(draft, notes);
  if (!auto && !order.length) return t('settings.shopNoPick');
  if (!Object.keys(levels).length) return t(draft.get(on) ? 'settings.shopWillRead' : 'settings.shopTurnOn');
  const n = order.find((x) => !levels[x] || levels[x].left > 0);
  if (n === undefined) return auto ? shopUnread(levels, t) || t('settings.shopAllMax') : t('settings.shopPickedMax');
  if (!levels[n]) return t('settings.shopHidden', { n });
  const { level, next, left } = levels[n];
  const whole = !!draft.get('shop_save_up');
  const cost = whole ? left : next;
  const say = (x) => x.toLocaleString('en');
  const stock = (notes.shop || {}).stock;
  const line = t('settings.shopNext', { n, level, target: whole ? 10 : level + 1 });
  if (typeof stock !== 'number') return line + t('settings.shopCost', { cost: say(cost) });
  const have = Math.max(0, stock - (Number(draft.get('shop_keep_spheres')) || 0));
  const toGo = cost - have;
  return line + (toGo > 0 ? t('settings.shopToGo', { have: say(have), left: say(toGo), cost: say(cost) }) : t('settings.shopCovered', { cost: say(cost) }));
}

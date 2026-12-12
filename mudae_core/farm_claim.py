"""A farming account keeps its claim for its farm characters.

An account that runs the Kakera Farming Loop (its effective
``farm_character_enabled`` with farm characters set) releases a farm
character and waits for it to come back: its claim (and its $rt) is for that
character. Any other character that passes the claim rules (a good roll by
kakera or rank, a wish, a series wish, a snipe), whoever rolled it, goes to
another account of the same profile that has a claim ready and does not farm
(the existing hand-off board, alts in order); the farmer does not click.

When no other account can take it:
- a wished character (wishlist, series wishlist, «wished by») is still
  claimed by the farmer: a wish is not lost;
- a plain good roll is left unclaimed by the farmer, with one line saying it
  kept its claim for the farm character. Only in a profile where at least one
  account does not farm («Alts claim normally» on with an account outside
  «Accounts that farm»): with every account farming (a single account, or the
  switch off) a farmer claims good rolls between farm claims as before.

Farm characters themselves are unchanged (the farmer claims them; accounts
that do not farm do not treat them specially).

Pure logic (no Discord); ``mudae_bot.py`` wires it.
"""

HOLD_REASON = "keeps its claim for the farm character"
WISH_REASONS = ("wishlist", "series wishlist", "wished")

# What the guard says for one card.
HAND_OFF = "hand_off"   # another account that does not farm has a claim ready: leave it to it
KEEP = "keep"           # nobody else can, a plain good roll: the farmer keeps its claim


def is_farm_card(card, farm_characters):
    key = str(card or "").strip().casefold()
    return bool(key) and any(key == str(item or "").strip().casefold() for item in (farm_characters or ()))


def keeps_claim(*, farming, farm_characters, card):
    """Does this account keep its claim for its farm characters when ``card`` comes up?"""
    farm_characters = [item for item in (farm_characters or ()) if str(item or "").strip()]
    return bool(farming) and bool(farm_characters) and not is_farm_card(card, farm_characters)


def is_wish_reason(why):
    """A wish-like reason of ``alt_roll_claim.card_interest`` (not a value or rank)."""
    text = str(why or "").strip().casefold()
    return text in WISH_REASONS or text.startswith("wished by")


def profile_has_free_claimer(*, farm_enabled, alts_claim_normally, farm_accounts, account_count):
    """Is there an account of the profile that does not farm (so a farmer may leave plain good rolls)?

    ``farm_accounts`` = the normalized account indexes that farm (1 = the main)."""
    if not farm_enabled or not alts_claim_normally:
        return False
    try:
        count = max(1, int(account_count or 1))
    except (TypeError, ValueError):
        count = 1
    farming = set()
    for item in farm_accounts or ():
        try:
            farming.add(int(item))
        except (TypeError, ValueError):
            continue
    return any(index not in farming for index in range(1, count + 1))


def hold(*, keeps, wish, other_free, gate):
    """``None`` (the farmer may claim), ``HAND_OFF`` or ``KEEP`` for one card.

    ``keeps``: the account farms and the card is not one of its farm characters;
    ``other_free``: another account of the profile in the channel that does not
    farm has a claim ready; ``gate``: ``profile_has_free_claimer``."""
    if not keeps:
        return None
    if other_free:
        return HAND_OFF
    if wish:
        return None
    return KEEP if gate else None


def farm_order(ranking, keeping, *, wished=(), drop_plain=False):
    """The hand-off order with farmers last for a card that is not their farm character.

    ``ranking``: keys best first (``smart_ranking``, ``wish_ranking`` …);
    ``keeping``: the accounts that keep their claim for this card;
    ``wished``: the keeping accounts for which it is a wish (never dropped);
    ``drop_plain``: the other keeping accounts are not asked at all."""
    keeping = set(keeping or ())
    wished = set(wished or ())
    ranking = list(ranking or ())
    free = [key for key in ranking if key not in keeping]
    held = [key for key in ranking if key in keeping and (key in wished or not drop_plain)]
    return free + held


def kept_line(card, kakera=None, farm_characters=()):
    """«Not claiming ⁨X⁩ (522 ka): keeps its claim for the farm character (Hatsune Miku).»"""
    value = " ({} ka)".format(kakera) if kakera not in (None, "") else ""
    names = ", ".join(str(item).strip() for item in (farm_characters or ()) if str(item or "").strip())
    target = " ({})".format(names) if names else ""
    return "Not claiming ⁨{}⁩{}: {}{}; no account that does not farm has a claim ready.".format(
        card, value, HOLD_REASON, target)

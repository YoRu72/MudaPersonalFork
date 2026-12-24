"""Main and alt accounts of one profile: who is who, and why an account waits.

A profile's primary token (``token``) is the MAIN account. The extra entries
of its «Account Tokens (multi-account)» list are its ALTS (side accounts), in
the order they are listed. Every running account knows its position from
``_account_index`` (1 = the primary token), set where the token list is
expanded (``runtime.prepare_active_presets`` and
``bot_runtime.RuntimeManager.start_instances_from_preset``), so the role is a
fact of the profile, not a setting.

Legacy path (6.0.0): a whole profile explicitly saved with
``account_role = "side"`` AND a ``main_profile_id`` stays a side of that other
profile, exactly as before. Nothing else in the stored role is used any more,
and no stored key is ever deleted.

This module is pure (no Discord); ``mudae_bot.py`` and the coordinator use it.
"""

import re
import threading

ROLE_MAIN = "main"
ROLE_SIDE = "side"

SIDE_KIND_ALT = "alt"        # an extra token of the same profile
SIDE_KIND_LEGACY = "legacy"  # a separate profile marked side with a main profile id

NO_ALTS_HINT = "Add alt tokens under Account Tokens to use this"
ALTS_GROUP_INTRO = (
    "One profile, several accounts: the first token is the main; every extra token under "
    "«Account Tokens (multi-account)» is an alt. Set these once here: alts give to the main and "
    "roll for it; the main itself never gives."
)
TOKENS_FIELD_DESCRIPTION = "Extra tokens here are your alts. The first token (above) is the main."


def _value(source, name, default=None):
    if isinstance(source, dict):
        return source.get(name, default)
    return getattr(source, name, default)


def _index(value):
    try:
        number = int(value)
    except (TypeError, ValueError):
        return 1
    return number if number >= 1 else 1


def is_legacy_side(stored_role, main_profile_id):
    """A separate profile saved as a side of another profile (the 6.0.0 way)."""
    return str(stored_role or "") == ROLE_SIDE and bool(str(main_profile_id or "").strip())


def side_kind(account_index=1, stored_role=ROLE_MAIN, main_profile_id=""):
    """``"legacy"``, ``"alt"`` or None (a main / ordinary account)."""
    if is_legacy_side(stored_role, main_profile_id):
        return SIDE_KIND_LEGACY
    if _index(account_index) > 1:
        return SIDE_KIND_ALT
    return None


def account_role(account_index=1, stored_role=ROLE_MAIN, main_profile_id=""):
    """The effective role: the primary token is the main, extra tokens are alts."""
    return ROLE_SIDE if side_kind(account_index, stored_role, main_profile_id) else ROLE_MAIN


def _stored_role_of(source):
    if isinstance(source, dict):
        return source.get("account_role", ROLE_MAIN)
    return getattr(source, "stored_account_role", getattr(source, "account_role", ROLE_MAIN))


def _index_of(source):
    if isinstance(source, dict):
        return source.get("_account_index", 1)
    return getattr(source, "account_index", 1)


def account_role_for(source):
    """The single source of truth for a running account (client) or a preset dict."""
    return account_role(_index_of(source), _stored_role_of(source), _value(source, "main_profile_id", ""))


def side_kind_for(source):
    return side_kind(_index_of(source), _stored_role_of(source), _value(source, "main_profile_id", ""))


def alt_number(account_index):
    """1 for the first extra token, 2 for the next…; 0 for the primary token."""
    return max(0, _index(account_index) - 1)


def account_label(account_index=1, account_count=1, stored_role=ROLE_MAIN, main_profile_id=""):
    """«main» / «alt N» when a profile runs several accounts, else "" (no label needed)."""
    if is_legacy_side(stored_role, main_profile_id):
        return ""
    try:
        count = int(account_count)
    except (TypeError, ValueError):
        count = 1
    index = _index(account_index)
    if count <= 1 and index <= 1:
        return ""
    return "main" if index == 1 else "alt {}".format(index - 1)


def _account_words(indexes):
    return ", ".join("main" if i == 1 else "alt {}".format(i - 1) for i in sorted(set(indexes)))


def account_run_note(stopped=(), still_running=()):
    """The one line a host logs when Home stops one account of a profile (6.2 per-account Run/Stop).

    Only the case that changes how the others behave gets a line: the main stopped while
    alts keep running. ``None`` otherwise (an alt stopped alone needs no explanation).
    An alt that is STARTED without its main is explained by the engine itself
    (``report_account_role`` in mudae_bot.py), so it is not repeated here.
    """
    stopped = {_index(i) for i in stopped or ()}
    running = {_index(i) for i in still_running or ()}
    alts = sorted(i for i in running if i > 1)
    if 1 not in stopped or not alts or 1 in running:
        return None
    return ("Main stopped; {} keep{} running without it: gives use «Main Account ID» if it is set, "
            "side rolls and harem gives wait until the main runs again.").format(
                _account_words(alts), "s" if len(alts) == 1 else "")


def account_label_for(source):
    count = source.get("_account_count", 1) if isinstance(source, dict) else getattr(source, "account_count", 1)
    return account_label(_index_of(source), count, _stored_role_of(source), _value(source, "main_profile_id", ""))


_TAG_RE = re.compile(r"^\[[^\]]+\]\s*")


def labelled_message(label, message):
    """Put the account label in front of a log message, after a leading «[TAG] »."""
    text = str(message)
    if not label:
        return text
    match = _TAG_RE.match(text)
    head = text[:match.end()] if match else ""
    return "{}{}: {}".format(head, label, text[len(head):])


def perk10_enabled(role, kind, auto_perk10, side_perk10):
    """The two perk-10 switches are independent.

    The main follows ``auto_perk10`` alone; an alt follows ``side_perk10`` alone (it
    upgrades even while the main's switch is off). A legacy side profile keeps its
    own ``auto_perk10`` as before.
    """
    if role != ROLE_SIDE or kind == SIDE_KIND_LEGACY:
        return bool(auto_perk10)
    return bool(side_perk10)


def perk10_enabled_for(source):
    return perk10_enabled(
        account_role_for(source), side_kind_for(source),
        bool(_value(source, "auto_perk10", False)), bool(_value(source, "side_perk10", False)),
    )


# ---------------------------------------------------------------------------
# Which accounts run the Kakera Farming Loop («Alts claim normally»)
# ---------------------------------------------------------------------------
# Off by default (``farm_alts_claim_normally`` = False): every account of the
# profile farms exactly as before. When it is on, only the accounts listed in
# ``farm_accounts`` (account indexes: 1 = the main, 2 = alt 1, …) farm and send
# ``$forcedivorce``; every other account behaves as if the farming loop were off
# (normal claiming, normal auto-divorce, normal $rt). An empty or unusable list
# means the main alone. A legacy side profile is an alt: with the switch on it
# never farms. ``bot_config.configure_client`` turns the stored
# ``farm_character_enabled`` into the effective per-account flag with
# ``effective_farm_enabled``, so every farm hook in ``mudae_bot.py`` follows it.

MAIN_INDEX = 1
FARM_MAX_INDEX = 1000

_FARM_ALT_RE = re.compile(r"^alt\s*#?\s*(\d+)$")


def _one_index(item):
    """1, "1", "main", "alt 2" -> an account index; None when unusable."""
    if isinstance(item, bool):
        return None
    if isinstance(item, int):
        number = item
    elif isinstance(item, float) and item.is_integer():
        number = int(item)
    elif isinstance(item, str):
        text = item.strip().casefold()
        if text == "main":
            number = MAIN_INDEX
        elif text.isdigit():
            number = int(text)
        else:
            match = _FARM_ALT_RE.match(text)
            if not match:
                return None
            number = int(match.group(1)) + 1
    else:
        return None
    return number if MAIN_INDEX <= number <= FARM_MAX_INDEX else None


def invalid_farm_accounts(value):
    """The entries of a stored ``farm_accounts`` that are not account indexes."""
    if value is None:
        return []
    if not isinstance(value, (list, tuple)):
        return [value]
    return [item for item in value if _one_index(item) is None]


def normalize_farm_accounts(value):
    """Sorted unique account indexes; the main alone when nothing usable is listed."""
    items = value if isinstance(value, (list, tuple)) else ([value] if value is not None else [])
    indexes = sorted({index for index in (_one_index(item) for item in items) if index is not None})
    return indexes or [MAIN_INDEX]


def account_farms(account_index=1, stored_role="main", main_profile_id="",
                  alts_claim_normally=False, farm_accounts=None):
    """True when this account runs the farming loop (if the loop itself is on)."""
    if not alts_claim_normally:
        return True
    if side_kind(account_index, stored_role, main_profile_id) == SIDE_KIND_LEGACY:
        return False
    try:
        index = int(account_index)
    except (TypeError, ValueError):
        index = MAIN_INDEX
    return max(MAIN_INDEX, index) in normalize_farm_accounts(farm_accounts)


def effective_farm_enabled(preset_data, account_index=1, stored_role="main", main_profile_id=""):
    """The farming loop as this account runs it: the stored switch AND this account farms."""
    data = preset_data or {}
    stored = data.get("farm_character_enabled", False)
    if not stored:
        return stored
    farms = account_farms(
        account_index, stored_role, main_profile_id,
        bool(data.get("farm_alts_claim_normally", False)), data.get("farm_accounts"),
    )
    return stored if farms else False


def _split_tokens(value):
    if isinstance(value, (list, tuple)):
        items = value
    else:
        items = re.split(r"[\s,;]+", str(value or ""))
    return [str(item).strip() for item in items if str(item or "").strip()]


def alt_count(primary="", tokens=(), additional=""):
    """How many alts a profile has: distinct tokens besides the primary one.

    Desktop stores ``tokens`` as [primary, alt1, …]; Android stores the extra
    tokens only. Both count the same. Values are compared, never shown.
    """
    seen = []
    first = str(primary or "").strip()
    for item in _split_tokens(tokens) + _split_tokens(additional):
        if item not in seen:
            seen.append(item)
    if not first and seen:
        first = seen[0]
    return len([item for item in seen if item != first])


def profile_chip_text(count):
    """Android profile chip: «Main + N alts»."""
    try:
        number = int(count)
    except (TypeError, ValueError):
        number = 0
    if number <= 0:
        return ""
    return "Main + {} alt{}".format(number, "" if number == 1 else "s")


# ---------------------------------------------------------------------------
# Why a roll batch does not start (and saying it once per change)
# ---------------------------------------------------------------------------

def roll_batch_blocker(*, paused=False, key_limit_hit=False, maintenance=False, rolling_for_main=False,
                       giving_kakera=False, giving_harem=False, main_receiving_harem=False,
                       giving_spheres=False, upgrading_perk10=False, upgrading_shop=False,
                       maximizing_perks=False):
    """Why this account's own roll batch waits, or None when it may roll.

    Only this account's own state counts, plus a harem give the main itself
    must answer (``main_receiving_harem``). Used to say why an account waits.
    """
    if paused:
        return "paused"
    if key_limit_hit:
        return "key limit reached (pausing 1h)"
    if maintenance:
        return "Mudae maintenance"
    if rolling_for_main:
        return "rolling for its main"
    if giving_kakera:
        return "a kakera give to the main is in progress"
    if giving_harem:
        return "a harem give is in progress"
    if main_receiving_harem:
        return "answering an alt's harem give"
    if giving_spheres:
        return "a sphere give to the main is in progress"
    if upgrading_perk10:
        return "a perk-10 upgrade is in progress"
    if upgrading_shop:
        return "a shop upgrade is in progress"
    if maximizing_perks:
        return "a max perks run is in progress"
    return None


class IdleNote:
    """Say why an account waits once per change, never once per check."""

    def __init__(self):
        self._lock = threading.Lock()
        self._reason = None

    def update(self, reason):
        """Return the line to log when the reason changed, else None."""
        with self._lock:
            if reason == self._reason:
                return None
            self._reason = reason
        if reason is None:
            return None
        return "waiting — {}".format(reason)

    def clear(self):
        """The account works again; a later wait is announced afresh."""
        with self._lock:
            had = self._reason is not None
            self._reason = None
        return had

    @property
    def reason(self):
        return self._reason


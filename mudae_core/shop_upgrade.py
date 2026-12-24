"""Automatic shop upgrade: save spheres, open ``$shop`` and raise the chosen perks.

The game bot's shop sells ten perks, each with ten levels, for spheres. The
next level costs its number times 4,000 (level 6 to 10: 136,000). ``$shop``
answers with a card: one section per perk, «[LVL 3] …» or «[MAX] …», and a
button with the price beside it.

What this module does, in the player's order of perks: wait until the known
sphere stock covers the goal (every missing level of the first perk that is
not at level 10, or only its next level), open the shop, press, and check each
step before the next. The stock is the running total the program already has;
no ``$tu`` is ever sent for it. ``$shop`` is sent once to learn the levels
(they are kept over restarts), then only when the stock covers the goal, after
a press whose result was not seen, and for «Upgrade the shop now».

Buying cannot be undone, so a level counts only when it is proven: the card
(edited or new) shows the next level, the bot's answer names it, or its ✅
arrives. A y/n question is answered Y only when it states exactly the price of
that level. A press without proof is never repeated: the shop is opened again
and only what it shows counts. Anything not understood ends the run, with the
bot's words in the log.
"""

import asyncio
import datetime
import random
import re
import threading
import time
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Tuple

from .component_cards import (
    Button, Row, caller_id, component_rows, embed_text, is_ephemeral, message_text, outline, reference_id,
)
from .kakera_give import looks_like_refusal
from .sphere_give import log_reply_text
from .totals import NUMBER, SOURCE_UPGRADE, SPHERES, parse_amount, parse_tu_totals

LEVEL_COST = 4000
MAX_LEVEL = 10
# What each perk of the shop raises, and by how much a level (the settings show this list).
PERK_NAMES = {
    1: ("Perk 1's spawn bonus for the character itself", "+10% a level"),
    2: ("Rewards in a megasphere", "+3 a level"),
    3: ("Perk 3's extra kakera button is never blue", "+10% a level"),
    4: ("Omega key with a key from perk 4", "+5% a level"),
    5: ("+1 $ot from perk 5's spheres", "+0.014% a level"),
    6: ("Free claim and omega key for perk 6's wishes", "+1% and +50% a level"),
    7: ("Perk 7's chaos kakera count double", "+2% a level"),
    8: ("More kakera from perk 8", "+5% a level"),
    9: ("More sphere buttons a day", "+1 a level"),
    10: ("+1 $ot on the first $oh of the day", "+0.25% a level"),
}
PERKS = tuple(PERK_NAMES)

SHOP_DEFAULTS = {
    "auto_shop": False,
    "side_shop": False,
    "shop_perks": [],
    "shop_save_up": True,
    "shop_keep_spheres": 0,
}
KEEP_MAX = 1_000_000_000

CARD_TIMEOUT_SECONDS = 20.0
RESULT_TIMEOUT_SECONDS = 20.0
# After an answer that is not understood, the proof (the edited card) may still be on its way.
GRACE_SECONDS = 4.0
PRESS_TIMEOUT_SECONDS = 45.0
# Rolls wait while the shop is open: no new press after the first, everything is cut off at the second.
RUN_SECONDS = 180.0
RUN_DEADLINE_SECONDS = 300.0
FAILURE_STEPS_SECONDS = (600.0, 3600.0, 21600.0, 86400.0)
FOREIGN_SHOP_SECONDS = 40.0
HAND_CARD_SECONDS = 30.0
MANUAL_COOLDOWN_SECONDS = 60.0
MANUAL_BUSY_WAIT_SECONDS = 600.0
MANUAL_STOCK_WAIT_SECONDS = 3600.0
MANUAL_POLL_SECONDS = 3.0

COMMANDS = ("shop", "ouroshop")
STATE_SECTION = "shop"
LINE_SECTION = "shop_line"

IDLE = "idle"
OPENING = "opening the shop"
PRESSING = "pressing"
ANSWERING = "answering"


# ---------------------------------------------------------------------------
# Settings
# ---------------------------------------------------------------------------

def normalize_perks(value) -> Tuple[int, ...]:
    """The chosen perks in the player's order; anything that is not a perk of the shop is left out."""
    if isinstance(value, str):
        value = re.split(r"[\s,;]+", value)
    found = []
    for item in value if isinstance(value, (list, tuple)) else ():
        text = str(item).strip()
        number = int(text) if text.isdigit() and not isinstance(item, bool) else 0
        if number in PERK_NAMES and number not in found:
            found.append(number)
    return tuple(found)


def invalid_perks(value) -> List[str]:
    if not isinstance(value, (list, tuple)):
        return [str(value)]
    bad = [str(item) for item in value if len(normalize_perks([item])) != 1]
    numbers = [str(item).strip() for item in value]
    return bad + sorted({item for item in numbers if numbers.count(item) > 1})


def _keep(value) -> Optional[int]:
    if isinstance(value, bool):
        return None
    text = str(0 if value is None else value).strip().replace(",", "")
    return int(text) if text.isdigit() and int(text) <= KEEP_MAX else None


@dataclass(frozen=True)
class ShopSettings:
    enabled: bool = False
    perks: Tuple[int, ...] = ()
    save_up: bool = True
    keep: int = 0

    @classmethod
    def from_preset(cls, data):
        data = data or {}
        return cls(enabled=bool(data.get("auto_shop", False)), perks=normalize_perks(data.get("shop_perks")),
                   save_up=bool(data.get("shop_save_up", True)), keep=_keep(data.get("shop_keep_spheres")) or 0)


def validate_shop_settings(data):
    data = data or {}
    errors = []
    perks = data.get("shop_perks", [])
    if perks not in (None, "") and invalid_perks(perks):
        errors.append("«Shop perks to upgrade» must be a list of different numbers from 1 to 10.")
    if _keep(data.get("shop_keep_spheres", 0)) is None:
        errors.append("«Shop: keep at least N spheres» must be a whole number from 0 to {:,}.".format(KEEP_MAX))
    return errors


# ---------------------------------------------------------------------------
# Prices and the plan (pure)
# ---------------------------------------------------------------------------

def price_of(level) -> int:
    """Spheres for reaching ``level`` from the one below."""
    return int(level) * LEVEL_COST


def cost_between(level, target) -> int:
    """6 → 10: 28,000 + 32,000 + 36,000 + 40,000 = 136,000."""
    return sum(price_of(step) for step in range(int(level) + 1, int(target) + 1))


@dataclass(frozen=True)
class Goal:
    perk: int
    level: int
    target: int
    cost: int


def next_goal(levels, perks, save_up=True) -> Optional[Goal]:
    """What is saved for: the first chosen perk below level 10, whole or one level (None: nothing left)."""
    for perk in perks:
        level = (levels or {}).get(perk)
        if level is None or level >= MAX_LEVEL:
            continue
        target = MAX_LEVEL if save_up else level + 1
        return Goal(perk, level, target, cost_between(level, target))
    return None


def nothing_left(levels, perks) -> str:
    hidden = [perk for perk in perks if perk not in (levels or {})]
    if hidden:
        return "perk {} could not be read on the card".format(", ".join(map(str, hidden)))
    return "every chosen perk is at level 10"


# ---------------------------------------------------------------------------
# Reading the card
# ---------------------------------------------------------------------------

_TAG_RE = re.compile(r"^[^\[\n]{0,24}\[\s*(?P<tag>[^\]\n]{1,14}?)\s*\](?!\()")
_TAG_LEVEL_RE = re.compile(r"^[^\W\d_]{1,8}\.?\s*(?P<level>\d{1,2})$")
_MAX_WORDS = ("max", "máx", "maximum", "máximo", "maximo")
_PERK_RE = re.compile(r"\bperks?\W{0,4}(?P<perk>\d{1,2})\b", re.IGNORECASE)
_LEVEL_WORD_RE = re.compile(r"\b(?:lvl|lv|level|nivel|nível|niveau|niv|nv)\W{0,4}(?P<level>\d{1,2})\b", re.IGNORECASE)
_STEP_RE = re.compile(r"\b(?P<old>\d{1,2})\s*\**\s*(?:→|->|=>|>)\s*\**\s*(?P<new>\d{1,2})\b(?!\s*[%.,\d])")
_THOUSANDS_RE = re.compile(r"(?<![\w.,])(?P<num>" + NUMBER + r")(?!\s*%)(?P<k>\s?k\b)?", re.IGNORECASE)
_DISCORD_TOKEN_RE = re.compile(r"<(?:a?:\w+|@[!&]?|#|t):?\d+(?::\w)?>")
_STOCK_NOTE_RE = re.compile(r"\(?\s*(?:stock|estoque|existencias|reserva)\s*:?\s*\**\s*(?:" + NUMBER + r")\**\s*\)?", re.IGNORECASE)
_YES_NO_RE = re.compile(r"\by\s*/\s*n\b|\byes\s*/\s*no\b", re.IGNORECASE)
# «Name, do you really want …»: a prompt led by a name (not «Do you want to spend 28,000 …»).
_LED_BY_RE = re.compile(r"^\s*\**\s*(?!(?:do|are|would|will|spend|buy|upgrade|confirm)\b)[^,\n]{1,40}?\s*\**\s*,\s", re.IGNORECASE)
_NOT_ENOUGH_RE = re.compile(r"not enough|n[o']t have (?:enough|that many)|need \S+ more|insuficiente|suficientes?|assez", re.IGNORECASE)


@dataclass(frozen=True)
class PerkRow:
    perk: int
    level: int
    custom_id: str = ""
    pressable: bool = False
    price: Optional[int] = None  # as the button shows it; None when it cannot be read


@dataclass(frozen=True)
class ShopCard:
    message_id: object
    channel_id: object
    rows: Dict[int, PerkRow] = field(default_factory=dict)
    unread: Tuple[int, ...] = ()  # perks on the card whose level or place is not certain
    stock: Optional[int] = None
    data: dict = field(default_factory=dict)

    @property
    def levels(self) -> Dict[int, int]:
        return {perk: row.level for perk, row in self.rows.items()}


def _is_max(text) -> bool:
    return str(text or "").strip(" *_[]!.").casefold() in _MAX_WORDS


def _amounts(text) -> List[int]:
    """Every whole amount of at least 1,000 in the text: «28,000», «28K»."""
    clean = _DISCORD_TOKEN_RE.sub(" ", str(text or ""))
    found = []
    for match in _THOUSANDS_RE.finditer(clean):
        amount = parse_amount(match.group("num"))
        if amount is not None and match.group("k"):
            amount *= 1000
        if amount is not None and amount >= 1000:
            found.append(amount)
    return found


def button_price(button) -> Optional[int]:
    """The price a button shows: its label («16K», «16,000») or the name of its emoji."""
    if button is None:
        return None
    for text in (button.label, re.sub(r"^\D+(?=\d+k)", "", button.emoji, flags=re.IGNORECASE)):
        amounts = _amounts(text)
        if len(amounts) == 1:
            return amounts[0]
    return None


def _row_level(row) -> Tuple[Optional[int], bool]:
    """``(level, is a perk row)``; level None when tag and price disagree or neither can be read."""
    tag = _TAG_RE.match(row.text)
    tag = tag.group("tag") if tag else ""
    written = _TAG_LEVEL_RE.match(tag)
    price = button_price(row.button)
    if _is_max(tag) or _is_max(row.button.label) or _is_max(row.button.emoji):
        return MAX_LEVEL, True
    by_tag = int(written.group("level")) if written and int(written.group("level")) <= MAX_LEVEL else None
    by_price = price // LEVEL_COST - 1 if price and price % LEVEL_COST == 0 and price <= price_of(MAX_LEVEL) else None
    if by_tag is None and price is None:
        return None, False
    if price is not None and by_price is None:
        return None, True  # a price that no level has
    if by_tag is not None and by_price is not None and by_tag != by_price:
        return None, True
    return (by_tag if by_tag is not None else by_price), True


def _embed_rows(data, loose) -> Tuple[Row, ...]:
    """An ordinary embed with rows of buttons: one paragraph per perk, the buttons in the same order."""
    priced = [button for button in loose if button_price(button) is not None or _is_max(button.label)]
    blocks: List[str] = []
    for line in embed_text(data).splitlines():
        if _TAG_RE.match(line) or not blocks:
            blocks.append(line)
        else:
            blocks[-1] += "\n" + line
    if blocks and not _TAG_RE.match(blocks[0]):
        blocks = blocks[1:]
    if len(blocks) != len(priced):
        return ()
    return tuple(Row(text, button) for text, button in zip(blocks, priced))


def parse_shop_card(data) -> Optional[ShopCard]:
    """The shop card in a raw message, or None when this is no shop card that can be read.

    Which perk a row is: the number its text names, or its place when the card
    has all ten. Where the two disagree, the perk is left as unread.
    """
    rows, loose = component_rows(data)
    rows = tuple(row for row in rows if row.button is not None) or _embed_rows(data, loose)
    read = [(row, *_row_level(row)) for row in rows]
    read = [(row, level) for row, level, ours in read if ours]
    if len(read) < 3:
        return None
    named = [{int(found) for found in _PERK_RE.findall(row.text) if int(found) in PERK_NAMES} for row, _level in read]
    in_place = len(read) == MAX_LEVEL
    if in_place:
        agree = {place for place, names in enumerate(named, 1) if place in names}
        against = {place for place, names in enumerate(named, 1) if names and place not in names}
        # «… thanks to perk 10» in another perk's text is no contradiction while perk 10 has its own row.
        doubtful = {place for place in against if not named[place - 1] <= agree}
        if against and len(agree) <= len(against):
            in_place = False
    found: Dict[int, PerkRow] = {}
    unread = set()
    for place, ((row, level), names) in enumerate(zip(read, named), 1):
        if in_place:
            perk = place
            certain = place not in doubtful
        else:
            perk = next(iter(names)) if len(names) == 1 else None
            certain = perk is not None and sum(1 for other in named if perk in other) == 1
        if perk is None:
            continue
        if not certain or level is None:
            unread.add(perk)
            continue
        button = row.button
        found[perk] = PerkRow(perk, level, button.custom_id, level < MAX_LEVEL and not button.disabled,
                              button_price(button))
    if not found:
        return None
    stock = parse_tu_totals(message_text(data)).spheres
    return ShopCard(_whole(data.get("id")), _whole(data.get("channel_id")), found, tuple(sorted(unread)), stock, data)


def _whole(value):
    text = str(value or "")
    return int(text) if text.isdigit() else value


# ---------------------------------------------------------------------------
# Reading the bot's words
# ---------------------------------------------------------------------------

def is_question(text) -> bool:
    return bool(_YES_NO_RE.search(str(text or "")))


def question_problem(text, perk, level, price) -> Optional[str]:
    """Why a y/n question must not be answered Y (None: it asks exactly for this level at this price)."""
    plain = _STOCK_NOTE_RE.sub(" ", _DISCORD_TOKEN_RE.sub(" ", str(text or "")))
    amounts = set(_amounts(plain))
    if not amounts:
        return "it states no price"
    if amounts != {price}:
        return "it says {}, not {:,}".format(" and ".join("{:,}".format(item) for item in sorted(amounts)), price)
    perks = {int(item) for item in _PERK_RE.findall(plain)}
    if perks and perk not in perks:
        return "it is about another perk"
    levels = _levels_named(plain)
    if levels and (level + 1 not in levels or max(levels) > level + 1):
        return "it is about another level"
    return None


def _levels_named(text) -> set:
    found = {int(item) for item in _LEVEL_WORD_RE.findall(str(text or ""))}
    found.update(int(new) for _old, new in _STEP_RE.findall(str(text or "")))
    return {item for item in found if item <= MAX_LEVEL}


def names_new_level(text, perk, level) -> bool:
    """The answer says that this perk is now at ``level + 1``."""
    if is_question(text) or _NOT_ENOUGH_RE.search(str(text or "")):
        return False
    perks = {int(item) for item in _PERK_RE.findall(str(text or ""))}
    levels = _levels_named(text)
    return bool(levels) and max(levels) == level + 1 and (not perks or perk in perks)


def says_not_enough(text) -> bool:
    return bool(_NOT_ENOUGH_RE.search(str(text or "")))


# ---------------------------------------------------------------------------
# One stock for the shop, perk 10 and sphere giving
# ---------------------------------------------------------------------------

class SpheresAboveReserve:
    """An account's totals as perk 10 and sphere giving see them: what the shop saves is left out.

    ``reserve()`` is the number of spheres set aside, None while the goal is
    not known yet (then nothing is free).
    """

    def __init__(self, totals, reserve):
        self._totals = totals
        self._reserve = reserve

    @property
    def spheres(self):
        stock = self._totals.spheres
        if stock is None:
            return None
        held = self._reserve()
        return 0 if held is None else max(0, stock - held)

    @property
    def held_note(self) -> str:
        held = self._reserve()
        if held is None:
            return " (the rest waits until the shop's levels are read)"
        return " ({:,} are kept for the shop)".format(held) if held else ""

    def __getattr__(self, name):
        return getattr(self._totals, name)


class _Turns:
    """Which accounts of this program have the shop open: one run per account, one shop per channel."""

    def __init__(self):
        self._lock = threading.Lock()
        self._held = {}

    def take(self, owner, *names) -> bool:
        with self._lock:
            if any(name in self._held for name in names):
                return False
            self._held.update({name: owner for name in names})
            return True

    def leave(self, owner):
        with self._lock:
            self._held = {name: holder for name, holder in self._held.items() if holder is not owner}


TURNS = _Turns()


# ---------------------------------------------------------------------------
# The upgrader
# ---------------------------------------------------------------------------

@dataclass
class ShopOutcome:
    status: str  # "upgraded", "read", "stopped", "skipped", "ignored"
    reason: str = ""
    bought: Tuple[Tuple[int, int, int], ...] = ()  # (perk, new level, price)
    bot_text: str = ""

    @property
    def cost(self) -> int:
        return sum(price for _perk, _level, price in self.bought)


@dataclass
class _Run:
    channel: object
    channel_id: object
    own_names: Tuple[str, ...]
    settings: ShopSettings
    prefix: str
    totals: object
    games: Callable
    busy: Callable
    started: float
    sent_ids: set = field(default_factory=set)
    used_ticks: set = field(default_factory=set)
    seen_ids: set = field(default_factory=set)
    card: Optional[ShopCard] = None
    question_open: bool = False
    hand: bool = False
    card_shows_result: bool = False
    seen_text: str = ""
    seen_data: Optional[dict] = None
    bought: List[Tuple[int, int, int]] = field(default_factory=list)


@dataclass
class _Event:
    kind: str  # "message", "edit", "ack", "refused"
    message_id: object = None
    data: Optional[dict] = None


class _Stop(Exception):
    def __init__(self, reason, *, failure=True, text=""):
        super().__init__(reason)
        self.reason = reason
        self.failure = failure
        self.text = text


def _now():
    return datetime.datetime.now(datetime.timezone.utc)


def _perks_text(levels) -> str:
    return ", ".join("{}: {}".format(perk, "max" if level >= MAX_LEVEL else level)
                     for perk, level in sorted(levels.items()))


class ShopUpgrader:
    """One per account.

    ``own_id()`` is the account's user id ("" before it is signed in),
    ``send(channel, text)`` returns the sent message (or None/False),
    ``press(channel, raw message, custom_id)`` returns False when nothing was
    sent, ``read(message)`` gives the raw form of a message (or None),
    ``wait(seconds)`` is the bot's interruptible delay (False when paused or
    stopping).
    """

    def __init__(self, *, key, store, own_id, send, press, read, wait, log, clock=_now, monotonic=time.monotonic,
                 card_timeout=CARD_TIMEOUT_SECONDS, result_timeout=RESULT_TIMEOUT_SECONDS,
                 grace=GRACE_SECONDS, press_timeout=PRESS_TIMEOUT_SECONDS, run_seconds=RUN_SECONDS, deadline=RUN_DEADLINE_SECONDS,
                 between_presses=(1.6, 3.2), answer_delay=(1.1, 2.6), failure_steps=FAILURE_STEPS_SECONDS,
                 turns=TURNS):
        self.key = key
        self.store = store
        self._own_id = own_id
        self._send = send
        self._press_button = press
        self._read = read
        self._wait = wait
        self._log = log
        self._clock = clock
        self._monotonic = monotonic
        self.card_timeout = card_timeout
        self.result_timeout = result_timeout
        self.grace = grace
        self.press_timeout = press_timeout
        self.run_seconds = run_seconds
        self.deadline = deadline
        self.between_presses = between_presses
        self.answer_delay = answer_delay
        self.failure_steps = tuple(failure_steps)
        self.turns = turns
        self.state = IDLE
        self.status = "Shop: off."
        self._run_now: Optional[_Run] = None
        self._queue: Optional[asyncio.Queue] = None
        self._manual_in_flight = False
        self._manual_pressed_at = None
        self._foreign = {}  # channel id → when another player opened the shop there
        self._hand = {}  # channel id → (until when, message id): the player's own $shop waits for its card
        self._hand_cards = {}  # message id → ShopCard the player opened
        self._reading = set()

    # -- what is remembered ----------------------------------------------
    def _state(self) -> dict:
        found = self.store.get(self.key, STATE_SECTION)
        return found if isinstance(found, dict) else {}

    def _put(self, **changes):
        state = self._state()
        state.update(changes)
        self.store.put(self.key, STATE_SECTION, {name: value for name, value in state.items() if value is not None})

    def levels(self) -> Dict[int, int]:
        """The levels last seen on this account's card ({}: not read yet)."""
        state = self._state()
        if str(state.get("user") or "") not in ("", self._own_id() or str(state.get("user") or "")):
            return {}
        found = {}
        for perk, level in (state.get("levels") or {}).items():
            if str(perk).isdigit() and int(perk) in PERK_NAMES and isinstance(level, int) and 0 <= level <= MAX_LEVEL:
                found[int(perk)] = level
        return found

    def _failures(self) -> int:
        try:
            return max(0, int(self._state().get("failures") or 0))
        except (TypeError, ValueError):
            return 0

    def retry_at(self) -> Optional[datetime.datetime]:
        try:
            at = datetime.datetime.fromisoformat(self._state().get("retry_at"))
        except (TypeError, ValueError):
            return None
        # A clock set back must not turn a pause of hours into one of years.
        furthest = self._clock() + datetime.timedelta(seconds=max(self.failure_steps))
        return at if self._clock() < at <= furthest else None

    def goal(self, settings) -> Optional[Goal]:
        return next_goal(self.levels(), settings.perks, settings.save_up)

    def reserved(self, settings) -> Optional[int]:
        """Spheres perk 10 and sphere giving leave alone; None while the levels are still to be read."""
        if not settings.enabled or not settings.perks:
            return 0
        if not self.levels():
            return 0 if self._failures() else None
        goal = self.goal(settings)
        return goal.cost + settings.keep if goal else 0

    # -- the line on the account -------------------------------------------
    def line(self, settings, stock) -> Optional[dict]:
        """What the shop saves for and how far it is: ``{"text", "have", "cost"}`` (None: off)."""
        if not settings.enabled:
            return None
        if not settings.perks:
            return {"text": "Shop: no perk is chosen, so nothing is bought."}
        retry = self.retry_at()
        later = " Stopped; next try after {}.".format(retry.astimezone().strftime("%H:%M")) if retry else ""
        levels = self.levels()
        if not levels:
            return {"text": "Shop: the levels are not known yet." + later}
        goal = self.goal(settings)
        if goal is None:
            return {"text": "Shop: {}.".format(nothing_left(levels, settings.perks))}
        text = "Shop perk {}: level {} → {}, ".format(goal.perk, goal.level, goal.target)
        if stock is None:
            return {"text": text + "{:,} spheres needed.".format(goal.cost) + later, "cost": goal.cost}
        have = min(goal.cost, max(0, stock - settings.keep))
        return {"text": text + "{:,} of {:,} spheres.".format(have, goal.cost) + later, "have": have, "cost": goal.cost}

    def show(self, settings, stock):
        """Keep the line where the interfaces read it (the account's saved state)."""
        line = self.line(settings, stock)
        self.status = line["text"] if line else "Shop: off."
        if line != self.store.get(self.key, LINE_SECTION):
            self.store.put(self.key, LINE_SECTION, line)

    # -- events ------------------------------------------------------------
    @property
    def active(self) -> bool:
        return self._run_now is not None

    def wants(self, message, is_game_bot, prefix="$") -> bool:
        """A quick look at every message: does it matter for the shop?"""
        channel_id = getattr(getattr(message, "channel", None), "id", None)
        if not is_game_bot:
            words = str(getattr(message, "content", "") or "")[:40].casefold().split()
            if words and words[0] in {(prefix or "$").casefold() + name for name in COMMANDS}:
                if str(getattr(getattr(message, "author", None), "id", "")) != self._own_id():
                    self._foreign[channel_id] = self._monotonic()
            return False
        if self._run_now is not None:
            return channel_id == self._run_now.channel_id
        return self._hand_message(channel_id) is not None

    def _hand_message(self, channel_id):
        until, message_id = self._hand.get(channel_id, (0, None))
        return message_id if until > self._monotonic() else None

    async def on_message(self, message):
        """A new message of the game bot in a channel where the shop matters."""
        message_id = getattr(message, "id", None)
        if message_id in self._reading:
            return
        self._reading.add(message_id)
        try:
            data = await self._read(message)
        finally:
            self._reading.discard(message_id)
        if data is None:
            return
        run = self._run_now
        channel_id = getattr(getattr(message, "channel", None), "id", None)
        hand = self._hand_message(channel_id)
        if hand is not None:
            card = parse_shop_card(data)
            alone = self._monotonic() - self._foreign.get(channel_id, -1e9) >= FOREIGN_SHOP_SECONDS
            whose = self._whose(data, {hand}, ())
            if card is not None and (whose or (whose is None and alone)):
                self._hand.pop(channel_id, None)
                self._hand_cards = {card.message_id: card}
                self._remember(card)
                return
        if run is not None and self._queue is not None and message_id not in run.seen_ids:
            run.seen_ids.add(message_id)  # the same message delivered twice is one answer
            self._queue.put_nowait(_Event("message", message_id, data))

    def on_edit(self, message_id, data, totals=None) -> bool:
        """The raw form of an edited message (one call per edit); True when a card opened by hand changed."""
        if not isinstance(data, dict) or not ("components" in data or "embeds" in data or "content" in data):
            return False
        run = self._run_now
        if run is not None and self._queue is not None and run.card is not None and message_id == run.card.message_id:
            self._queue.put_nowait(_Event("edit", message_id, data))
        elif message_id in self._hand_cards:
            card = parse_shop_card(data)
            if card is None:
                return False
            before, self._hand_cards[message_id] = self._hand_cards[message_id], card
            self._remember(card)
            self._bought_by_hand(before, card, totals)
            return True
        return False

    def _bought_by_hand(self, before, card, totals):
        spent = sum(cost_between(before.levels[perk], level) for perk, level in card.levels.items()
                    if level > before.levels.get(perk, level))
        if spent and totals is not None:
            totals.add(SPHERES, -spent, SOURCE_UPGRADE)
            self._log("Shop: you upgraded by hand for {:,} spheres.".format(spent), "INFO")

    def on_ack(self, message_id):
        if self._queue is not None:
            self._queue.put_nowait(_Event("ack", message_id))

    def on_refused(self, message_id):
        if self._queue is not None:
            self._queue.put_nowait(_Event("refused", message_id))

    def on_hand_command(self, channel_id, message_id=None):
        """The player (or this account on another device) sent $shop: its card is theirs, a run steps back."""
        if self._run_now is not None:
            self._run_now.hand = True
        self._hand[channel_id] = (self._monotonic() + HAND_CARD_SECONDS, message_id or 0)

    def user_answered(self) -> bool:
        """The player answered an open question by hand: this run answers nothing any more."""
        run = self._run_now
        if run is None or not run.question_open:
            return False
        run.question_open = False
        run.hand = True
        return True

    # -- may a run start ---------------------------------------------------
    def blocker(self, settings, *, stock, games_reason=None, busy_reason=None) -> Optional[str]:
        """Why the shop is not opened now (None: it may be)."""
        if not settings.enabled:
            return "off"
        if not settings.perks:
            return "no perk is chosen, so nothing is bought"
        if self.active:
            return "an upgrade is already in progress"
        levels = self.levels()
        if levels:
            goal = self.goal(settings)
            if goal is None:
                return nothing_left(levels, settings.perks)
            if stock is None:
                return "the sphere stock is unknown (it is read from the next $tu or sphere game result)"
            # A press whose end was not seen (the program stopped): the shop is looked at once, whatever is saved.
            if stock - settings.keep < goal.cost and not self._state().get("pending"):
                return "saving for perk {} (level {} → {}): {:,} of {:,} spheres".format(
                    goal.perk, goal.level, goal.target, max(0, stock - settings.keep), goal.cost)
        if self.retry_at() is not None:
            return "backing off after the last failed try"
        if busy_reason:
            return "busy: " + busy_reason
        if games_reason:
            return "sphere games first: " + games_reason
        return None

    async def maybe_upgrade(self, channel, settings, *, own_names, totals, prefix="$",
                            games: Callable[[], Optional[str]] = lambda: None,
                            busy: Callable[[], Optional[str]] = lambda: None) -> ShopOutcome:
        stock = totals.spheres if totals is not None else None
        reason = self.blocker(settings, stock=stock, games_reason=games(), busy_reason=busy())
        self.show(settings, stock)
        if reason is not None:
            return ShopOutcome("skipped", reason)
        return await self._start(channel, settings, own_names, totals, prefix, games, busy)

    def _manual_note(self, text, level="INFO"):
        self._log("Shop «Upgrade the shop now»: " + text, level)

    async def upgrade_now(self, channel, settings, *, own_names, totals, prefix="$",
                          allowed_reason: Optional[str] = None,
                          games: Callable[[], Optional[str]] = lambda: None,
                          busy: Callable[[], Optional[str]] = lambda: None,
                          total_wait_seconds=MANUAL_STOCK_WAIT_SECONDS, busy_wait_seconds=MANUAL_BUSY_WAIT_SECONDS,
                          poll_seconds=MANUAL_POLL_SECONDS) -> ShopOutcome:
        """One run on request: works with the switch off, with the same perks, order, saving and checks."""
        if not allowed_reason and not settings.perks:
            allowed_reason = "no perk is chosen, so nothing is bought"
        if allowed_reason:
            self._manual_note("not run — {}.".format(allowed_reason))
            return ShopOutcome("skipped", allowed_reason)
        now = self._monotonic()
        if self._manual_in_flight:
            return ShopOutcome("ignored", "a request is already running")
        if self._manual_pressed_at is not None and now - self._manual_pressed_at < MANUAL_COOLDOWN_SECONDS:
            return ShopOutcome("ignored", "pressed again too soon; wait {} s".format(
                int(MANUAL_COOLDOWN_SECONDS - (now - self._manual_pressed_at)) + 1))
        self._manual_pressed_at = now
        self._manual_in_flight = True
        try:
            if totals.spheres is None:
                self._manual_note("the sphere stock is unknown; waiting for the next $tu (up to {} min).".format(
                    max(1, int(total_wait_seconds // 60))))
                until = self._monotonic() + total_wait_seconds
                while totals.spheres is None:
                    if self._monotonic() >= until:
                        return self._manual_stop("the sphere stock is still unknown (no $tu reply read in time)")
                    if not await self._wait(poll_seconds):
                        return self._manual_stop("paused or stopping")
            until = self._monotonic() + busy_wait_seconds
            announced = False
            while True:
                reason = busy() or games() or ("an upgrade is already in progress" if self.active else None)
                if reason is None:
                    break
                if not announced:
                    announced = True
                    self._manual_note("deferred while {}; it runs right after.".format(reason))
                if self._monotonic() >= until:
                    return self._manual_stop("still busy ({})".format(reason))
                if not await self._wait(poll_seconds):
                    return self._manual_stop("paused or stopping")
            outcome = await self._start(channel, settings, own_names, totals, prefix, games, busy)
            if outcome.status in ("read", "skipped"):
                self._manual_note("nothing bought — {}.".format(outcome.reason))
            return outcome
        finally:
            self._manual_in_flight = False

    def _manual_stop(self, reason) -> ShopOutcome:
        self._manual_note("not run — {}.".format(reason), "WARN")
        return ShopOutcome("stopped", reason)

    # -- one run -------------------------------------------------------------
    async def _start(self, channel, settings, own_names, totals, prefix, games, busy) -> ShopOutcome:
        channel_id = getattr(channel, "id", None)
        # The same account in two profiles, and two accounts in one channel, take turns.
        if self.active or not self.turns.take(self, ("user", self._own_id() or self.key), ("channel", channel_id)):
            return ShopOutcome("skipped", "the shop is open for another account or run")
        run = self._run_now = _Run(channel, channel_id, tuple(str(name) for name in own_names or () if name),
                                   settings, prefix or "$", totals, games, busy, self._monotonic())
        self._queue = asyncio.Queue()
        reason, failure, text = "", False, ""
        try:
            reason = await asyncio.wait_for(self._work(run), timeout=self.deadline)
        except _Stop as stop:
            reason, failure, text = stop.reason, stop.failure, stop.text
        except asyncio.CancelledError:
            self._unclear(run)
            raise
        except asyncio.TimeoutError:
            reason, failure = "it did not finish within {:.0f} s ({})".format(self.deadline, self.state), True
            self._unclear(run)
        except Exception as exc:
            reason, failure = "error: {}".format(type(exc).__name__), True
            self._unclear(run)
        finally:
            await self._answer_no(run)
            self._run_now = None
            self._queue = None
            self.state = IDLE
            self.turns.leave(self)
        return self._finish(run, reason, failure, text)

    def _unclear(self, run):
        """A press may have gone through unseen: the stock is unknown until the next $tu or game result."""
        if self._state().get("pending"):
            run.totals.set_total(SPHERES, None, SOURCE_UPGRADE)

    def _finish(self, run, reason, failure, text) -> ShopOutcome:
        bought = tuple(run.bought)
        later = ""
        if failure:
            failures = 1 if bought else self._failures() + 1
            step = self.failure_steps[min(failures, len(self.failure_steps)) - 1]
            self._put(failures=failures, retry_at=(self._clock() + datetime.timedelta(seconds=step)).isoformat())
            later = " Next try in {} min.".format(int(step // 60))
        elif bought or self.levels():
            self._put(failures=0, retry_at=None)
        words = " Bot said: «{}»".format(log_reply_text(text, 300)) if text else ""
        if bought:
            names = {}
            for perk, level, _price in bought:
                names.setdefault(perk, []).append(level)
            done = ", ".join("perk {} is now level {}".format(perk, max(levels)) for perk, levels in names.items())
            line = "Shop: {} ({:,} spheres){}.".format(
                done, sum(price for _perk, _level, price in bought), " — " + reason if reason else "")
            self._log(line + later + words, "WARN" if failure else "SUCCESS")
            outcome = ShopOutcome("upgraded", reason, bought, text)
        elif failure:
            self._log("Shop stopped: {}.{}{}".format(reason, later, words), "WARN")
            outcome = ShopOutcome("stopped", reason, bot_text=text)
        else:
            outcome = ShopOutcome("read", reason)
        self.show(run.settings, run.totals.spheres)
        return outcome

    async def _work(self, run) -> str:
        """Open the shop and buy what the stock covers; returns why it ended (_Stop: early)."""
        await self._open(run)
        goal = None
        while True:
            self._catch_up(run)
            following = next_goal(run.card.levels, run.settings.perks, run.settings.save_up)
            if following is None:
                await self._confirm(run)
                return nothing_left(run.card.levels, run.settings.perks)
            if goal is None or following.perk != goal.perk or not run.settings.save_up:
                goal = following  # a new goal starts only when the stock covers all of it
                free = self._free(run)
                if free < goal.cost:
                    await self._confirm(run)
                    return "saving for perk {}: {:,} of {:,} spheres".format(goal.perk, max(0, free), goal.cost)
            await self._buy(run, following)
            if not await self._wait(random.uniform(*self.between_presses)):
                raise _Stop("paused or stopping", failure=False)
            if self._monotonic() - run.started >= self.run_seconds:
                raise _Stop("the rest follows in the next run", failure=False)

    def _catch_up(self, run):
        """What happened to the card since the last look: a level the player bought on it counts as theirs."""
        while not self._queue.empty():
            event = self._queue.get_nowait()
            card = self._edited(run, event) if event.kind == "edit" else None
            if card is None or not any(level > run.card.levels.get(perk, level) for perk, level in card.levels.items()):
                continue
            self._bought_by_hand(run.card, card, run.totals)
            run.card = card
            self._remember(card)

    @staticmethod
    def _edited(run, event) -> Optional[ShopCard]:
        # An edit may leave out what did not change (author, flags); the press needs them.
        return parse_shop_card({**run.card.data, **event.data})

    def _free(self, run) -> int:
        stock = run.totals.spheres
        if stock is None:
            raise _Stop("the sphere stock is not known; it is read from the next $tu", failure=False)
        return stock - run.settings.keep

    def _hold(self, run):
        """Checked before anything that spends."""
        if run.hand:
            raise _Stop("you are using the shop yourself", failure=False)
        reason = run.busy() or run.games()
        if reason:
            raise _Stop("became busy ({})".format(reason), failure=False)

    # -- the card --------------------------------------------------------------
    async def _open(self, run):
        """Send $shop and read this account's card."""
        self.state = OPENING
        run.card = None
        run.seen_text, run.seen_data = "", None
        self._drop_queued()
        receipt = await self._send(run.channel, run.prefix + "shop")
        if not receipt:
            raise _Stop("$shop could not be sent", failure=False)
        run.sent_ids.add(getattr(receipt, "id", None))
        until = self._monotonic() + self.card_timeout
        doubtful = False
        while True:
            event = await self._next(until)
            if event is None:
                if doubtful:
                    raise _Stop("somebody else opened the shop at the same moment")
                if run.seen_data is not None:
                    self._log("Shop: the answer to $shop was not understood: {}".format(outline(run.seen_data)), "WARN")
                raise _Stop("no shop card that can be read came for $shop", text=run.seen_text)
            if event.kind == "refused" and event.message_id in run.sent_ids:
                raise _Stop("the game bot refused $shop (⛔)")
            if event.kind != "message" or not self._after_ours(run, event.message_id):
                continue
            card = parse_shop_card(event.data)
            whose = self._whose(event.data, run.sent_ids, run.own_names)
            if whose is False:
                continue
            if card is None:
                if whose or is_ephemeral(event.data) or component_rows(event.data)[0]:
                    run.seen_text, run.seen_data = message_text(event.data), event.data
                    if whose and looks_like_refusal(run.seen_text):
                        raise _Stop("the game bot refused $shop", text=run.seen_text)
                continue
            if whose is None and self._monotonic() - self._foreign.get(run.channel_id, -1e9) < FOREIGN_SHOP_SECONDS:
                doubtful = True
                continue
            break
        self._take_card(run, card)

    def _take_card(self, run, card):
        """A fresh card is right, whatever was remembered."""
        state = self._state()
        pending = state.get("pending") or {}
        before = self.levels()
        run.card = card
        risen = [perk for perk, level in card.levels.items() if level > before.get(perk, level) and perk != pending.get("perk")]
        self._remember(card)
        self._put(pending=None)
        if card.levels != before:
            self._log("Shop levels: {}.{}".format(
                _perks_text(card.levels),
                " Not readable: perk {}.".format(", ".join(map(str, card.unread))) if card.unread else ""), "INFO")
        if card.stock is not None:
            run.totals.set_total(SPHERES, card.stock, SOURCE_UPGRADE)
        elif risen and before:
            # Bought elsewhere since the last look, perhaps after the stock was read.
            run.totals.set_total(SPHERES, None, SOURCE_UPGRADE)

    def _remember(self, card):
        state = self._state()
        own_id = self._own_id()
        levels = {str(perk): level for perk, level in {**self.levels(), **card.levels}.items()}
        if levels != state.get("levels") or (own_id and own_id != state.get("user")):
            self._put(levels=levels, user=own_id or state.get("user"), read_at=self._clock().isoformat())

    def _whose(self, data, sent_ids, own_names) -> Optional[bool]:
        """True: ours; False: another player's; None: the message does not say."""
        if is_ephemeral(data):
            return True
        own_id = self._own_id()
        reference, caller = reference_id(data), caller_id(data)
        if reference is not None:
            return reference in sent_ids
        if own_id and caller is not None:
            return caller == own_id
        rows, _loose = component_rows(data)
        heading = [str(data.get("content") or ""), embed_text(data)[:120]]
        for row in rows:
            if row.button is not None:
                break
            heading.append(row.text)
        heading = "\n".join(part for part in heading if part)
        mentioned = {str(user.get("id")) for user in data.get("mentions") or () if isinstance(user, dict)}
        mentioned.update(re.findall(r"<@!?(\d+)>", heading))
        if own_id and mentioned:
            return own_id in mentioned
        folded = heading.casefold()[:200]
        if any(re.search(r"(?<!\w)" + re.escape(name.casefold()) + r"(?!\w)", folded) for name in own_names):
            return True
        if is_question(heading) and _LED_BY_RE.match(heading):
            return False
        return None

    @staticmethod
    def _after_ours(run, message_id) -> bool:
        sent = [item for item in run.sent_ids if isinstance(item, int)]
        return not (isinstance(message_id, int) and sent and message_id <= max(sent))

    # -- one level ---------------------------------------------------------------
    async def _buy(self, run, goal):
        perk, level = goal.perk, goal.level
        price = price_of(level + 1)
        row = run.card.rows[perk]
        self._hold(run)
        if not row.pressable:
            raise _Stop("the button of perk {} is greyed out at level {}".format(perk, level))
        if row.price is not None and row.price != price:
            raise _Stop("the card asks {:,} for level {} of perk {}, not {:,}".format(row.price, level + 1, perk, price))
        if self._free(run) < price:
            raise _Stop("the spheres do not cover level {} of perk {}".format(level + 1, perk), failure=False)
        self.state = PRESSING
        run.seen_text, run.seen_data = "", None
        # Written first: whatever happens from here on, the next run looks at the shop before it presses.
        self._put(pending={"perk": perk, "from": level, "price": price, "at": self._clock().isoformat()})
        sent = None
        try:
            sent = await asyncio.wait_for(
                self._press_button(run.channel, run.card.data, row.custom_id), timeout=self.press_timeout)
        except Exception as exc:
            self._log("Shop: the press was not confirmed ({}); looking for its result.".format(type(exc).__name__), "DEBUG")
        if sent is False:
            self._put(pending=None)
            raise _Stop("paused before the press", failure=False)
        problem, words = await self._result(run, perk, level, price)
        if problem is None:
            return
        # Not proven. One look at the shop decides; nothing is pressed again before it.
        await self._answer_no(run)
        if says_not_enough(words):
            run.totals.set_total(SPHERES, None, SOURCE_UPGRADE)
        try:
            await self._open(run)
        except _Stop:
            run.totals.set_total(SPHERES, None, SOURCE_UPGRADE)
            raise _Stop(problem + ", and the shop could not be read afterwards", text=words)
        now = run.card.levels.get(perk)
        if now is not None and now > level:
            self._count(run, perk, level, now)
            if problem == NO_RESULT and now == level + 1:
                return
        raise _Stop("{} (perk {}, level {})".format(problem, perk, level + 1), text=words)

    def _count(self, run, perk, old, new):
        """Levels that are proven: once each, at the table's price."""
        for level in range(old + 1, new + 1):
            run.bought.append((perk, level, price_of(level)))
            if run.card.stock is None:
                run.totals.add(SPHERES, -price_of(level), SOURCE_UPGRADE)
            self._log("Shop perk {}: level {} bought for {:,} spheres.".format(perk, level, price_of(level)), "INFO")

    def _proven(self, run, perk, level, card=None):
        """Level ``level + 1`` is there; the card in hand follows."""
        if card is None:
            rows = dict(run.card.rows)
            old = rows[perk]
            rows[perk] = PerkRow(perk, level + 1, old.custom_id, level + 1 < MAX_LEVEL and old.pressable, None)
            card = ShopCard(run.card.message_id, run.card.channel_id, rows, run.card.unread, None, run.card.data)
            run.card_shows_result = False
        else:
            run.card_shows_result = True
        run.card = card
        if card.stock is not None:
            run.totals.set_total(SPHERES, card.stock, SOURCE_UPGRADE)
        self._remember(card)
        self._put(pending=None)

    async def _result(self, run, perk, level, price) -> Tuple[Optional[str], str]:
        """Wait for proof of one press: ``(None, "")`` when the level is there, else ``(problem, words)``."""
        until = self._monotonic() + self.result_timeout
        answered = False
        unclear = ""
        while True:
            event = await self._next(until)
            if event is None:
                if unclear:
                    return "the game bot's answer was not understood", unclear
                return NO_RESULT, run.seen_text
            if event.kind == "refused":
                if event.message_id == run.card.message_id or (answered and event.message_id in run.sent_ids):
                    return "the game bot refused (⛔)", run.seen_text
                continue
            if event.kind == "ack":
                # On the card, or after a question on the Y or the command. A card that shows its new
                # level is the better proof, and a late ✅ of the press before proves nothing.
                ours = event.message_id == run.card.message_id or (answered and event.message_id in run.sent_ids)
                if ours and event.message_id not in run.used_ticks and not run.card_shows_result:
                    run.used_ticks.add(event.message_id)
                    self._proven(run, perk, level)
                    self._count(run, perk, level, level + 1)
                    return None, ""
                continue
            if event.kind == "edit":
                whose, card = True, self._edited(run, event)
            else:
                whose = self._whose(event.data, run.sent_ids | {run.card.message_id}, run.own_names)
                card = parse_shop_card(event.data)
            if whose is False:
                continue
            if card is not None:
                same_rest = all(perk == other or card.levels.get(other, old) == old for other, old in run.card.levels.items())
                now = card.levels.get(perk)
                if now is None or now <= level or (whose is None and not same_rest):
                    continue
                self._proven(run, perk, now - 1, card)
                self._count(run, perk, level, now)
                if now > level + 1:
                    raise _Stop("perk {} rose by {} levels with one press".format(perk, now - level))
                return None, ""
            words = message_text(event.data)
            if whose and names_new_level(words, perk, level):
                self._proven(run, perk, level)
                self._count(run, perk, level, level + 1)
                return None, ""
            if is_question(words) and (whose or question_problem(words, perk, level, price) is None):
                run.question_open = True
                problem = "it came twice" if answered else question_problem(words, perk, level, price)
                if problem:
                    return "the question was not answered with yes: " + problem, words
                self.state = ANSWERING
                if not await self._wait(random.uniform(*self.answer_delay)):
                    raise _Stop("paused or stopping before the answer", failure=False)
                self._hold(run)
                self._drop_queued(only="ack")
                answer = await self._send(run.channel, "Y")
                if not answer:
                    return "the question could not be answered", words
                run.question_open = False
                answered = True
                run.sent_ids.add(getattr(answer, "id", None))
                until = self._monotonic() + self.result_timeout
                continue
            run.seen_text, run.seen_data = words, event.data
            if not whose:
                continue
            if says_not_enough(words) or looks_like_refusal(words):
                return "the game bot refused", words
            if _levels_named(words) and max(_levels_named(words)) <= level:
                continue  # a late word about a level that is already counted
            if words.strip():
                unclear = words
                until = min(until, self._monotonic() + self.grace)
            else:
                self._log("Shop: an answer without text: {}".format(outline(event.data)), "WARN")

    async def _confirm(self, run):
        """After a run whose last level only a ✅ or a text proved, one look at the shop."""
        if not run.bought or run.card_shows_result or run.busy():
            return
        expected = run.card
        try:
            await self._open(run)
        except _Stop as stop:
            run.card = expected
            self._log("Shop: the levels could not be read after the upgrade ({}).".format(stop.reason), "DEBUG")
            return
        if any(run.card.levels.get(perk, level) < level for perk, level in expected.levels.items()):
            run.totals.set_total(SPHERES, None, SOURCE_UPGRADE)
            raise _Stop("the shop shows a lower level than its answers did")

    async def _answer_no(self, run):
        """Close an open question that is not wanted (never one the player answered)."""
        if not run.question_open:
            return
        run.question_open = False
        try:
            await self._send(run.channel, "n")
        except Exception:
            pass

    # -- the queue -------------------------------------------------------------------
    async def _next(self, until) -> Optional[_Event]:
        while True:
            left = until - self._monotonic()
            if left <= 0:
                return None
            try:
                return await asyncio.wait_for(self._queue.get(), timeout=min(left, 0.5))
            except asyncio.TimeoutError:
                continue

    def _drop_queued(self, only=None):
        """Forget events from before the next step (they cannot be its result)."""
        kept = []
        while not self._queue.empty():
            event = self._queue.get_nowait()
            if only is not None and event.kind != only:
                kept.append(event)
        for event in kept:
            self._queue.put_nowait(event)


NO_RESULT = "no result was seen for the press"

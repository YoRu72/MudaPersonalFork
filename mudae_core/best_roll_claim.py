"""«Claim the best roll when nothing meets the minimum» (``claim_best_when_nothing_qualifies``).

When a round of rolls of a profile (the main and its alts, or a single
account) has no roll that the normal rules would claim, the app may claim the
highest-value roll that is still claimable. Off by default.

A roll's claim button stays usable for ``CLAIM_WINDOW_SECONDS`` (45 s) after
the roll appeared; ``CLAIM_SAFETY_MARGIN_SECONDS`` (6 s) is kept for the click
and its delay, so a roll's «last moment» is 39 s after it appeared. A batch at
6-9 s per roll outlives that many times over, so waiting for the end of the
batch loses the best roll. The decision is made in time instead:

- the best live roll of the round is held (highest kakera, ties to the newest);
  a later roll that beats it takes its place at once;
- at the held roll's last moment, with N rolls of the round still to come (the
  batch's unsent rolls of every account of the profile, plus an announced Auto
  $rolls / $us extension) and the held roll at least as good as M of the
  round's rolls so far (itself included): claim it when N <= M, let it go when
  N > M. N > M means a roll still to come beats it with a chance above one
  half (N / (N + M) for rolls that come in any order); then the next best
  live roll is held and the same test runs at its own last moment;
- when nobody of the profile rolls any more (and a short settle), the best live
  roll is claimed;
- in the last round before the claim reset the claim reset itself is a last
  moment too: a click after it would use the NEXT claim, so nothing is clicked
  later than ``CLAIM_SAFETY_MARGIN_SECONDS`` before it and only rolls that come
  before it count in N.

(On random values this takes the batch's best roll about 55 % of the time for a
22-roll batch at 6 s per roll, against about 31 % when waiting for the end.)

«Last round» («Only the last round before the claim reset»): no later batch
of an account of the profile is CERTAIN to finish before the claim reset. A
later batch is certain when its start (the account's next roll reset, read
from $tu; unknown = at the latest one roll interval from now) plus its length
(rolls x roll speed + the batch overhead) plus ``BATCH_SAFETY_SECONDS`` (2 min
for $tu, $mk, the stagger and timing variation) is before the claim reset. So
when a later batch only might make it, this round is the last chance and the
claim is used rather than lost. An unknown claim reset is not «last»: the
driver asks $tu for it and decides again.

The feature stands down for the whole round as soon as one roll qualified
under the normal rules (or any account of the profile claimed a character in
the round): it never fires while a qualifying claim is still possible. A roll
that meets the roller's rules but that the roller cannot take (no claim and no
$rt it would use, key mode kakera only) does not stand the round down: it is a
candidate like any other, for an account of the profile that has a claim.

One decision per round: ``step`` returns ``claim`` once, then the round waits
for ``finish``. Outside the last round that is the round's only claim. In the
last round, after a claim the round may stay open (``finish(keep_open=True)``)
for every other account of the profile that still has a free claim: each takes
the next best live roll by the same rule, never a card already taken, so the
profile ends the hour with as many claims used as it has.

Who claims (``rank_claimers``, the hand-off order of ``alt_roll_claim``): the
roller, then the main, then the alts in order; every free claim before any
$rt (``claims_first``). $rt: only when no account of the profile can claim
normally may one account take the best roll with its $rt, and only by its own
$rt settings: «Minimum Value for $rt» set (above 0) and the roll worth at
least that, «Use $rt Automatically» on, its $rt available, and «Private
Restore» kept (then only the roller itself). With «Minimum Value for $rt» at 0
nothing changes: never $rt. $rt and the claim after it need time (the $rt,
Mudae's ✅, the click), so while only $rt can take the round's best roll it is
decided ``RESTORE_LEAD_SECONDS`` earlier, and an $rt is not started with less
than ``RESTORE_MIN_SECONDS`` left before the roll's deadline.

Pure logic (no Discord); ``mudae_bot.py`` wires it.
"""

import datetime
import threading

SETTING = "claim_best_when_nothing_qualifies"
WHEN_SETTING = "claim_best_when"
FLOOR_SETTING = "claim_best_min_kakera"

CLAIM_WINDOW_SECONDS = 45
CLAIM_SAFETY_MARGIN_SECONDS = 6
# After the last batch of the profile ends, wait this long for another account
# of the profile to start its batch (an alt asked to roll for its main).
ROUND_SETTLE_SECONDS = 3.0
# How often the round driver looks at the round.
DRIVER_STEP_SECONDS = 0.5
# $rt then the claim: the command, Mudae's ✅ (waited for up to 6 s) and the click.
RESTORE_LEAD_SECONDS = 10.0
RESTORE_MIN_SECONDS = 8.0
# «Last round»: a later batch counts only when it is planned to end this long before the claim reset.
BATCH_SAFETY_SECONDS = 120.0
# Rolls reset every hour: an unknown next roll reset is at the latest this far ahead.
ROLL_INTERVAL_MINUTES = 60
# An Auto $rolls / $us extension announced at the end of a batch keeps the round open this long.
EXTENSION_WAIT_SECONDS = 90.0
# Its first roll is expected this long after the announcement ($tu, the item, the stagger).
EXTENSION_START_SECONDS = 30.0
# A round decided while rolls were still coming (claimed at a roll's last moment, or stood down)
# keeps the rest of that batch: a roll within this many seconds of the previous one joins it
# (no second round, no second claim from the same batch).
ROUND_GAP_SECONDS = 20.0

WHEN_LAST_ROUND = "last round"
WHEN_EVERY_ROUND = "every round"
WHENS = (WHEN_LAST_ROUND, WHEN_EVERY_ROUND)
DEFAULT_WHEN = WHEN_LAST_ROUND
WHEN_CHOICES = {
    WHEN_LAST_ROUND: "Only the last round before the claim reset",
    WHEN_EVERY_ROUND: "Every round",
}

OPEN = "open"
CLAIMING = "claiming"
DONE = "done"


def normalize_when(value):
    text = str(value or "").strip().lower().replace("_", " ")
    if text in (WHEN_EVERY_ROUND, "every", "always"):
        return WHEN_EVERY_ROUND
    return DEFAULT_WHEN


def normalize_floor(value):
    try:
        number = int(value)
    except (TypeError, ValueError):
        return 0
    return max(0, min(number, 1_000_000_000))


def validate_best_roll_settings(data):
    data = data or {}
    errors = []
    value = data.get(WHEN_SETTING, DEFAULT_WHEN)
    text = str(value or "").strip().lower().replace("_", " ")
    if text and text not in WHENS:
        errors.append("«Claim the best roll» timing must be «{}» or «{}».".format(*WHENS))
    floor = data.get(FLOOR_SETTING, 0)
    if floor not in (None, ""):
        try:
            if int(floor) < 0:
                raise ValueError
        except (TypeError, ValueError):
            errors.append("«Claim the best roll» minimum must be a whole number of at least 0.")
    return errors


def claim_deadline(appeared_at, window=CLAIM_WINDOW_SECONDS, margin=CLAIM_SAFETY_MARGIN_SECONDS):
    """The last moment a click may still be started for a roll (monotonic seconds)."""
    return float(appeared_at) + float(window) - float(margin)


def reset_clock(moment):
    """HH:MM of a UTC datetime in local time (the log's clock)."""
    try:
        return moment.astimezone().strftime("%H:%M")
    except Exception:
        return "?"


def _as_timedelta(value):
    if isinstance(value, datetime.timedelta):
        return value
    try:
        return datetime.timedelta(seconds=float(value or 0))
    except (TypeError, ValueError):
        return datetime.timedelta(0)


def claim_reset_unknown(claim_resets, now):
    """No account of the profile knows a claim reset still ahead: ask $tu (``now`` a UTC datetime)."""
    return not any(value is not None and value > now for value in (claim_resets or ()))


def final_round_check(*, now, claim_reset_at, next_batches, roll_interval_minutes=ROLL_INTERVAL_MINUTES,
                      safety_seconds=BATCH_SAFETY_SECONDS, clock=reset_clock):
    """``(last, why)``: is this the last round before the claim reset, and the plain reason.

    ``now`` and ``claim_reset_at`` are UTC datetimes. ``next_batches``: one
    ``(label, start, length)`` (or ``(start, length)``) per account of the
    profile that will roll again: ``start`` its next roll reset (None:
    unknown, then at the latest ``roll_interval_minutes`` from now; in the
    past: now), ``length`` a timedelta or seconds. Last = no later batch is
    certain to finish ``safety_seconds`` before the claim reset.
    """
    if claim_reset_at is None or now is None or claim_reset_at <= now:
        return False, "the claim reset time is not known yet"
    safety = datetime.timedelta(seconds=float(safety_seconds))
    latest_start = now + datetime.timedelta(minutes=float(roll_interval_minutes))
    for batch in next_batches or ():
        if len(batch) >= 3:
            label, start, length = batch[0], batch[1], batch[2]
        else:
            label, (start, length) = "", batch
        start = latest_start if start is None else max(start, now)
        finish = start + _as_timedelta(length)
        if finish + safety < claim_reset_at:
            who = str(label or "an account of this profile")
            return False, "not the last round: {} rolls again at {}, before the claim reset at {}".format(
                who, clock(start), clock(claim_reset_at))
    return True, "last chance before the reset at {}".format(clock(claim_reset_at))


def is_last_round(*, now, claim_reset_at, next_batches, **options):
    """Will no further roll batch of the profile surely finish before the claim reset? (``final_round_check``)"""
    return final_round_check(now=now, claim_reset_at=claim_reset_at, next_batches=next_batches, **options)[0]


def seconds_per_roll(roll_speed, use_slash_rolls=False):
    """The pause between two rolls of a batch (as the batch loop waits it)."""
    try:
        speed = float(roll_speed or 0)
    except (TypeError, ValueError):
        speed = 1.0
    if use_slash_rolls:
        speed = max(2.0, speed)
    return max(0.5, speed + 0.15)


class RollsToCome:
    """Rolls of one account still to come in this round: ``count`` of them, the first in ``starts_in``
    seconds, then one every ``every`` seconds."""

    __slots__ = ("count", "every", "starts_in")

    def __init__(self, count, every, starts_in=0.0):
        try:
            self.count = max(0, int(count or 0))
        except (TypeError, ValueError):
            self.count = 0
        self.every = max(0.1, float(every or 1.0))
        self.starts_in = max(0.0, float(starts_in or 0.0))

    def before(self, seconds):
        """How many of them come within ``seconds`` (None: all)."""
        if seconds is None:
            return self.count
        if seconds < self.starts_in:
            return 0
        return min(self.count, int((float(seconds) - self.starts_in) // self.every) + 1)


def rolls_to_come(items, within=None):
    """All rolls of the round still to come (``within`` seconds from now, None: all)."""
    return sum(item.before(within) for item in items or ())


def worth_waiting(best_kakera, seen_values, to_come):
    """``(wait, beaten)`` at the held roll's last moment: ``beaten`` = this round's rolls so far it is
    at least as good as (itself included); wait (let it go) only when more rolls are to come than that."""
    try:
        best = int(best_kakera or 0)
    except (TypeError, ValueError):
        best = 0
    beaten = max(1, sum(1 for value in seen_values or () if value <= best))
    try:
        coming = max(0, int(to_come or 0))
    except (TypeError, ValueError):
        coming = 0
    return coming > beaten, beaten


def rank_claimers(roller_key, main_key, alt_keys, kinds):
    """Who is asked to take the round's best roll, in turn (the hand-off order).

    ``kinds[key]``: ``alt_roll_claim.CLAIM`` (a free claim), ``RESTORE``
    (only its own $rt, allowed by its own settings) or None. The roller, then
    the main, then the alts in order; every free claim before any $rt."""
    from mudae_core import alt_roll_claim as _arc
    order = claimer_order(roller_key, main_key, alt_keys)
    kinds = kinds or {}
    return [key for key in _arc.claims_first(order, kinds) if kinds.get(key) in (_arc.CLAIM, _arc.RESTORE)]


def claimer_order(roller_key, main_key, alt_keys):
    """Who is asked to claim: the roller, then the main, then the alts in order."""
    order = []
    for key in [roller_key, main_key, *list(alt_keys or ())]:
        if key is not None and key not in order:
            order.append(key)
    return order


def choose_claimer(order, why_not):
    """The first account in ``order`` that may claim now (``why_not(key)`` → None), or None."""
    for key in order:
        try:
            reason = why_not(key)
        except Exception:
            reason = "could not be checked"
        if reason is None:
            return key
    return None


# Why an account may not take the round's best roll with $rt.
RT_MIN_UNSET = "«Minimum Value for $rt» is 0"
RT_TOO_LATE = "too late in the roll's claim window for $rt"


def restore_blocker(*, rt_min_kakera, kakera, auto_rt_enabled, rt_available, rt_only_self_rolls,
                    own_roll, rt_in_flight=False):
    """Why this account may not claim the best roll with its $rt, or None.

    Its normal claim is already known to be spent. ``rt_min_kakera`` is the
    account's explicit «Minimum Value for $rt»: 0 means never $rt here (the
    fallback to «Minimum Value to Claim» does not apply: the roll is below it).
    """
    try:
        minimum = int(rt_min_kakera or 0)
    except (TypeError, ValueError):
        minimum = 0
    if minimum <= 0:
        return RT_MIN_UNSET
    try:
        value = int(kakera or 0)
    except (TypeError, ValueError):
        value = 0
    if value < minimum:
        return "below the $rt minimum of {}".format(minimum)
    if not auto_rt_enabled:
        return "«Use $rt Automatically» is off"
    if not rt_available:
        return "no $rt available"
    if rt_only_self_rolls and not own_roll:
        return "«Private Restore» is on and it is not this account's roll"
    if rt_in_flight:
        return "a $rt is already being sent"
    return None


def choose_restorer(order, why_not):
    """``(key, None)`` of the first account in ``order`` that may $rt now, else ``(None, reason)``.

    The reason shown is the most telling one: the first that is not
    ``RT_MIN_UNSET`` (the setting at 0 explains nothing when another account
    has it set), else ``RT_MIN_UNSET``.
    """
    reasons = []
    for key in order:
        try:
            reason = why_not(key)
        except Exception:
            reason = "could not be checked"
        if reason is None:
            return key, None
        reasons.append(reason)
    telling = [reason for reason in reasons if reason != RT_MIN_UNSET]
    if telling:
        return None, telling[0]
    return None, RT_MIN_UNSET if reasons else "no account is running"


def expiry_lead(*, any_claim, any_restore):
    """How much earlier a candidate counts as expiring: only while $rt is the one way left."""
    return RESTORE_LEAD_SECONDS if (not any_claim and any_restore) else 0.0


def restore_in_time(now, deadline, min_seconds=RESTORE_MIN_SECONDS):
    """Is there still time to send $rt and then click before ``deadline``?"""
    return float(deadline) - float(now) >= float(min_seconds)


class Candidate:
    __slots__ = ("message_id", "card", "kakera", "roller_key", "roller_label", "channel_id", "appeared_at")

    def __init__(self, message_id, card, kakera, roller_key, roller_label, channel_id, appeared_at):
        self.message_id = message_id
        self.card = str(card or "")
        try:
            self.kakera = int(kakera or 0)
        except (TypeError, ValueError):
            self.kakera = 0
        self.roller_key = roller_key
        self.roller_label = str(roller_label or "")
        self.channel_id = channel_id
        self.appeared_at = float(appeared_at)

    @property
    def deadline(self):
        return claim_deadline(self.appeared_at)

    def rank(self):
        return (self.kakera, self.appeared_at)


class Decision:
    """What the driver should do now.

    kind: ``wait`` (nothing yet), ``claim`` (claim ``candidate``), ``let_go``
    (the held ``candidate`` reached its last moment and is let go: ``reason``
    says why), ``below_floor``, ``not_now`` (round over, the policy does not
    allow a claim), ``expired`` (round over, every candidate's window closed),
    ``stand_down`` (a roll qualified normally), ``empty`` (round over, nothing
    to claim), ``idle`` (no open round).
    """

    __slots__ = ("kind", "candidate", "reason")

    def __init__(self, kind, candidate=None, reason=""):
        self.kind = kind
        self.candidate = candidate
        self.reason = reason

    def __repr__(self):
        return "Decision({!r}, {!r})".format(self.kind, getattr(self.candidate, "card", None))


class _Round:
    __slots__ = ("state", "candidates", "qualified", "driver", "quiet_since", "below_floor", "number",
                 "claim_reason", "claimed", "seen", "last_let_go", "claims", "claimers", "taken",
                 "last_roll_at", "absorb_until")

    def __init__(self, number):
        self.number = number
        self.state = OPEN
        self.candidates = {}
        self.qualified = ""
        self.driver = None
        self.quiet_since = None
        self.below_floor = None
        self.claim_reason = ""
        self.claimed = False
        self.seen = []            # the kakera value of every roll of the round (not the qualifying ones)
        self.last_let_go = None   # the last held roll let go at its last moment
        self.claims = 0           # claim actions sent in this round
        self.claimers = []        # the accounts that sent them
        self.taken = set()        # message ids already claimed in this round
        self.last_roll_at = None  # when the round's newest roll appeared
        self.absorb_until = None  # decided mid-batch: later rolls of that batch up to then join this round


class BestRollBoard:
    """Process-wide, thread-safe rounds, one per profile (``profile_id``)."""

    def __init__(self, *, settle_seconds=ROUND_SETTLE_SECONDS):
        self._lock = threading.Lock()
        self._rounds = {}
        self._numbers = {}
        self.settle_seconds = float(settle_seconds)

    def _open(self, profile):
        current = self._rounds.get(profile)
        if current is None or current.state == DONE:
            number = self._numbers.get(profile, 0) + 1
            self._numbers[profile] = number
            current = _Round(number)
            self._rounds[profile] = current
        return current

    def round_number(self, profile):
        with self._lock:
            current = self._rounds.get(profile)
            return current.number if current is not None else 0

    def state(self, profile):
        with self._lock:
            current = self._rounds.get(profile)
            return current.state if current is not None else None

    def claims_made(self, profile):
        """Claim actions already sent in the profile's current round (a reopened last round: above 0)."""
        with self._lock:
            current = self._rounds.get(profile)
            return current.claims if current is not None and current.state != DONE else 0

    def claimers(self, profile):
        with self._lock:
            current = self._rounds.get(profile)
            return list(current.claimers) if current is not None and current.state != DONE else []

    def _claim_driver(self, current, driver_key):
        if current.driver is None and current.state == OPEN:
            current.driver = driver_key
            return True
        return False

    def add(self, profile, candidate, *, floor=0, driver_key=None):
        """Keep a roll that did not qualify. True when the caller must start the round driver."""
        with self._lock:
            current = self._rounds.get(profile)
            if (current is not None and current.state == DONE and current.absorb_until is not None
                    and candidate.appeared_at <= current.absorb_until):
                # The rest of a batch whose round was already decided.
                current.absorb_until = candidate.appeared_at + ROUND_GAP_SECONDS
                return False
            current = self._open(profile)
            if current.state != OPEN:
                return False
            current.seen.append(candidate.kakera)
            current.last_roll_at = max(current.last_roll_at or candidate.appeared_at, candidate.appeared_at)
            if candidate.kakera < normalize_floor(floor):
                best = current.below_floor
                if best is None or candidate.rank() >= best.rank():
                    current.below_floor = candidate
            elif candidate.message_id not in current.taken:
                current.candidates[candidate.message_id] = candidate
            current.quiet_since = None
            return self._claim_driver(current, driver_key)

    def mark_qualified(self, profile, why="a roll met the minimum", *, driver_key=None):
        """A roll qualified under the normal rules (or a character was claimed): stand down this round."""
        with self._lock:
            current = self._open(profile)
            if current.state != OPEN:
                return False
            if not current.qualified:
                current.qualified = str(why or "a roll met the minimum")
            current.quiet_since = None
            return self._claim_driver(current, driver_key)

    def note_claimed(self, profile, why="a character was claimed this round"):
        """Any account of the profile claimed a character: an open round stands down (no new round opens)."""
        with self._lock:
            current = self._rounds.get(profile)
            if current is None or current.state != OPEN:
                return False
            if not current.qualified:
                current.qualified = str(why)
            return True

    def discard(self, profile, message_id):
        with self._lock:
            current = self._rounds.get(profile)
            if current is not None:
                current.candidates.pop(message_id, None)

    def step(self, profile, now, *, rolling, policy_allows, exclude=None, lead=0.0, to_come=None,
             cutoff=None, policy_reason=""):
        """One look at the round. ``exclude(candidate)`` → reason to skip it, or None.

        ``lead``: seconds before its deadline a candidate already counts as
        expiring (``expiry_lead``: only $rt could take it, which needs time).
        ``to_come``: rolls of the round still to come (None: unknown, then a
        held roll is let go while anyone rolls). ``cutoff``: no click may
        start after it (the claim reset of the last round, minus the margin).

        Moves to ``claiming`` itself when it returns ``claim`` (the single
        decision of the round); the caller then calls ``finish``.
        """
        with self._lock:
            current = self._rounds.get(profile)
            if current is None or current.state != OPEN:
                return Decision("idle")
            if current.qualified:
                current.state = DONE
                if rolling:
                    self._absorb_rest(current, now)
                return Decision("stand_down", reason=current.qualified)
            if rolling:
                current.quiet_since = None
            elif current.quiet_since is None:
                current.quiet_since = now
            # Skip what the rules exclude now (claimed by another account, owned, avoided, …).
            if exclude is not None:
                for message_id, candidate in list(current.candidates.items()):
                    try:
                        reason = exclude(candidate)
                    except Exception:
                        reason = "could not be checked"
                    if reason:
                        current.candidates.pop(message_id, None)
            # Rolls at their last moment leave the round; only the held (best) one is decided on.
            ranked = sorted(current.candidates.values(), key=Candidate.rank, reverse=True)
            best = ranked[0] if ranked else None
            best_expiring = False
            lead = max(0.0, float(lead or 0.0))
            for candidate in ranked:
                last_moment = candidate.deadline
                if cutoff is not None:
                    last_moment = min(last_moment, float(cutoff))
                if now >= last_moment - lead:
                    current.candidates.pop(candidate.message_id, None)
                    best_expiring = best_expiring or candidate is best
            if best_expiring:
                if not policy_allows:
                    current.last_let_go = best
                    return Decision("let_go", best, policy_reason or "a claim is not allowed now")
                if rolling and to_come is None:
                    current.last_let_go = best
                    return Decision("let_go", best, "rolls are still coming")
                wait, beaten = worth_waiting(best.kakera, current.seen, to_come)
                if wait:
                    current.last_let_go = best
                    return Decision("let_go", best, waiting_reason(to_come, beaten, len(current.seen)))
                current.state = CLAIMING
                if rolling:
                    self._absorb_rest(current, now)
                return Decision("claim", best, "last moment")
            settled = (not rolling and current.quiet_since is not None
                       and now - current.quiet_since >= self.settle_seconds)
            if not settled:
                return Decision("wait")
            live = sorted(current.candidates.values(), key=Candidate.rank, reverse=True)
            if not live:
                current.state = DONE
                if current.claims:
                    return Decision("empty")
                if current.last_let_go is not None:
                    return Decision("expired", current.last_let_go, WINDOW_CLOSED)
                if current.below_floor is not None:
                    return Decision("below_floor", current.below_floor, "below your floor")
                return Decision("empty")
            if not policy_allows:
                current.state = DONE
                return Decision("not_now", live[0], policy_reason or "not the last round before the claim reset")
            current.state = CLAIMING
            return Decision("claim", live[0], "round over")

    @staticmethod
    def _absorb_rest(current, now):
        current.absorb_until = max(current.last_roll_at or now, now) + ROUND_GAP_SECONDS

    def finish(self, profile, claimed, reason="", *, keep_open=False, claimer=None, message_id=None):
        """After the one claim action of the round (sent or not): the round is done.

        ``keep_open`` (the last round, a claim was sent, another account still
        has a free claim): the round goes on for the next best live roll."""
        with self._lock:
            current = self._rounds.get(profile)
            if current is None or current.state != CLAIMING:
                return False
            current.claimed = current.claimed or bool(claimed)
            current.claim_reason = str(reason or "")
            if claimed:
                current.claims += 1
                if claimer is not None:
                    current.claimers.append(claimer)
                if message_id is not None:
                    current.taken.add(message_id)
                    current.candidates.pop(message_id, None)
            if claimed and keep_open:
                current.state = OPEN
                current.last_let_go = None
                current.below_floor = None
                current.absorb_until = None
            else:
                current.state = DONE
            return True

    def close(self, profile):
        with self._lock:
            current = self._rounds.get(profile)
            if current is not None and current.state == OPEN:
                current.state = DONE

    def is_open(self, profile):
        return self.state(profile) == OPEN


def roller_text(label):
    text = str(label or "")
    return "the main" if text in ("", "main") else text


# Why the round's best roll was not claimed (the end of the one line).
NO_CLAIM = "no account of this profile has a claim now"
WINDOW_CLOSED = "its claim window closed"
EVERY_ROUND = "«Claim the best roll» is set to every round"


def floor_reason(floor):
    return "below your floor of {} ka".format(floor)


def waiting_reason(to_come, beaten, seen):
    """«13 rolls still to come, more than the 9 of 9 rolls so far it matches or beats»."""
    return "{} roll{} still to come, more than the {} of {} roll{} so far it matches or beats".format(
        to_come, "" if to_come == 1 else "s", beaten, seen, "" if seen == 1 else "s")


def claimed_line(card, kakera, why, *, roller=None, restore=False):
    """«Nothing met the minimum this round; claimed the best roll: ⁨X⁩ (N ka) — last chance before the reset at HH:MM»."""
    rolled = ", rolled by {}".format(roller_text(roller)) if roller else ""
    return "Nothing met the minimum this round; claimed the best roll{}: ⁨{}⁩ ({} ka{}){}".format(
        " with $rt" if restore else "", card, kakera, rolled, " — " + why if why else "")


def not_claimed_line(card, kakera, why):
    """«Nothing met the minimum this round; not claiming the best roll: ⁨X⁩ (N ka) — the reason»."""
    return "Nothing met the minimum this round; not claiming the best roll: ⁨{}⁩ ({} ka) — {}".format(
        card, kakera, why)


def let_go_line(card, kakera, why="expired"):
    """The held roll let go at its last moment (a debug line: the round goes on)."""
    return "Best roll so far ⁨{}⁩ ({} ka) let go: {}".format(card, kakera, why)


def claiming_line(card, kakera, roller_label):
    return "nothing met the minimum this round — claiming the best roll, ⁨{}⁩ ({} ka), rolled by {}".format(
        card, kakera, roller_text(roller_label))


def below_floor_line(card, kakera, floor):
    return not_claimed_line(card, kakera, floor_reason(floor))


def not_now_line(card, kakera, why="not the last round before the claim reset"):
    return not_claimed_line(card, kakera, why)


def nobody_line(card, kakera, reason):
    return not_claimed_line(card, kakera, reason)


def restore_claiming_line(card, kakera, roller_label):
    return ("nothing met the minimum this round and no account has a claim — claiming the best roll "
            "with $rt, ⁨{}⁩ ({} ka), rolled by {}").format(card, kakera, roller_text(roller_label))


def restore_claimed_line(card, kakera):
    return "best roll ⁨{}⁩ ({} ka) claimed with $rt".format(card, kakera)


def restore_not_used_line(card, kakera, reason):
    return not_claimed_line(card, kakera, "{}; $rt not used: {}".format(NO_CLAIM, reason))

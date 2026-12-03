"""BEST2: «Claim the best roll when nothing meets the minimum», decided in time.

The owner's request: in the last hour before the claim reset, a round where
nothing meets the minimum should still end with the claim used, on the best
roll that is still alive. Rolls die ~45 s after they appear while a batch at
his roll speed takes minutes (22 rolls in 2-3 min in his log), so waiting for
the end of the batch lost the best roll.

A fake monotonic clock drives one profile's round; ``Sim`` follows
``mudae_bot.drive_best_roll_round`` / ``claim_round_best_roll``: the same
board calls in the same order, with the rolls still to come of the round
(the batch's unsent rolls and an announced $rolls/$us extension). Names, ids
and values are made up; no Discord.
"""

import asyncio
import datetime
import inspect
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from mudae_core import best_roll_claim as brc

ROOT = Path(__file__).resolve().parents[1]
PROFILE = "profile-timing"
UTC = datetime.timezone.utc
NOW = datetime.datetime(2026, 12, 3, 14, 30, tzinfo=UTC)
MINUTE = datetime.timedelta(minutes=1)
ORDER = ["main", "alt 1", "alt 2"]
# A roll's last moment, plus one driver step (the driver looks every half second).
LAST_MOMENT = brc.CLAIM_WINDOW_SECONDS - brc.CLAIM_SAFETY_MARGIN_SECONDS + brc.DRIVER_STEP_SECONDS
# The driver knows about announced extensions only from BEST2 on.
KNOWS_EXTENSIONS = hasattr(brc, "EXTENSION_WAIT_SECONDS")


def call(function, *args, **kwargs):
    """Call with the keyword arguments ``function`` accepts (so the same scenario runs on older code)."""
    accepted = inspect.signature(function).parameters
    return function(*args, **{key: value for key, value in kwargs.items() if key in accepted})


def utc_clock(moment):
    return moment.strftime("%H:%M")


class Sim:
    """One profile: accounts with a claim or not, roll batches on a fake clock, one driver."""

    def __init__(self, *, claims, floor=0, policy=True, final=True, cutoff=None, excluded=None):
        self.t0 = self.now = 1000.0
        self.board = brc.BestRollBoard()
        self.claims = dict(claims)
        self.floor = floor
        self.policy = policy
        self.final = final
        self.cutoff = None if cutoff is None else self.t0 + cutoff
        self.excluded = dict(excluded or {})
        self.rolls = []        # dicts: at, known_from, roller, card, kakera, qualifies, delivered, id
        self.clicks = []       # (claimer, card, at)
        self.decisions = []
        self.used = set()
        self.ids = 0

    def batch(self, roller, cards, *, start=0.0, seconds=None, per_roll=2.0, announced_at=None):
        """``cards``: (name, kakera) or (name, kakera, "qualifies"); ``announced_at``: an extension
        ($rolls/$us) announced at the end of the previous batch (the driver may count it)."""
        step = seconds / len(cards) if seconds else per_roll
        known_from = self.t0 + (announced_at if announced_at is not None else start)
        for index, card in enumerate(cards):
            self.ids += 1
            self.rolls.append({"at": self.t0 + start + index * step, "known_from": known_from, "roller": roller,
                               "card": card[0], "kakera": card[1], "qualifies": len(card) > 2,
                               "delivered": False, "id": self.ids,
                               "extension": announced_at is not None})

    def _known_rolls(self):
        rolls = [roll for roll in self.rolls if not roll["delivered"] and roll["known_from"] <= self.now]
        if not KNOWS_EXTENSIONS:
            # Before BEST2 the driver saw only a batch that was running.
            rolls = [roll for roll in rolls if not roll["extension"] or roll["at"] - 2.5 <= self.now]
        return rolls

    def rolling(self):
        return bool(self._known_rolls())

    def to_come(self):
        rolls = self._known_rolls()
        if self.cutoff is not None:
            rolls = [roll for roll in rolls if roll["at"] < self.cutoff]
        return len(rolls)

    def deliver(self):
        for roll in self.rolls:
            if roll["delivered"] or roll["at"] > self.now:
                continue
            roll["delivered"] = True
            if roll["qualifies"]:
                # the normal rules claim it: the roller's claim is used
                self.claims[roll["roller"]] = False
                self.board.mark_qualified(PROFILE, roll["card"] + " met the claim rules", driver_key=roll["roller"])
            else:
                self.board.add(PROFILE, brc.Candidate(roll["id"], roll["card"], roll["kakera"], roll["roller"],
                                                      roll["roller"], 7, roll["at"]),
                               floor=self.floor, driver_key=roll["roller"])

    def free_claims(self):
        return [key for key in ORDER if self.claims.get(key) and key not in self.used]

    def step(self):
        if call(self.board.claims_made, PROFILE) if hasattr(self.board, "claims_made") else 0:
            # A reopened final round: only accounts with a free claim left take seats.
            if not self.free_claims():
                self.board.close(PROFILE)
                return brc.Decision("idle")
        decision = call(self.board.step, PROFILE, self.now, rolling=self.rolling(), policy_allows=self.policy,
                        exclude=lambda candidate: self.excluded.get(candidate.message_id), lead=0.0,
                        to_come=self.to_come(), cutoff=self.cutoff)
        if decision.kind == "claim":
            candidate = decision.candidate
            order = [candidate.roller_key] + [key for key in ORDER if key != candidate.roller_key]
            free = [key for key in order if self.claims.get(key) and key not in self.used]
            if free:
                chosen = free[0]
                self.used.add(chosen)
                self.claims[chosen] = False
                self.clicks.append((chosen, candidate.card, self.now))
                call(self.board.finish, PROFILE, True, keep_open=self.final and bool(self.free_claims()),
                     claimer=chosen, message_id=candidate.message_id)
            else:
                self.board.finish(PROFILE, False, "nobody has a claim")
        return decision

    def run(self, seconds, step=0.5):
        end = self.now + seconds
        while self.now < end:
            self.deliver()
            decision = self.step()
            if decision.kind not in ("wait", "idle"):
                self.decisions.append((decision, self.now))
            self.now += step
        return self

    def cards(self):
        return [card for _, card, _ in self.clicks]

    def appeared(self, card):
        return next(roll["at"] for roll in self.rolls if roll["card"] == card)


def owner_batch(values, prefix="R"):
    return [("{}{}".format(prefix, index + 1), value) for index, value in enumerate(values)]


class InTimeTests(unittest.TestCase):
    """Point 1: the decision is made while the best roll is still alive."""

    def test_12_roll_batch_of_70_s_best_is_the_2nd(self):
        values = [60, 140, 30, 50, 40, 70, 20, 90, 35, 45, 55, 65]
        sim = Sim(claims={"main": True}).run(0)
        sim.batch("main", owner_batch(values), seconds=70)
        sim.run(120)
        self.assertEqual(sim.cards(), ["R2"])
        # claimed inside its window: at its last moment (39 s after it appeared), not after
        _, _, at = sim.clicks[0]
        self.assertLessEqual(at - sim.appeared("R2"), LAST_MOMENT)

    def test_short_batch_best_arriving_last(self):
        values = [40, 60, 30, 50, 45, 55, 20, 35, 25, 58, 33, 99]
        sim = Sim(claims={"main": True})
        sim.batch("main", owner_batch(values), per_roll=2.0)
        sim.run(60)
        self.assertEqual(sim.cards(), ["R12"])

    def test_long_batch_best_arriving_last_the_rule_takes_the_odds(self):
        # 22 rolls at 6 s (the owner's batch). R3 (90, it beat the held R1) reaches its last moment at
        # 51 s: it matches or beats 9 of the 9 rolls so far and 13 are still to come (13 > 9): let go.
        # R11 (95) at its last moment (99 s) beats 17 of 17 with 5 to come (5 <= 17): claimed. The 22nd
        # (500) comes after that: the price of not waiting for the end (which loses more often, see
        # the module docstring). The rest of the batch joins the decided round: no second claim.
        values = [80, 10, 90, 20, 30, 15, 25, 35, 40, 45, 95, 5, 12, 22, 33, 44, 11, 21, 31, 41, 51, 500]
        sim = Sim(claims={"main": True})
        sim.batch("main", owner_batch(values), per_roll=6.0)
        sim.run(200)
        self.assertEqual(sim.cards(), ["R11"])
        self.assertEqual([(decision.kind, decision.candidate.card) for decision, _ in sim.decisions],
                         [("let_go", "R3"), ("claim", "R11")])
        self.assertEqual(sim.decisions[0][0].reason,
                         "13 rolls still to come, more than the 9 of 9 rolls so far it matches or beats")

    def test_a_later_roll_beats_the_held_best_inside_its_window(self):
        # R1 (100) is held; R4 (150) beats it 17.5 s later: the hold moves to R4, R1 is never claimed.
        values = [100, 20, 30, 150, 25, 35, 15, 45, 10, 40, 5, 50]
        sim = Sim(claims={"main": True})
        sim.batch("main", owner_batch(values), seconds=70)
        sim.run(120)
        self.assertEqual(sim.cards(), ["R4"])
        _, _, at = sim.clicks[0]
        self.assertLessEqual(at - sim.appeared("R4"), LAST_MOMENT)

    def test_exactly_one_claim_when_one_account_has_a_claim(self):
        sim = Sim(claims={"main": True, "alt 1": False})
        sim.batch("main", owner_batch([60, 140, 30, 50, 40, 70, 20, 90, 35, 45, 55, 65]), seconds=70)
        sim.batch("alt 1", owner_batch([80, 20, 85], prefix="A"), start=80, per_roll=3)
        sim.run(200)
        self.assertEqual(len(sim.clicks), 1)

    def test_an_announced_extension_is_worth_waiting_for(self):
        # 5 rolls, then Auto $rolls announces 22 more (the owner's log: about 60 s later).
        sim = Sim(claims={"main": True})
        sim.batch("main", owner_batch([30, 70, 20, 40, 10]), per_roll=6.0)
        sim.batch("main", owner_batch([5] * 10 + [180] + [5] * 11, prefix="X"), start=85, per_roll=2.0,
                  announced_at=24)
        sim.run(220)
        # R2 at its last moment beats 5 of 5 seen with 22 to come: let go; X11 is claimed.
        self.assertEqual(sim.cards(), ["X11"])

    def test_a_small_extension_is_not_worth_losing_the_best_for(self):
        sim = Sim(claims={"main": True})
        sim.batch("main", owner_batch([30, 70, 20, 40, 10, 15, 25, 35]), per_roll=2.0)
        sim.batch("main", owner_batch([5, 6, 7], prefix="X"), start=70, per_roll=2.0, announced_at=16)
        sim.run(150)
        self.assertEqual(sim.cards(), ["R2"])

    def test_the_claim_reset_cuts_the_window(self):
        # Last round: the claim resets 20 s into the batch. A roll claimed after the reset would use the
        # NEXT claim (this one is lost), so the best is claimed before the reset, and only the rolls
        # that come before the reset count as still to come.
        sim = Sim(claims={"main": True}, cutoff=20.0)
        sim.batch("main", owner_batch([30, 90, 20, 40, 10, 15, 25, 35, 45, 50, 55, 60]), per_roll=4.0)
        sim.run(80)
        self.assertEqual(sim.cards(), ["R2"])
        self.assertLessEqual(sim.clicks[0][2], sim.t0 + 20.0)


class SeveralAccountsTests(unittest.TestCase):
    """Point 4: as many claims as the profile has, on the best live rolls, never the same card twice."""

    def test_two_accounts_with_claims_and_three_live_candidates(self):
        sim = Sim(claims={"main": True, "alt 1": True, "alt 2": False})
        sim.batch("main", [("Main Card", 120)], start=0)
        sim.batch("alt 1", [("Alt Card", 90)], start=1)
        sim.batch("alt 2", [("Passed On", 140)], start=2)
        sim.run(20)
        self.assertEqual(sorted(sim.cards()), ["Main Card", "Passed On"])
        self.assertEqual(len(set(sim.cards())), len(sim.cards()))
        # the roller of «Passed On» has no claim: the main (first free claim) takes the best, alt 1 the next
        self.assertEqual([(claimer, card) for claimer, card, _ in sim.clicks],
                         [("main", "Passed On"), ("alt 1", "Main Card")])

    def test_outside_the_final_round_one_claim_per_round(self):
        sim = Sim(claims={"main": True, "alt 1": True}, final=False)
        sim.batch("main", [("A", 120), ("B", 100)], start=0)
        sim.run(20)
        self.assertEqual(sim.cards(), ["A"])

    def test_rank_claimers_reuses_the_hand_off_order(self):
        self.assertTrue(hasattr(brc, "rank_claimers"))
        from mudae_core import alt_roll_claim as arc
        kinds = {"main": arc.RESTORE, "alt 1": arc.CLAIM, "alt 2": arc.CLAIM}
        # the roller first, then the main, then the alts; every free claim before any $rt
        self.assertEqual(brc.rank_claimers("alt 2", "main", ["alt 1", "alt 2"], kinds), ["alt 2", "alt 1", "main"])
        self.assertEqual(brc.rank_claimers("main", "main", ["alt 1"], {"main": None, "alt 1": arc.RESTORE}),
                         ["alt 1"])


class StandDownTests(unittest.TestCase):
    """Already right before BEST2 (kept): a qualifying roll or any claim of the profile stands the round down."""

    def test_qualifying_roll(self):
        sim = Sim(claims={"main": True})
        sim.batch("main", [("Cheap", 30), ("Wished", 10, "qualifies"), ("Cheap 2", 40)], per_roll=2.0)
        sim.run(30)
        self.assertEqual(sim.clicks, [])

    def test_hand_claim(self):
        sim = Sim(claims={"main": True})
        sim.batch("main", [("Cheap", 30), ("Cheap 2", 40)], per_roll=2.0)
        sim.run(2.5)
        self.assertTrue(sim.board.note_claimed(PROFILE, "saw your claim"))
        sim.claims["main"] = False
        sim.run(30)
        self.assertEqual(sim.clicks, [])

    def test_floor_not_met(self):
        sim = Sim(claims={"main": True}, floor=100)
        sim.batch("main", [("Below", 99), ("Also Below", 50)], per_roll=2.0)
        sim.run(30)
        self.assertEqual(sim.clicks, [])
        self.assertEqual([decision.kind for decision, _ in sim.decisions], ["below_floor"])


class LastRoundTests(unittest.TestCase):
    """Point 2: «last round» = no later batch of the profile is CERTAIN to finish before the claim reset."""

    BATCH = datetime.timedelta(seconds=22 * 6 + 5)   # 22 rolls at 6 s and the batch overhead

    def last(self, next_batches, reset_in=20):
        return brc.is_last_round(now=NOW, claim_reset_at=NOW + reset_in * MINUTE, next_batches=next_batches)

    def test_reset_in_20_min_one_more_batch_certain(self):
        self.assertFalse(self.last([(NOW + 10 * MINUTE, self.BATCH)]))

    def test_reset_in_20_min_no_more_batch(self):
        self.assertTrue(self.last([(NOW + 19 * MINUTE, self.BATCH)]))
        self.assertTrue(self.last([]))

    def test_a_batch_that_only_might_finish_in_time_is_not_counted(self):
        # starts at +17 min, planned to end at +19.3 min: timing variation, $tu and $mk before it can push
        # it past the reset at +20 min. It is not certain: this is the last chance, claim now.
        self.assertTrue(self.last([(NOW + 17 * MINUTE, self.BATCH)]))

    def test_unknown_roll_reset_counts_as_the_latest_possible(self):
        # rolls reset every hour: an unknown next roll reset is at the latest in 60 min (after the reset)
        self.assertTrue(self.last([(None, self.BATCH)], reset_in=50))
        # ... but with the claim reset 2 h away a later batch is certain
        self.assertFalse(self.last([(None, self.BATCH)], reset_in=120))

    def test_unknown_claim_reset_is_not_last_and_asks_for_tu(self):
        self.assertFalse(brc.is_last_round(now=NOW, claim_reset_at=None, next_batches=[]))
        self.assertTrue(brc.claim_reset_unknown([None, None], NOW))
        self.assertTrue(brc.claim_reset_unknown([NOW - MINUTE], NOW))      # stale: already passed
        self.assertFalse(brc.claim_reset_unknown([None, NOW + 30 * MINUTE], NOW))

    def test_verdict_says_why(self):
        last, why = brc.final_round_check(now=NOW, claim_reset_at=NOW + 20 * MINUTE,
                                          next_batches=[("alt 1", NOW + 10 * MINUTE, self.BATCH)], clock=utc_clock)
        self.assertFalse(last)
        self.assertEqual(why, "not the last round: alt 1 rolls again at 14:40, before the claim reset at 14:50")
        last, why = brc.final_round_check(now=NOW, claim_reset_at=NOW + 20 * MINUTE, next_batches=[], clock=utc_clock)
        self.assertEqual((last, why), (True, "last chance before the reset at 14:50"))
        last, why = brc.final_round_check(now=NOW, claim_reset_at=None, next_batches=[], clock=utc_clock)
        self.assertEqual((last, why), (False, "the claim reset time is not known yet"))


class LogLineTests(unittest.TestCase):
    """Point 5: one plain line per round, claimed or not, with the reason."""

    def test_claimed_line(self):
        self.assertEqual(brc.claimed_line("Rem", 120, "last chance before the reset at 14:50"),
                         "Nothing met the minimum this round; claimed the best roll: ⁨Rem⁩ (120 ka) — "
                         "last chance before the reset at 14:50")
        self.assertEqual(brc.claimed_line("Rem", 120, "last chance before the reset at 14:50", roller="alt 1"),
                         "Nothing met the minimum this round; claimed the best roll: ⁨Rem⁩ (120 ka, rolled by alt 1) — "
                         "last chance before the reset at 14:50")
        self.assertIn("claimed the best roll with $rt: ⁨Rem⁩", brc.claimed_line("Rem", 120, "x", restore=True))

    def test_not_claimed_lines(self):
        self.assertEqual(brc.not_claimed_line("Rem", 99, brc.floor_reason(100)),
                         "Nothing met the minimum this round; not claiming the best roll: ⁨Rem⁩ (99 ka) — "
                         "below your floor of 100 ka")
        for reason in (brc.NO_CLAIM, brc.WINDOW_CLOSED,
                       "not the last round: alt 1 rolls again at 14:40, before the claim reset at 14:50"):
            self.assertTrue(brc.not_claimed_line("Rem", 99, reason).endswith("— " + reason))


class HookTests(unittest.IsolatedAsyncioTestCase):
    """Point 3 on the real bot wiring (fakes only): which own rolls stand the round down."""

    async def own_roll(self, kakera, **state):
        from tests import test_kakera_snipe_ownership as helper
        from tests.test_kakera_snipe_ownership import _create_test_client, _build_roll_message
        # The bot module the helper runs (another test may have reloaded ``mudae_bot`` since).
        mudae_bot = helper.mudae_bot
        bot, channel = _create_test_client(rolling_enabled=True, enable_reactive_self_snipe_preset=True,
                                           claim_best_when_nothing_qualifies=True, min_kakera=150)
        bot.is_actively_rolling = True
        bot.min_kakera = 150
        bot.current_min_kakera_for_roll_claim = 150
        bot.wishlist = []
        for key, value in state.items():
            setattr(bot, key, value)
        HookTests.next_id = getattr(HookTests, "next_id", 7_731_000) + 1
        message, _ = _build_roll_message(channel, HookTests.next_id, bot.user.id, bot.user.name, client=bot)
        message.embeds[0].description = "Re:Zero\n**{}**<:kakera:1>".format(kakera)
        button = SimpleNamespace(emoji=SimpleNamespace(name="\U0001f496"), disabled=False, custom_id="claim",
                                 click=mock.AsyncMock())
        message.components = [SimpleNamespace(children=[button])]
        channel.fetch_message = mock.AsyncMock(return_value=message)
        mudae_bot._best_roll_board = brc.BestRollBoard()
        self.logs = []
        with mock.patch.object(mudae_bot.BotLogger, "log", side_effect=lambda text, *a, **k: self.logs.append(str(text))), \
                mock.patch.object(mudae_bot, "pause_interruptible_sleep", mock.AsyncMock(return_value=True)):
            try:
                await asyncio.wait_for(bot.events["on_message"](message), 2)
            except asyncio.TimeoutError:
                pass
        board = mudae_bot._best_roll_board
        current = board._rounds.get(bot._account_link.profile_id)
        return current

    async def test_key_mode_roller_without_claim_keeps_its_good_roll_as_a_candidate(self):
        # Key mode, no claim and no $rt: the roller cannot take its 200 ka roll (min 150), so it must not
        # stand the round down; another account of the profile with a claim may take it.
        current = await self.own_roll(200, key_mode=True, claim_right_available=False, rt_available=False)
        self.assertIsNotNone(current, self.logs)
        self.assertEqual(current.qualified, "")
        self.assertEqual([candidate.kakera for candidate in current.candidates.values()], [200])

    async def test_hybrid_panic_minimum_wins(self):
        # Hybrid panic with the final-hour fallback (any value): a 120 ka roll (min 150) meets the panic
        # minimum, so panic claims it and the best-roll round stands down (one decision).
        reset = datetime.datetime.now(UTC) + 30 * MINUTE
        current = await self.own_roll(120, enable_hybrid_panic_claim=True, snipe_ignore_min_kakera_reset=True,
                                      claim_right_available=True, next_claim_reset_at_utc=reset)
        self.assertTrue(current.qualified)

    async def test_hybrid_panic_below_every_minimum_is_a_candidate(self):
        reset = datetime.datetime.now(UTC) + 30 * MINUTE
        current = await self.own_roll(120, enable_hybrid_panic_claim=True, snipe_ignore_min_kakera_reset=False,
                                      claim_right_available=True, next_claim_reset_at_utc=reset)
        self.assertEqual(current.qualified, "")
        self.assertEqual([candidate.kakera for candidate in current.candidates.values()], [120])


class WiringTests(unittest.TestCase):
    def test_driver_wiring(self):
        source = (ROOT / "mudae_bot.py").read_text(encoding="utf-8")
        start = source.index("async def drive_best_roll_round(")
        body = source[start:source.index("async def claim_round_best_roll(")]
        self.assertIn("to_come=", body)
        self.assertIn("cutoff=", body)
        self.assertIn('reason="best-roll-claim-reset-unknown"', source)
        self.assertIn("client._best_roll_extension = ", source)
        claim = source[source.index("async def claim_round_best_roll("):source.index("async def claim_best_roll_here(")]
        self.assertIn("_best_roll.rank_claimers(", claim)
        self.assertIn("keep_open=", claim)


if __name__ == "__main__":
    unittest.main()

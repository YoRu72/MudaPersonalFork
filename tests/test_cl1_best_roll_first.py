"""CL1: a good free roll is never lost to a worse roll of the same batch.

The owner's report: the main («koro») rolled Rui Kamishiro (251 ka, free),
Canute (96, owned), GLaDOS (162, free) and Masked; nobody claimed Rui, and
the profile's other account claimed GLaDOS. Settings: min_kakera 150, Hybrid
Smart Panic Claim on (instant ≥ 300), key mode on, 9 s between rolls.

Two causes, both reproduced here with fakes (made-up names and ids, no
Discord):
1. Hybrid panic deferred every roll below the instant value (300) to the end
   of the batch, even one that met the account's own minimum; a batch at
   9 s per roll outlives Mudae's 45 s claim window, so Rui was gone.
2. The main→alt hand-off offered each roll once: when the alt passed Rui for
   a passing reason (busy a moment), Rui was dropped, and the alt then took
   the worse GLaDOS a few seconds later.
"""

import asyncio
import unittest
from pathlib import Path

from mudae_core import alt_roll_claim as arc
from mudae_core import best_roll_claim as brc

ROOT = Path(__file__).resolve().parents[1]
MAIN, ALT = "profile#main", "profile#alt1"

# The batch of the screenshot: (id, name, kakera, free when rolled)
RUI = {"id": 101, "name": "Rui Kamishiro", "kakera": 251, "free": True}
CANUTE = {"id": 102, "name": "Canute", "kakera": 96, "free": False}
GLADOS = {"id": 103, "name": "GLaDOS", "kakera": 162, "free": True}
MASKED = {"id": 104, "name": "Masked", "kakera": 60, "free": True}
BATCH = [RUI, CANUTE, GLADOS, MASKED]

MIN_KAKERA = 150
INSTANT = 300
ROLL_SECONDS = 9.0


class PureRules(unittest.TestCase):
    def test_hybrid_never_defers_a_roll_that_meets_the_minimum(self):
        self.assertFalse(arc.hybrid_defers_roll(hybrid_window=True, meets_own_minimum=True))
        self.assertTrue(arc.hybrid_defers_roll(hybrid_window=True, meets_own_minimum=False))
        self.assertFalse(arc.hybrid_defers_roll(hybrid_window=False, meets_own_minimum=False))
        self.assertFalse(arc.hybrid_defers_roll(hybrid_window=False, meets_own_minimum=True))

    def test_lines_are_plain_and_name_the_reason(self):
        self.assertIn("meets your minimum (150 ka)", arc.hybrid_claims_now_line("Rui Kamishiro", 251, 150))
        self.assertIn("below your minimum 150 ka", arc.hybrid_keeps_line("Masked", 60, 150))
        self.assertIn("claim window closed 50s", arc.window_closed_line("Rui Kamishiro", 50))
        line = arc.reoffer_line("Rui Kamishiro", 251, "GLaDOS", 162)
        self.assertIn("(251 ka) again before", line)
        self.assertIn("better roll of this batch", line)
        self.assertIn("is busy claiming", arc.kept_open_line("Rui", "alt 1 is busy claiming"))

    def test_transient_reasons(self):
        for reason in ("is busy claiming", "is rolling its own batch", "this account did not see the roll",
                       "no answer in time", "alt 1 is busy claiming"):
            self.assertTrue(arc.is_transient_pass(reason), reason)
        for reason in ("has no claim now", "is paused", "below min kakera (96 < 150 ka)",
                       "is in key mode (kakera only)", "on the avoid list", ""):
            self.assertFalse(arc.is_transient_pass(reason), reason)

    def test_main_busy_claiming_hands_the_next_roll_on(self):
        self.assertIsNone(arc.main_will_not_claim(claim_available=True))
        self.assertEqual(arc.main_will_not_claim(claim_available=True, busy_claiming=True),
                         "the main is claiming another roll of this batch")
        self.assertIsNone(arc.main_will_not_claim(claim_available=True, busy_claiming=True, keeping_for_reset=True))

    def test_open_rolls_better_first_and_window(self):
        rolls = arc.OpenRolls()
        rolls.note(1, card="A", value=251, deadline=39.0)
        rolls.note(2, card="B", value=200, deadline=50.0)
        rolls.note(3, card="C", value=100, deadline=50.0)
        rolls.note(4, card="W", value=10, wish=True, deadline=50.0)
        self.assertEqual([item["message_id"] for item in rolls.better_than(162, now=10.0)], [4, 1, 2])
        self.assertEqual([item["message_id"] for item in rolls.better_than(251, now=10.0)], [4])
        self.assertEqual([item["message_id"] for item in rolls.better_than(162, now=40.0)], [4, 2],
                         "a roll whose window closed is never offered again")
        self.assertNotIn(1, rolls)
        self.assertEqual([item["message_id"] for item in rolls.better_than(
            162, now=10.0, claimable=lambda item: item["message_id"] != 2)], [4])
        self.assertNotIn(2, rolls, "a roll someone took is forgotten")
        self.assertEqual(rolls.better_than(5, now=10.0, exclude=4, claimable=None)[0]["message_id"], 3)

    def test_board_reopen(self):
        board = arc.AltRollBoard()
        self.assertTrue(board.reopen(7, MAIN), "nothing to reopen: free to offer")
        board.open(7, taker_key=ALT, offerer_key=MAIN, offerer_label="the main", card="Rui")
        self.assertFalse(board.reopen(7, MAIN), "a pending offer stays")
        board.taker_pass(7, ALT, "is busy claiming")
        self.assertFalse(board.reopen(7, ALT), "only the offerer reopens")
        self.assertTrue(board.reopen(7, MAIN))
        self.assertIsNone(board.get(7))
        board.open(8, taker_key=ALT, offerer_key=MAIN, offerer_label="the main", card="X")
        board.taker_commit(8, ALT)
        board.taker_finish(8, ALT, False)
        self.assertFalse(board.reopen(8, MAIN), "a failed click is never offered again")


# ---------------------------------------------------------------------------
# 1. Main only: Hybrid panic on the screenshot's batch (fake clock)
# ---------------------------------------------------------------------------

def run_main_batch(*, hybrid_window, claim_available=True, rolls=BATCH, extra_rolls=6, fixed=True,
                   taken_by_other=None):
    """The main's own batch: roll i appears at i*9 s. Returns (claimed card, log).

    ``fixed=False`` replays 6.1.2: in the panic window every roll below the
    instant value (300) waited for the end of the batch.
    ``taken_by_other``: {card id: second} — another player claims it then.
    """
    taken_by_other = dict(taken_by_other or {})
    batch = list(rolls) + [{"id": 200 + n, "name": "Filler %d" % n, "kakera": 30, "free": True}
                           for n in range(extra_rolls)]
    claim = claim_available
    collected = []
    log = []
    appeared = {}

    def free_at(card, now):
        if not card["free"]:
            return False
        taken = taken_by_other.get(card["id"])
        if taken is not None and now >= taken:
            return False
        return now - appeared[card["id"]] <= brc.CLAIM_WINDOW_SECONDS

    for index, card in enumerate(batch):
        now = index * ROLL_SECONDS
        appeared[card["id"]] = now
        if not card["free"]:
            continue
        meets = card["kakera"] >= MIN_KAKERA
        if fixed:
            defers = arc.hybrid_defers_roll(hybrid_window=hybrid_window, meets_own_minimum=meets)
        else:
            defers = hybrid_window and card["kakera"] < INSTANT
        if defers:
            if meets:
                collected.append(card)
            continue
        if meets and claim and free_at(card, now):
            claim = False
            log.append(("claimed", card["name"], now))
    end = len(batch) * ROLL_SECONDS
    for card in sorted(collected, key=lambda c: c["kakera"], reverse=True):
        if not claim:
            break
        if not free_at(card, end):
            log.append(("window closed", card["name"], end))
            continue
        claim = False
        log.append(("claimed", card["name"], end))
    claimed = next((name for what, name, _ in log if what == "claimed"), None)
    return claimed, log


class MainOnlyHybrid(unittest.TestCase):
    def test_reproduced_612_loses_rui_in_the_panic_window(self):
        claimed, log = run_main_batch(hybrid_window=True, fixed=False, taken_by_other={GLADOS["id"]: 19})
        self.assertIsNone(claimed, "6.1.2: Rui waited for the batch end and its window closed")
        self.assertIn(("window closed", "Rui Kamishiro", 90.0), log)

    def test_rui_claimed_at_once_inside_the_panic_window(self):
        claimed, log = run_main_batch(hybrid_window=True, taken_by_other={GLADOS["id"]: 19})
        self.assertEqual(claimed, "Rui Kamishiro")
        self.assertEqual(log[0], ("claimed", "Rui Kamishiro", 0.0))

    def test_rui_claimed_at_once_outside_the_panic_window(self):
        for fixed in (False, True):
            with self.subTest(fixed=fixed):
                claimed, log = run_main_batch(hybrid_window=False, fixed=fixed)
                self.assertEqual(log[0], ("claimed", "Rui Kamishiro", 0.0))

    def test_short_batch_too(self):
        claimed, _ = run_main_batch(hybrid_window=True, extra_rolls=0, taken_by_other={GLADOS["id"]: 19})
        self.assertEqual(claimed, "Rui Kamishiro")

    def test_no_claim_claims_nothing(self):
        claimed, _ = run_main_batch(hybrid_window=True, claim_available=False)
        self.assertIsNone(claimed)


# ---------------------------------------------------------------------------
# 2. Main + alt: the hand-off (AltRollBoard + OpenRolls, as wired in mudae_bot)
# ---------------------------------------------------------------------------

class FakeAccount:
    def __init__(self, key, *, claim=True, busy_for=()):
        self.key = key
        self.claim = claim
        self.busy_for = set(busy_for)  # card ids for which it is busy the first time it is asked


class HandOff:
    """offer_main_rolls_to_alts / offer_one_main_roll / keep_roll_open, one loop, fake clock."""

    def __init__(self, test, *, main_claim, alt, fixed=True):
        self.test = test
        self.board = arc.AltRollBoard()
        self.open = arc.OpenRolls()
        self.main_claim = main_claim
        self.main_busy = False
        self.alt = alt
        self.fixed = fixed
        self.clicks = []
        self.now = 0.0
        self.appeared = {}
        self.taken = set()
        self.log = []

    def claimable(self, card):
        return (card["free"] and card["id"] not in self.taken
                and self.now - self.appeared[card["id"]] <= brc.CLAIM_WINDOW_SECONDS - brc.CLAIM_SAFETY_MARGIN_SECONDS)

    async def judge(self, card):
        reason = None
        if card["id"] in self.alt.busy_for:
            self.alt.busy_for.discard(card["id"])
            reason = "is busy claiming"
        blocker = reason or arc.claim_blocker(claim_available=self.alt.claim, why="min kakera, 1 ka")
        if blocker:
            self.board.taker_pass(card["id"], self.alt.key, blocker)
            return
        if not self.board.taker_commit(card["id"], self.alt.key):
            return
        self.alt.claim = False
        self.clicks.append((self.alt.key, card["name"]))
        self.taken.add(card["id"])
        self.board.taker_finish(card["id"], self.alt.key, True)

    async def offer_one(self, card):
        loop = asyncio.get_running_loop()

        def start(_key):
            loop.create_task(self.judge(card))
            return True

        async def sleep(seconds):
            await asyncio.sleep(seconds)
            return True

        state, _ = await self.board.offer_in_turn(
            card["id"], offerer_key=MAIN, offerer_label="the main", card=card["name"], takers=[self.alt.key],
            start=start, sleep=sleep, decision_timeout=0.5, result_timeout=1.0, step=0.005)
        offer = self.board.get(card["id"])
        reason = getattr(offer, "reason", "")
        if self.fixed and (state == arc.GAVE_UP or (state == arc.PASSED and arc.is_transient_pass(reason))):
            self.open.note(card["id"], card=card["name"], value=card["kakera"],
                           deadline=self.appeared[card["id"]] + brc.CLAIM_WINDOW_SECONDS - brc.CLAIM_SAFETY_MARGIN_SECONDS,
                           payload=card)
            self.log.append(arc.kept_open_line(card["name"], reason))
        else:
            self.open.drop(card["id"])

    async def offer(self, card):
        if self.fixed:
            for item in self.open.better_than(card["kakera"], now=self.now, exclude=card["id"],
                                              claimable=lambda item: self.claimable(item["payload"])):
                self.log.append(arc.reoffer_line(item["card"], item["value"], card["name"], card["kakera"]))
                self.test.assertTrue(self.board.reopen(item["message_id"], MAIN))
                await self.offer_one(item["payload"])
        await self.offer_one(card)

    async def roll(self, card, at):
        """The main's own roll: it claims at once when it can, else the alt is offered it."""
        self.now = at
        self.appeared[card["id"]] = at
        if not card["free"] or card["kakera"] < MIN_KAKERA:
            return
        reason = arc.main_will_not_claim(claim_available=self.main_claim, busy_claiming=self.main_busy)
        if reason is None:
            self.main_claim = False
            self.main_busy = True  # its claim click is being verified
            self.clicks.append((MAIN, card["name"]))
            self.taken.add(card["id"])
            return
        await self.offer(card)

    def run(self, rolls=BATCH, step=ROLL_SECONDS):
        async def go():
            for index, card in enumerate(rolls):
                await self.roll(card, index * step)
        asyncio.run(go())
        return self.clicks


class MainAndAlt(unittest.TestCase):
    def test_reproduced_612_alt_takes_glados_and_rui_is_lost(self):
        flow = HandOff(self, main_claim=False, alt=FakeAccount(ALT, busy_for={RUI["id"]}), fixed=False)
        self.assertEqual(flow.run(), [(ALT, "GLaDOS")], "6.1.2: one claim spent on the worse roll")

    def test_rui_offered_again_before_glados(self):
        flow = HandOff(self, main_claim=False, alt=FakeAccount(ALT, busy_for={RUI["id"]}))
        self.assertEqual(flow.run(), [(ALT, "Rui Kamishiro")])
        self.assertTrue(any("again before" in line and "GLaDOS" in line for line in flow.log))

    def test_alt_free_takes_rui_at_once(self):
        flow = HandOff(self, main_claim=False, alt=FakeAccount(ALT))
        self.assertEqual(flow.run(), [(ALT, "Rui Kamishiro")])

    def test_both_have_claims_best_to_the_first(self):
        flow = HandOff(self, main_claim=True, alt=FakeAccount(ALT))
        self.assertEqual(flow.run(), [(MAIN, "Rui Kamishiro"), (ALT, "GLaDOS")])

    def test_rui_window_closed_glados_is_fine(self):
        # Rolls 40 s apart: Rui's window is over when GLaDOS comes, so GLaDOS may take the claim.
        flow = HandOff(self, main_claim=False, alt=FakeAccount(ALT, busy_for={RUI["id"]}))
        self.assertEqual(flow.run(step=20.0), [(ALT, "GLaDOS")])

    def test_alt_without_claim_takes_nothing(self):
        flow = HandOff(self, main_claim=False, alt=FakeAccount(ALT, claim=False))
        self.assertEqual(flow.run(), [])
        self.assertEqual(len(flow.open.better_than(0, now=0.0)), 0, "«has no claim now» is not offered again")


# ---------------------------------------------------------------------------
# 3. Wiring in mudae_bot.py
# ---------------------------------------------------------------------------

class Wiring(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = (ROOT / "mudae_bot.py").read_text(encoding="utf-8")

    def section(self, start, end):
        return self.source[self.source.index(start):self.source.index(end)]

    def test_hybrid_route(self):
        roll = self.section("hybrid_window = getattr(client, 'enable_hybrid_panic_claim', False) and in_panic_hour",
                            "if best_roll_on():")
        self.assertIn("_alt_claim.hybrid_defers_roll(", roll)
        self.assertIn("is_wl or k_val >= client.current_min_kakera_for_roll_claim", roll)
        self.assertIn("hybrid_claims_now_line", roll)
        self.assertIn("_alt_claim.hybrid_keeps_line(", self.source)

    def test_closed_window_is_said(self):
        collected = self.section("async def handle_collected_mudae_messages", "# Main / Side accounts")
        self.assertIn("roll_age_seconds(msg)", collected)
        self.assertIn("_alt_claim.window_closed_line(", collected)

    def test_claim_character_says_why(self):
        claim = self.section("async def claim_character(", "# Check lock and register")
        for text in ("another claim of this account is still being sent",
                     "this account already handled this roll",
                     "it is offered to another account of this profile",
                     "no claim and no usable $rt now"):
            self.assertIn(text, claim)

    def test_hand_offs_offer_the_better_roll_first(self):
        mirror = self.section("async def offer_main_rolls_to_alts(items):", "async def main_roll_verdict_for_alts")
        self.assertIn("reoffer_better_open_rolls(", mirror)
        self.assertIn("keep_roll_open(", mirror)
        self.assertIn("async with handoff_offer_lock():", mirror)
        self.assertIn("deadline=open_roll_deadline(message)", mirror)
        smart = self.section("async def smart_share_own_roll", "async def alt_would_claim_own_roll")
        self.assertIn("reoffer_better_open_rolls(", smart)
        self.assertIn("keep_roll_open(", smart)
        self.assertIn("own_busy", smart)
        verdict = self.section("async def main_roll_verdict_for_alts", "async def offer_own_roll_to_alts")
        self.assertIn("busy_claiming=", verdict)


if __name__ == "__main__":
    unittest.main()

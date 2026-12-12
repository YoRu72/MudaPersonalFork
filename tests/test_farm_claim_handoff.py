"""A farming account keeps its claim for its farm characters.

The owner's report (profile with a main and alts 1-3, «Alts claim normally»
on, only the main farms «Hatsune Miku»): the main rolled «Krista Lenz»
(522 ka, min kakera 300) while alt 1 had a claim ready. Smart mode ranked the
main first (good for it, it had a claim), so its own real-time claim took the
card and the main was on cooldown when its farm character could come back.

Wanted: a card that is not the farmer's farm character goes to an account of
the profile that does not farm and has a claim ready (the hand-off board);
with none, a wish is still claimed by the farmer and a plain good roll is left
with one line. Farm characters are unchanged. With every account farming
(a single account, or the switch off) nothing changes.

The model follows ``mudae_bot`` (smart_share_own_roll, farm_holds_claim,
judge_alt_roll_for_main) with the real ranking, board and farm rules;
``BotWiring`` checks the bot calls them at those places. Made-up ids.
"""

import asyncio
import unittest
from pathlib import Path

from mudae_core import alt_roll_claim as arc
from mudae_core import farm_claim as farm
from mudae_core.account_roles import effective_farm_enabled, normalize_farm_accounts

ROOT = Path(__file__).resolve().parents[1]
MIKU = "Hatsune Miku"
KRISTA = {"name": "Krista Lenz", "kakera": 522}
FARM_PRESET = {
    "farm_character_enabled": True, "farm_characters": [MIKU], "farm_forcedivorce_before_roll": True,
    "farm_alts_claim_normally": True, "farm_accounts": [1],
}


class Account:
    def __init__(self, index, preset, count, *, claim=True, wishlist=(), min_kakera=300):
        self.index = index
        self.key = "p#{}".format(index)
        self.label = "the main" if index == 1 else "alt {}".format(index - 1)
        self.farming = bool(effective_farm_enabled(preset, index))
        self.farm_characters = list(preset.get("farm_characters") or ())
        self.alts_claim_normally = bool(preset.get("farm_alts_claim_normally", False))
        self.farm_accounts = normalize_farm_accounts(preset.get("farm_accounts"))
        self.count = count
        self.claim = claim
        self.wishlist = list(wishlist)
        self.min_kakera = min_kakera
        self.clicks = []
        self.allowed = set()

    def keeps(self, card):
        return farm.keeps_claim(farming=self.farming, farm_characters=self.farm_characters, card=card["name"])

    def gate(self):
        return farm.profile_has_free_claimer(farm_enabled=self.farming, alts_claim_normally=self.alts_claim_normally,
                                             farm_accounts=self.farm_accounts, account_count=self.count)

    def interest(self, card):
        return arc.card_interest(name=card["name"], wishlist=self.wishlist, kakera=card["kakera"],
                                 min_kakera=self.min_kakera)


class Profile:
    """The accounts of one profile in one channel, with the bot's decision for one roll."""

    def __init__(self, preset, claims, options=None):
        options = options or {}
        count = len(claims)
        self.accounts = [Account(index + 1, preset, count, claim=claim, **options.get(index + 1, {}))
                         for index, claim in enumerate(claims)]
        self.by_key = {acc.key: acc for acc in self.accounts}
        self.lines = []
        self.board = arc.AltRollBoard()

    def __getitem__(self, index):
        return self.accounts[index - 1]

    # --- mudae_bot.farm_holds_claim ---------------------------------------------------
    def guard(self, acc, card, message_id):
        if not acc.keeps(card) or message_id in acc.allowed:
            return None
        other = next((o for o in self.accounts if o is not acc and not o.keeps(card) and o.claim), None)
        wish = False
        if other is None:
            wish = farm.is_wish_reason(acc.interest(card)[1])
        verdict = farm.hold(keeps=True, wish=wish, other_free=other is not None, gate=acc.gate())
        if verdict == farm.KEEP:
            self.lines.append(farm.kept_line(card["name"], card["kakera"], acc.farm_characters))
        return verdict

    def own_path(self, acc, card, message_id):
        """The roller's own claim path (real-time claim): claim_character with its guard."""
        wanted, _ = acc.interest(card)
        if not wanted or not acc.claim or self.board.blocks_claim(message_id, acc.key):
            return
        if self.guard(acc, card, message_id) is not None:
            return
        acc.clicks.append(card["name"])
        acc.claim = False

    # --- mudae_bot.judge_alt_roll_for_main ------------------------------------------
    async def judge(self, acc, message_id, card, why):
        wanted, own_why = acc.interest(card)
        if not why:
            why = own_why
        if not acc.keeps(card) or farm.is_wish_reason(why) or not acc.gate():
            pass
        else:
            self.board.main_pass(message_id, acc.key, farm.HOLD_REASON)
            return
        if not acc.claim:
            self.board.main_pass(message_id, acc.key, "has no claim now")
            return
        if not self.board.main_commit(message_id, acc.key):
            return
        acc.allowed.add(message_id)
        acc.clicks.append(card["name"])
        acc.claim = False
        self.board.main_finish(message_id, acc.key, True)

    # --- mudae_bot.smart_share_own_roll + farm_share_own_roll -----------------------
    async def roll(self, roller_index, card, message_id=1):
        roller = self[roller_index]
        good, whys, can = {}, {}, {}
        for acc in self.accounts:
            good[acc.key], whys[acc.key] = acc.interest(card)
            can[acc.key] = acc.claim
        order = [acc.key for acc in self.accounts]
        ranking = arc.smart_ranking(roller=roller.key, order=order, good=good, can_claim=can, main_key=order[0])
        keeping = {acc.key for acc in self.accounts if acc.keeps(card)}
        if keeping:
            wished = {key for key in keeping if good[key] and farm.is_wish_reason(whys[key])}
            ranking = farm.farm_order(ranking, keeping, wished=wished,
                                      drop_plain=any(self.by_key[key].gate() for key in keeping))
        own_dropped = roller.key in keeping and can[roller.key] and roller.key not in ranking
        if not ranking:
            self.own_path(roller, card, message_id)
            return
        if ranking[0] == roller.key and good[roller.key]:
            if roller.key in keeping:
                roller.allowed.add(message_id)
            self.own_path(roller, card, message_id)
            return
        takers = []
        for key in ranking:
            if key == roller.key and good[key]:
                break
            takers.append(key)
        beside = []
        if roller.index == 1:
            # The main's hand-off runs beside its own handling: its own real-time path may come
            # before the offer is open (only its farm guard keeps it off the card).
            beside.append(True)
            self.own_path(roller, card, message_id)

        async def no_wait(_seconds):
            await asyncio.sleep(0)
            return True

        def start(key):
            if not beside:
                # The roller's own real-time path runs beside the open offer (it must not click).
                beside.append(True)
                self.own_path(roller, card, message_id)
            why = whys[key] if good[key] else next(whys[k] for k in order if good[k])
            asyncio.get_running_loop().create_task(self.judge(self.by_key[key], message_id, card, why))
            return True

        state, _taker = await self.board.offer_in_turn(
            message_id, offerer_key=roller.key, offerer_label=roller.label, card=card["name"], takers=takers,
            start=start, sleep=no_wait, decision_timeout=1.0, result_timeout=1.0, step=0.01)
        if state == arc.PASSED and good[roller.key] and can[roller.key] and not own_dropped:
            if roller.key in keeping:
                roller.allowed.add(message_id)
            self.board.reopen(message_id, roller.key)
            self.own_path(roller, card, message_id)  # then its own rules
        elif state == arc.PASSED and own_dropped:
            self.lines.append(farm.kept_line(card["name"], card["kakera"], roller.farm_characters))

    def run(self, roller_index, card):
        asyncio.run(self.roll(roller_index, card))
        return {acc.label: list(acc.clicks) for acc in self.accounts if acc.clicks}


class FarmRules(unittest.TestCase):
    def test_keeps_claim_only_for_other_cards(self):
        self.assertTrue(farm.keeps_claim(farming=True, farm_characters=[MIKU], card="Krista Lenz"))
        self.assertFalse(farm.keeps_claim(farming=True, farm_characters=[MIKU], card="hatsune miku"))
        self.assertFalse(farm.keeps_claim(farming=False, farm_characters=[MIKU], card="Krista Lenz"))
        self.assertFalse(farm.keeps_claim(farming=True, farm_characters=[], card="Krista Lenz"))

    def test_wish_reasons(self):
        for why in ("wishlist", "series wishlist", "wished", "wished by the main"):
            self.assertTrue(farm.is_wish_reason(why), why)
        for why in ("min kakera, 522 ka", "claim rank #12", "like rank #3", "snipe, 900 ka", ""):
            self.assertFalse(farm.is_wish_reason(why), why)

    def test_gate_needs_an_account_that_does_not_farm(self):
        gate = farm.profile_has_free_claimer
        self.assertTrue(gate(farm_enabled=True, alts_claim_normally=True, farm_accounts=[1], account_count=4))
        self.assertFalse(gate(farm_enabled=True, alts_claim_normally=False, farm_accounts=[1], account_count=4))
        self.assertFalse(gate(farm_enabled=True, alts_claim_normally=True, farm_accounts=[1], account_count=1))
        self.assertFalse(gate(farm_enabled=True, alts_claim_normally=True, farm_accounts=[1, 2], account_count=2))
        self.assertFalse(gate(farm_enabled=False, alts_claim_normally=True, farm_accounts=[1], account_count=4))

    def test_hold(self):
        self.assertIsNone(farm.hold(keeps=False, wish=False, other_free=True, gate=True))
        self.assertEqual(farm.hold(keeps=True, wish=True, other_free=True, gate=True), farm.HAND_OFF)
        self.assertIsNone(farm.hold(keeps=True, wish=True, other_free=False, gate=True))
        self.assertEqual(farm.hold(keeps=True, wish=False, other_free=False, gate=True), farm.KEEP)
        self.assertIsNone(farm.hold(keeps=True, wish=False, other_free=False, gate=False))

    def test_farm_order(self):
        ranking = ["m", "a1", "a2"]
        self.assertEqual(farm.farm_order(ranking, {"m"}, drop_plain=True), ["a1", "a2"])
        self.assertEqual(farm.farm_order(ranking, {"m"}, wished={"m"}, drop_plain=True), ["a1", "a2", "m"])
        self.assertEqual(farm.farm_order(ranking, {"m"}, drop_plain=False), ["a1", "a2", "m"])
        self.assertEqual(farm.farm_order(ranking, set(), drop_plain=True), ranking)


class OwnersReport(unittest.TestCase):
    def test_farming_main_rolls_good_card_alt1_claims_it(self):
        profile = Profile(FARM_PRESET, [True, True, True, True])
        self.assertEqual(profile.run(1, KRISTA), {"alt 1": ["Krista Lenz"]})
        self.assertTrue(profile[1].claim, "the main keeps its claim for Hatsune Miku")
        self.assertEqual(profile.lines, [])

    def test_before_the_fix_the_main_came_first(self):
        # What smart mode did: the card is good for the main and it has a claim, so it ranks first.
        good = {"p#1": True, "p#2": True}
        ranking = arc.smart_ranking(roller="p#1", order=["p#1", "p#2"], good=good,
                                    can_claim={"p#1": True, "p#2": True}, main_key="p#1")
        self.assertEqual(ranking[0], "p#1")
        self.assertEqual(farm.farm_order(ranking, {"p#1"}, drop_plain=True), ["p#2"])

    def test_alt_rolls_it_main_does_not_take_it(self):
        profile = Profile(FARM_PRESET, [True, True, True, True])
        self.assertEqual(profile.run(3, KRISTA), {"alt 2": ["Krista Lenz"]})
        self.assertTrue(profile[1].claim)

    def test_alt1_without_claim_next_alt_with_a_claim_takes_it(self):
        profile = Profile(FARM_PRESET, [True, False, True, True])
        self.assertEqual(profile.run(1, KRISTA), {"alt 2": ["Krista Lenz"]})

    def test_no_free_alt_plain_good_roll_is_left_with_one_line(self):
        profile = Profile(FARM_PRESET, [True, False, False, False])
        self.assertEqual(profile.run(1, KRISTA), {})
        self.assertTrue(profile[1].claim)
        self.assertEqual(len(profile.lines), 1)
        self.assertIn(farm.HOLD_REASON, profile.lines[0])
        self.assertIn("Krista Lenz", profile.lines[0])

    def test_no_free_alt_wish_is_claimed_by_the_farmer(self):
        profile = Profile(FARM_PRESET, [True, False, False, False], {1: {"wishlist": ["krista lenz"]}})
        self.assertEqual(profile.run(1, KRISTA), {"the main": ["Krista Lenz"]})

    def test_wish_goes_to_a_free_alt_first(self):
        profile = Profile(FARM_PRESET, [True, True, False, False], {1: {"wishlist": ["krista lenz"]}})
        self.assertEqual(profile.run(1, KRISTA), {"alt 1": ["Krista Lenz"]})
        self.assertTrue(profile[1].claim)

    def test_farm_character_is_claimed_by_the_farmer(self):
        miku = {"name": MIKU, "kakera": 90009}
        profile = Profile(FARM_PRESET, [True, True, True, True], {1: {"wishlist": ["hatsune miku"]}})
        self.assertEqual(profile.run(1, miku), {"the main": [MIKU]})

    def test_chosen_alt_farms_and_the_free_main_claims(self):
        preset = {**FARM_PRESET, "farm_accounts": [2]}
        profile = Profile(preset, [True, True, True, True])
        self.assertTrue(profile[2].farming and not profile[1].farming)
        self.assertEqual(profile.run(2, KRISTA), {"the main": ["Krista Lenz"]})
        self.assertTrue(profile[2].claim, "alt 1 keeps its claim for Hatsune Miku")


class Unchanged(unittest.TestCase):
    def test_switch_off_every_account_farms_good_rolls_claimed_as_before(self):
        preset = {**FARM_PRESET, "farm_alts_claim_normally": False}
        profile = Profile(preset, [True, True, True, True])
        self.assertTrue(all(acc.farming for acc in profile.accounts))
        self.assertEqual(profile.run(1, KRISTA), {"the main": ["Krista Lenz"]})
        self.assertEqual(profile.lines, [])

    def test_single_farming_account_claims_good_rolls_as_before(self):
        preset = {**FARM_PRESET, "farm_alts_claim_normally": False}
        profile = Profile(preset, [True])
        self.assertEqual(profile.run(1, KRISTA), {"the main": ["Krista Lenz"]})

    def test_no_farming_nothing_changes(self):
        preset = {**FARM_PRESET, "farm_character_enabled": False}
        profile = Profile(preset, [True, True, True, True])
        self.assertEqual(profile.run(1, KRISTA), {"the main": ["Krista Lenz"]})
        profile = Profile(preset, [True, True, True, True])
        self.assertEqual(profile.run(2, KRISTA), {"the main": ["Krista Lenz"]})  # smart: main first, as before


class BotWiring(unittest.TestCase):
    def setUp(self):
        self.source = (ROOT / "mudae_bot.py").read_text(encoding="utf-8")

    def part(self, start, end):
        return self.source[self.source.index(start):self.source.index(end)]

    def test_effective_flag_drives_the_rule(self):
        helpers = self.part("def _farm_keeps_claim(", "# One log line when a wanted card")
        self.assertIn('getattr(client, "farm_character_enabled", False)', helpers)
        self.assertIn('getattr(client, "farm_alts_claim_normally", False)', helpers)
        self.assertIn('getattr(client, "account_count", 1)', helpers)

    def test_claim_character_guard_covers_every_claim_path(self):
        claim = self.part("async def claim_character(", "embed = msg.embeds[0]\n        char_name")
        self.assertIn("not is_kakera and not is_free_claim and await farm_holds_claim(msg)", claim)

    def test_real_time_claims_check_before_halting_rolls(self):
        for marker in ('BotLogger.log(f"Hybrid Smart Instant Claim triggered',
                       'BotLogger.log(f"Real-time Claim: Halting rolls'):
            end = self.source.index(marker)
            before = self.source[end - 400:end]
            self.assertIn("elif await farm_holds_claim(message):", before, marker)

    def test_smart_hand_off_puts_farmers_last(self):
        smart = self.part("async def smart_share_own_roll", "async def alt_would_claim_own_roll")
        self.assertIn("_farm.farm_order(ranking, keeping", smart)
        self.assertLess(smart.index("_farm.farm_order("), smart.index("if ranking[0] == link.key and good[link.key]"))
        self.assertIn("farm_allow(message.id)", smart)
        self.assertIn("and not _farm_keeps_claim(client, card)", smart, "a farmer does not keep a roll for its reset")

    def test_wish_and_snipe_board_puts_farmers_last(self):
        share = self.part("async def share_profile_card", "async def share_with_other_alts")
        self.assertIn("_farm.farm_order(", share)
        self.assertIn("wished=keeping if kind == _alt_claim.WISH_OFFER else ()", share)

    def test_judge_passes_plain_rolls_for_a_farmer(self):
        judge = self.part("async def judge_alt_roll_for_main", "client._account_link.judge_alt_roll = ")
        self.assertIn("_farm_drops_plain(client, embed.author.name.strip())", judge)
        self.assertLess(judge.index("_farm_drops_plain("), judge.index("board.main_commit(message_id, my_key)"))
        self.assertIn("farm_allow(message_id)", judge)

    def test_farmers_own_roll_is_handed_on_whatever_the_switches(self):
        hook = self.part("farm_shared = False", "sync_main_id = (")
        self.assertIn("await farm_share_own_roll(message, character_roll_origin)", hook)
        self.assertIn("alt_handoff_on() and not farm_shared", hook)

    def test_best_roll_round_skips_a_farmer(self):
        precheck = self.part("def best_roll_precheck(", "def best_roll_restore_precheck(")
        self.assertIn("_farm_drops_plain(client, card)", precheck)
        self.assertIn("handle.best_roll_precheck(candidate.channel_id, card=candidate.card)", self.source)
        self.assertIn("candidate.kakera, card=candidate.card)", self.source)


if __name__ == "__main__":
    unittest.main()

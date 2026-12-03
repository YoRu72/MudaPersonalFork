"""A4.1: «Claim the best roll when nothing meets the minimum» (``claim_best_when_nothing_qualifies``).

A fake monotonic clock drives one profile's round (main + alts); the model
below follows mudae_bot.drive_best_roll_round / claim_round_best_roll: the
same board calls in the same order. Names, ids and values are made up.
"""

import datetime
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from mudae_core import best_roll_claim as brc
from mudae_core.bot_config import LIVE_CONFIG_ATTRIBUTES, configure_client
from mudae_core.config import validate_preset

ROOT = Path(__file__).resolve().parents[1]
OPTIONS = {"bot_name": "MudaRemote", "claim_emojis": ["c"], "kakera_emojis": ["k"],
           "sphere_emojis": ["s"], "slash_available": True}
PROFILE = "profile-test"
WINDOW_END = brc.CLAIM_WINDOW_SECONDS - brc.CLAIM_SAFETY_MARGIN_SECONDS  # 39 s


class Clock:
    def __init__(self, now=1000.0):
        self.now = now

    def __call__(self):
        return self.now


class Profile:
    """The model: accounts with claim state, one driver, a click log."""

    def __init__(self, *, claims=None, policy=True, floor=0, excluded=None, restores=None):
        self.clock = Clock()
        # key -> its $rt settings (rt_min_kakera, auto_rt_enabled, rt_available, rt_only_self_rolls)
        self.restores = dict(restores or {})
        self.board = brc.BestRollBoard()
        self.claims = dict(claims or {"main": True, "alt 1": True})
        self.policy = policy
        self.floor = floor
        self.excluded = dict(excluded or {})
        self.rolling = set()
        self.clicks = []
        self.logs = []
        self.ids = 0

    def roll(self, roller, card, kakera, *, qualifies=False):
        self.ids += 1
        if qualifies:
            self.board.mark_qualified(PROFILE, f"{card} met the claim rules", driver_key=roller)
            return self.ids
        self.board.add(PROFILE, brc.Candidate(self.ids, card, kakera, roller, roller, 7, self.clock()),
                       floor=self.floor, driver_key=roller)
        return self.ids

    def restore_why_not(self, key, candidate):
        settings = self.restores.get(key)
        if settings is None:
            return brc.RT_MIN_UNSET
        return brc.restore_blocker(kakera=candidate.kakera, own_roll=key == candidate.roller_key, **settings)

    def step(self):
        lead = brc.expiry_lead(
            any_claim=any(self.claims.values()),
            any_restore=any(s.get("rt_min_kakera", 0) > 0 and s.get("auto_rt_enabled") and s.get("rt_available")
                            for s in self.restores.values()),
        )
        decision = self.board.step(
            PROFILE, self.clock(), rolling=bool(self.rolling), policy_allows=self.policy,
            exclude=lambda candidate: self.excluded.get(candidate.message_id), lead=lead,
        )
        if decision.kind == "let_go":
            self.logs.append(brc.let_go_line(decision.candidate.card, decision.candidate.kakera))
        elif decision.kind == "below_floor":
            self.logs.append(brc.below_floor_line(decision.candidate.card, decision.candidate.kakera, self.floor))
        elif decision.kind == "claim":
            candidate = decision.candidate
            order = brc.claimer_order(candidate.roller_key, "main", ["alt 1", "alt 2"])
            chosen = brc.choose_claimer(order, lambda key: None if self.claims.get(key) else "has no claim now")
            if chosen is None:
                restorer, why = brc.choose_restorer(order, lambda key: self.restore_why_not(key, candidate))
                if restorer is not None and not brc.restore_in_time(self.clock(), candidate.deadline):
                    restorer, why = None, brc.RT_TOO_LATE
                if restorer is not None:
                    self.clicks.append((restorer, candidate.card, "$rt"))
                    self.logs.append(restorer + ": " + brc.restore_claiming_line(
                        candidate.card, candidate.kakera, candidate.roller_label))
                    self.board.finish(PROFILE, True)
                elif why == brc.RT_MIN_UNSET:
                    self.logs.append(brc.nobody_line(candidate.card, candidate.kakera, "no account has a claim"))
                    self.board.finish(PROFILE, False, "nobody")
                else:
                    self.logs.append(brc.restore_not_used_line(candidate.card, candidate.kakera, why))
                    self.board.finish(PROFILE, False, why)
            else:
                self.clicks.append((chosen, candidate.card))
                self.logs.append(chosen + ": " + brc.claiming_line(candidate.card, candidate.kakera, candidate.roller_label))
                self.board.finish(PROFILE, True)
        return decision

    def run(self, seconds, step=0.5):
        """Advance the clock, stepping like the driver; returns the decisions that did something."""
        done = []
        end = self.clock.now + seconds
        while self.clock.now < end:
            decision = self.step()
            if decision.kind not in ("wait", "idle"):
                done.append(decision)
            self.clock.now += step
        return done


class RoundTests(unittest.TestCase):
    def test_round_end_claims_the_best_roll(self):
        p = Profile()
        p.rolling = {"main"}
        p.roll("main", "Low One", 40)
        p.clock.now += 2
        p.roll("main", "Best One", 90)
        p.clock.now += 2
        p.roll("main", "Mid One", 60)
        p.rolling = set()
        p.run(5)
        self.assertEqual(p.clicks, [("main", "Best One")])
        self.assertIn("main: nothing met the minimum this round — claiming the best roll, ⁨Best One⁩ (90 ka), "
                      "rolled by the main", p.logs)
        self.assertEqual(p.board.state(PROFILE), brc.DONE)

    def test_candidate_expiring_mid_batch_is_let_go_and_next_best_tracked(self):
        p = Profile()
        p.rolling = {"main"}
        p.roll("main", "Early Best", 120)
        p.clock.now += 1
        p.roll("main", "Later", 50)
        # The batch is still running when «Early Best» reaches 39 s and the driver does not say how many
        # rolls are still to come (BEST2 always does: tests/test_best_roll_timing.py): let go.
        decisions = p.run(WINDOW_END)
        self.assertEqual([d.kind for d in decisions], ["let_go"])
        self.assertIn("Best roll so far ⁨Early Best⁩ (120 ka) let go: expired", p.logs[0])
        p.rolling = set()
        p.run(5)
        self.assertEqual(p.clicks, [("main", "Later")])

    def test_better_roll_arriving_later_wins(self):
        p = Profile()
        p.rolling = {"main", "alt 1"}
        p.roll("main", "First", 70)
        p.clock.now += 10
        p.roll("alt 1", "Better", 95)
        p.rolling = set()
        p.run(5)
        self.assertEqual(p.clicks, [("alt 1", "Better")])

    def test_expiring_best_is_claimed_when_nobody_rolls_any_more(self):
        p = Profile()
        p.rolling = {"main"}
        p.roll("main", "Only", 80)
        p.rolling = set()
        # settle (3 s) ends first and claims; same result as claiming at expiry
        p.run(1)
        self.assertEqual(p.clicks, [])
        p.run(3)
        self.assertEqual(p.clicks, [("main", "Only")])

    def test_expiry_claim_while_settling(self):
        board = brc.BestRollBoard(settle_seconds=60)
        clock = Clock()
        board.add(PROFILE, brc.Candidate(1, "Old", 80, "main", "main", 7, clock() - WINDOW_END))
        decision = board.step(PROFILE, clock(), rolling=False, policy_allows=True)
        self.assertEqual((decision.kind, decision.reason), ("claim", "last moment"))

    def test_qualifying_roll_stands_the_round_down(self):
        p = Profile()
        p.rolling = {"main"}
        p.roll("main", "Cheap", 30)
        p.roll("alt 1", "Wished", 10, qualifies=True)
        p.rolling = set()
        decisions = p.run(5)
        self.assertEqual([d.kind for d in decisions], ["stand_down"])
        self.assertEqual(p.clicks, [])

    def test_a_claim_of_the_profile_stands_the_round_down(self):
        p = Profile()
        p.rolling = {"main"}
        p.roll("main", "Cheap", 30)
        self.assertTrue(p.board.note_claimed(PROFILE))
        p.rolling = set()
        p.run(5)
        self.assertEqual(p.clicks, [])

    def test_policy_last_round_not_now(self):
        p = Profile(policy=False)
        p.roll("main", "Cheap", 30)
        decisions = p.run(5)
        self.assertEqual([d.kind for d in decisions], ["not_now"])
        self.assertEqual(p.clicks, [])

    def test_policy_every_round(self):
        self.assertEqual(brc.normalize_when("every round"), brc.WHEN_EVERY_ROUND)
        self.assertEqual(brc.normalize_when(None), brc.WHEN_LAST_ROUND)
        p = Profile(policy=True)
        p.roll("main", "Cheap", 30)
        p.run(5)
        self.assertEqual(p.clicks, [("main", "Cheap")])

    def test_floor(self):
        p = Profile(floor=100)
        p.roll("main", "Below", 99)
        p.roll("alt 1", "Also Below", 50)
        decisions = p.run(5)
        self.assertEqual([d.kind for d in decisions], ["below_floor"])
        self.assertIn("not claiming the best roll: ⁨Below⁩ (99 ka) — below your floor of 100 ka", p.logs[0])
        self.assertEqual(p.clicks, [])
        p2 = Profile(floor=100)
        p2.roll("main", "Below", 99)
        p2.roll("alt 1", "Above", 100)
        p2.run(5)
        self.assertEqual(p2.clicks, [("alt 1", "Above")])

    def test_floor_zero_means_any_value(self):
        p = Profile(floor=0)
        p.roll("main", "Zero", 0)
        p.run(5)
        self.assertEqual(p.clicks, [("main", "Zero")])

    def test_tie_goes_to_the_newest(self):
        p = Profile()
        p.roll("main", "Older", 80)
        p.clock.now += 1
        p.roll("alt 1", "Newer", 80)
        p.run(5)
        self.assertEqual(p.clicks, [("alt 1", "Newer")])

    def test_roller_without_claim_the_main_claims(self):
        p = Profile(claims={"main": True, "alt 1": False, "alt 2": True})
        p.roll("alt 1", "Alt Card", 60)
        p.run(5)
        self.assertEqual(p.clicks, [("main", "Alt Card")])
        self.assertIn("rolled by alt 1", p.logs[-1])

    def test_roller_and_main_without_claim_the_next_alt_claims(self):
        p = Profile(claims={"main": False, "alt 1": False, "alt 2": True})
        p.roll("alt 1", "Alt Card", 60)
        p.run(5)
        self.assertEqual(p.clicks, [("alt 2", "Alt Card")])

    def test_nothing_claimable_nothing_happens(self):
        p = Profile(claims={"main": False, "alt 1": False})
        p.roll("main", "Card", 60)
        p.run(5)
        self.assertEqual(p.clicks, [])
        self.assertIn("no account has a claim", p.logs[-1])
        # excluded (taken by another account meanwhile) → nothing
        p2 = Profile(excluded={1: "someone is already claiming it"})
        p2.roll("main", "Taken", 60)
        decisions = p2.run(5)
        self.assertEqual([d.kind for d in decisions], ["empty"])
        self.assertEqual(p2.clicks, [])

    def test_excluded_best_falls_back_to_next(self):
        p = Profile(excluded={2: "it is already claimed"})
        p.roll("main", "Second", 50)
        p.roll("main", "Owned", 90)
        p.run(5)
        self.assertEqual(p.clicks, [("main", "Second")])

    def test_exactly_one_claim_action_per_round(self):
        p = Profile()
        for value in (10, 20, 30, 40):
            p.roll("main", f"C{value}", value)
        decisions = p.run(10)
        self.assertEqual(len(p.clicks), 1)
        self.assertEqual(sum(1 for d in decisions if d.kind == "claim"), 1)
        # a second step after the decision does nothing
        self.assertEqual(p.board.step(PROFILE, p.clock(), rolling=False, policy_allows=True).kind, "idle")
        # commit is single: a concurrent step during «claiming» cannot claim again
        board = brc.BestRollBoard(settle_seconds=0)
        board.add(PROFILE, brc.Candidate(1, "A", 5, "main", "main", 7, 0.0))
        board.add(PROFILE, brc.Candidate(2, "B", 4, "main", "main", 7, 0.0))
        self.assertEqual(board.step(PROFILE, 1.0, rolling=False, policy_allows=True).kind, "claim")
        self.assertEqual(board.step(PROFILE, 1.5, rolling=False, policy_allows=True).kind, "idle")

    def test_new_round_after_done(self):
        p = Profile()
        p.roll("main", "One", 10)
        p.run(5)
        first = p.board.round_number(PROFILE)
        p.roll("main", "Two", 20)
        self.assertEqual(p.board.round_number(PROFILE), first + 1)
        p.run(5)
        self.assertEqual(p.clicks, [("main", "One"), ("main", "Two")])

    def test_one_driver_per_round(self):
        board = brc.BestRollBoard()
        self.assertTrue(board.add(PROFILE, brc.Candidate(1, "A", 1, "main", "main", 7, 0.0), driver_key="main"))
        self.assertFalse(board.add(PROFILE, brc.Candidate(2, "B", 1, "alt 1", "alt 1", 7, 0.0), driver_key="alt 1"))
        self.assertFalse(board.mark_qualified(PROFILE, driver_key="alt 1"))


def rt(rt_min_kakera=150, auto_rt_enabled=True, rt_available=True, rt_only_self_rolls=False):
    return {"rt_min_kakera": rt_min_kakera, "auto_rt_enabled": auto_rt_enabled, "rt_available": rt_available,
            "rt_only_self_rolls": rt_only_self_rolls}


class RestoreTests(unittest.TestCase):
    """$rt for the best roll: only with no claim anywhere and an explicit «Minimum Value for $rt»."""

    NO_CLAIMS = {"main": False, "alt 1": False, "alt 2": False}

    def test_owners_profile_claims_with_rt(self):
        # «Minimum Value for $rt» 150 (below «Minimum Value to Claim»), Auto $rt on, claim spent.
        p = Profile(claims=self.NO_CLAIMS, restores={"main": rt()})
        p.roll("main", "Between", 170)
        p.run(5)
        self.assertEqual(p.clicks, [("main", "Between", "$rt")])
        self.assertIn("main: nothing met the minimum this round and no account has a claim — claiming the best "
                      "roll with $rt, ⁨Between⁩ (170 ka), rolled by the main", p.logs)

    def test_zero_rt_minimum_keeps_never_rt(self):
        p = Profile(claims=self.NO_CLAIMS, restores={"main": rt(rt_min_kakera=0)})
        p.roll("main", "Card", 900)
        p.run(5)
        self.assertEqual(p.clicks, [])
        self.assertIn("no account has a claim", p.logs[-1])
        self.assertNotIn("$rt", p.logs[-1])
        self.assertEqual(brc.restore_blocker(kakera=900, own_roll=True, **rt(rt_min_kakera=0)), brc.RT_MIN_UNSET)

    def test_below_the_rt_minimum_is_logged(self):
        p = Profile(claims=self.NO_CLAIMS, restores={"main": rt()})
        p.roll("main", "Cheap", 149)
        p.run(5)
        self.assertEqual(p.clicks, [])
        self.assertEqual(p.logs[-1], "Nothing met the minimum this round; not claiming the best roll: ⁨Cheap⁩ (149 ka) — "
                                     "no account of this profile has a claim now; $rt not used: below the $rt minimum of 150")

    def test_a_normal_claim_comes_first(self):
        p = Profile(claims={"main": False, "alt 1": False, "alt 2": True}, restores={"main": rt()})
        p.roll("main", "Card", 170)
        p.run(5)
        self.assertEqual(p.clicks, [("alt 2", "Card")])

    def test_auto_rt_off_or_no_rt(self):
        for settings, why in ((rt(auto_rt_enabled=False), "«Use $rt Automatically» is off"),
                              (rt(rt_available=False), "no $rt available")):
            with self.subTest(why=why):
                p = Profile(claims=self.NO_CLAIMS, restores={"main": settings})
                p.roll("main", "Card", 170)
                p.run(5)
                self.assertEqual(p.clicks, [])
                self.assertTrue(p.logs[-1].endswith("$rt not used: " + why), p.logs)

    def test_private_restore_only_the_roller(self):
        # alt 1 rolled; the main has «Private Restore»: it may not $rt alt 1's roll, alt 1 itself may.
        p = Profile(claims=self.NO_CLAIMS, restores={"main": rt(rt_only_self_rolls=True), "alt 1": rt()})
        p.roll("alt 1", "Alt Card", 170)
        p.run(5)
        self.assertEqual(p.clicks, [("alt 1", "Alt Card", "$rt")])
        p2 = Profile(claims=self.NO_CLAIMS, restores={"main": rt(rt_only_self_rolls=True)})
        p2.roll("alt 1", "Alt Card", 170)
        p2.run(5)
        self.assertEqual(p2.clicks, [])
        self.assertTrue(p2.logs[-1].endswith("«Private Restore» is on and it is not this account's roll"), p2.logs)

    def test_each_account_uses_its_own_rt_minimum(self):
        # The roller's $rt minimum is 0 (never $rt), the main's is 150: the main spends its $rt.
        p = Profile(claims=self.NO_CLAIMS, restores={"alt 1": rt(rt_min_kakera=0), "main": rt()})
        p.roll("alt 1", "Alt Card", 170)
        p.run(5)
        self.assertEqual(p.clicks, [("main", "Alt Card", "$rt")])

    def test_floor_still_applies(self):
        p = Profile(claims=self.NO_CLAIMS, restores={"main": rt()}, floor=200)
        p.roll("main", "Card", 170)
        decisions = p.run(5)
        self.assertEqual([d.kind for d in decisions], ["below_floor"])
        self.assertEqual(p.clicks, [])

    def test_rt_route_is_decided_early_enough(self):
        # Long settle: the claim comes from expiry. With only $rt possible it fires
        # RESTORE_LEAD_SECONDS earlier, leaving time for $rt, Mudae's ✅ and the click.
        board = brc.BestRollBoard(settle_seconds=600)
        start = 1000.0
        board.add(PROFILE, brc.Candidate(1, "Card", 170, "main", "main", 7, start))
        at = start + WINDOW_END - brc.RESTORE_LEAD_SECONDS
        self.assertEqual(board.step(PROFILE, at - 0.5, rolling=False, policy_allows=True,
                                    lead=brc.RESTORE_LEAD_SECONDS).kind, "wait")
        decision = board.step(PROFILE, at, rolling=False, policy_allows=True, lead=brc.RESTORE_LEAD_SECONDS)
        self.assertEqual((decision.kind, decision.reason), ("claim", "last moment"))
        self.assertTrue(brc.restore_in_time(at, decision.candidate.deadline))
        # still rolling at that moment: let go (as for a normal claim)
        board2 = brc.BestRollBoard(settle_seconds=600)
        board2.add(PROFILE, brc.Candidate(1, "Card", 170, "main", "main", 7, start))
        self.assertEqual(board2.step(PROFILE, at, rolling=True, policy_allows=True,
                                     lead=brc.RESTORE_LEAD_SECONDS).kind, "let_go")

    def test_lead_only_when_rt_is_the_one_way(self):
        self.assertEqual(brc.expiry_lead(any_claim=True, any_restore=True), 0.0)
        self.assertEqual(brc.expiry_lead(any_claim=False, any_restore=False), 0.0)
        self.assertEqual(brc.expiry_lead(any_claim=False, any_restore=True), brc.RESTORE_LEAD_SECONDS)

    def test_too_late_for_rt(self):
        self.assertFalse(brc.restore_in_time(100.0, 100.0 + brc.RESTORE_MIN_SECONDS - 0.1))
        self.assertTrue(brc.restore_in_time(100.0, 100.0 + brc.RESTORE_MIN_SECONDS))
        self.assertEqual(brc.choose_restorer([], lambda key: None), (None, "no account is running"))
        self.assertEqual(brc.choose_restorer(["a", "b"], lambda key: brc.RT_MIN_UNSET), (None, brc.RT_MIN_UNSET))
        self.assertEqual(brc.restore_blocker(kakera=200, own_roll=True, rt_in_flight=True, **rt()),
                         "a $rt is already being sent")


class LastRoundTests(unittest.TestCase):
    def test_last_round_detection(self):
        now = datetime.datetime(2026, 11, 28, 12, 0, tzinfo=datetime.timezone.utc)
        reset = now + datetime.timedelta(minutes=50)
        minute = datetime.timedelta(minutes=1)
        # next batches start after the claim reset → last round
        self.assertTrue(brc.is_last_round(now=now, claim_reset_at=reset,
                                          next_batches=[(now + 60 * minute, minute), (now + 61 * minute, minute)]))
        # one account's next batch finishes before the reset → not the last round
        self.assertFalse(brc.is_last_round(now=now, claim_reset_at=reset,
                                           next_batches=[(now + 60 * minute, minute), (now + 30 * minute, minute)]))
        # a batch starting just before the reset but finishing after it → last round
        self.assertTrue(brc.is_last_round(now=now, claim_reset_at=reset,
                                          next_batches=[(now + 49 * minute, 2 * minute)]))
        # unknown reset → not «last» (the driver asks $tu); BEST2: an unknown batch start is at the
        # latest one roll interval (60 min) from now, after this reset → last
        self.assertFalse(brc.is_last_round(now=now, claim_reset_at=None, next_batches=[]))
        self.assertTrue(brc.is_last_round(now=now, claim_reset_at=reset, next_batches=[(None, minute)]))
        # single account, no further batch known before the reset
        self.assertTrue(brc.is_last_round(now=now, claim_reset_at=reset, next_batches=[]))

    def test_claimer_order(self):
        self.assertEqual(brc.claimer_order("alt 2", "main", ["alt 1", "alt 2"]), ["alt 2", "main", "alt 1"])
        self.assertEqual(brc.claimer_order("main", "main", []), ["main"])


class SettingTests(unittest.TestCase):
    def test_defaults_off_and_validation(self):
        client = SimpleNamespace(command_prefix="!", hourly_tu_refresh=False, preset_name="P")
        configure_client(client, "P", {"token": "made-up", "channel_id": 1}, **OPTIONS)
        self.assertFalse(client.claim_best_when_nothing_qualifies)
        self.assertEqual(client.claim_best_when, brc.WHEN_LAST_ROUND)
        self.assertEqual(client.claim_best_min_kakera, 0)
        configure_client(client, "P", {"token": "made-up", "channel_id": 1, "claim_best_when_nothing_qualifies": True,
                                  "claim_best_when": "every round", "claim_best_min_kakera": 75}, **OPTIONS)
        self.assertTrue(client.claim_best_when_nothing_qualifies)
        self.assertEqual(client.claim_best_when, brc.WHEN_EVERY_ROUND)
        self.assertEqual(client.claim_best_min_kakera, 75)
        for key in (brc.SETTING, brc.WHEN_SETTING, brc.FLOOR_SETTING):
            self.assertIn(key, LIVE_CONFIG_ATTRIBUTES)
        self.assertEqual(brc.validate_best_roll_settings({"claim_best_when": "sometimes"})[:1],
                         ["«Claim the best roll» timing must be «last round» or «every round»."])
        self.assertTrue(brc.validate_best_roll_settings({"claim_best_min_kakera": -1}))
        self.assertEqual(brc.validate_best_roll_settings({"claim_best_when": "last round", "claim_best_min_kakera": 0}), [])
        errors = validate_preset({"claim_best_when": "sometimes"})
        self.assertTrue(any("Claim the best roll" in str(error) for error in errors))

    def test_window_constants(self):
        self.assertEqual(brc.CLAIM_WINDOW_SECONDS, 45)
        self.assertEqual(brc.claim_deadline(100.0), 139.0)

    def test_android_schema_and_editor(self):
        with tempfile.TemporaryDirectory() as out:
            subprocess.run([sys.executable, str(ROOT / "android" / "generate_schema.py"), str(ROOT), out],
                           check=True, capture_output=True)
            with open(os.path.join(out, "android_schema.json"), encoding="utf-8") as handle:
                settings = json.load(handle)["fields"]
        self.assertEqual(settings["claim_best_when_nothing_qualifies"]["type"], "boolean")
        self.assertIs(settings["claim_best_when_nothing_qualifies"]["default"], False)
        self.assertEqual(settings["claim_best_when"]["default"], "last round")
        self.assertEqual(set(settings["claim_best_when"]["choices"]), {"last round", "every round"})
        self.assertEqual(settings["claim_best_min_kakera"]["default"], 0)
        for key in ("claim_best_when_nothing_qualifies", "claim_best_when", "claim_best_min_kakera"):
            self.assertEqual(settings[key].get("section"), "Claiming")

    def test_bot_wiring_present(self):
        source = (ROOT / "mudae_bot.py").read_text(encoding="utf-8")
        self.assertIn("note_best_roll(message, embed.author.name.strip(), k_val, qualifies, is_avoided)", source)
        self.assertIn("client._account_link.claim_best_roll = claim_best_roll_here", source)
        # $rt only through the existing $rt-then-claim path (claim_character), never a second sender
        start = source.index("async def claim_best_roll_here(")
        body = source[start:source.index("client._account_link.claim_best_roll = claim_best_roll_here")]
        self.assertIn("allow_rt=restore", body)
        self.assertIn("restore = bool(use_restore and not client.claim_right_available)", body)
        self.assertNotIn("send_rt_command", body)


if __name__ == "__main__":
    unittest.main()

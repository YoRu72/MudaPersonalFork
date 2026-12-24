"""M619 item 1: the roll-reset minute («Server Reset Minute») detected from the app's own $tu.

Fakes only: no Discord connection is made.
"""

import datetime
import json
import os
import re
import tempfile
import unittest
from collections import OrderedDict

import mudae_bot
from mudae_core import reset_minute as rm
from mudae_core.status import ResetAnchor
from mudae_core.ui_bridge import UiBridge

UTC = datetime.timezone.utc


def at(hour, minute, second=0, day=3):
    return datetime.datetime(2026, 12, day, hour, minute, second, tzinfo=UTC)


def tu_timers(text):
    """(roll minutes, claim minutes) read exactly as check_status reads them."""
    c_lower = text.lower()
    roll = mudae_bot.parse_roll_reset_minutes(text)
    claim = None
    m_reset = re.search(mudae_bot.REGEX_PATTERNS["CLAIM_RESET"], c_lower)
    if m_reset and not any(kw in m_reset.group(0) for kw in ["$daily", "$dk", "$rt"]):
        hours, minutes = mudae_bot.parse_hm(m_reset)
        claim = hours * 60 + minutes
    return roll, claim


class ParsingTests(unittest.TestCase):
    SAMPLES = {
        "en": ("**me**, you can claim now! Next claim reset in **2h 44** min.\n"
               "You have **10** rolls left. Next rolls reset in **44** min.", 44),
        # A user-posted Portuguese reply (tests/test_kakera_cooldown_locale.py).
        "pt": ("**koyomimagatsukami**, você __pode__ se casar agora mesmo! A próxima reinicialização é em "
               "**2h 51** min. Você tem **0** rolls (+**1** $mk) restantes. A próxima reinicialização é em "
               "**51** min.", 51),
        "es": ("**me**, puedes reclamar ahora mismo. Tienes **5** rolls restantes. "
               "El siguiente reinicio es en **12** min.", 12),
        "fr": ("**me**, vous pouvez vous marier. Vous avez **3** rolls restants. "
               "Prochain rolls reset dans **7** min.", 7),
    }

    def test_only_the_rolls_reset_is_read_as_one(self):
        head = "**me**, you can't claim for another **2h 09** min.\n"
        for text, minutes in (
            (head + "You have **10** rolls left.\nNext $daily reset in **10h 43** min.", None),
            (head + "You have **10** rolls left.\nNext $daily reset in **43** min.", None),
            (head + "You have **10** rolls left.\nThe cooldown of $rt is not over. Time left: **31** min. ($rtu)", None),
            (head + "You have **10** rolls left. Next rolls reset in **10h 43** min.", None),
            ("**me**, you can claim now! Next claim reset in **44** min.\nYou have **10** rolls left.", None),
            ("**me**, you can claim now! Next claim reset in **2h 44** min.\nNext rolls reset in **44** min.\n"
             "You have **10** rolls left.\nNext $daily reset in **5** min.", 44),
            (head + "You have **10** rolls (+**3** $us) left. Next rolls reset in **7** min.\n"
             "Next $daily reset in **10h 43** min.", 7),
            ("**me**, você __não__ pode se casar por mais **1h 20** min.\nVocê tem **0** rolls restantes. "
             "A próxima reinicialização é em **20** min.\nPróximo reset do $daily em **10h 43** min.", 20),
        ):
            with self.subTest(text=text):
                self.assertEqual(mudae_bot.parse_roll_reset_minutes(text), minutes)

    def test_every_supported_language_gives_the_roll_timer(self):
        for language, (text, minutes) in self.SAMPLES.items():
            with self.subTest(language=language):
                roll, _ = tu_timers(text)
                self.assertEqual(roll, minutes)
                # 12:30:20 + N min, truncated display: the reset is the next whole minute.
                expected = (at(12, 30, 20) + datetime.timedelta(minutes=minutes + 1)).minute
                self.assertEqual(rm.reading_candidates(at(12, 30, 20), roll), {expected})

    def test_english_claim_line_is_read_too(self):
        self.assertEqual(tu_timers(self.SAMPLES["en"][0]), (44, 164))


class ReadingTests(unittest.TestCase):
    def test_one_reading_has_one_candidate_except_right_at_a_minute_flip(self):
        self.assertEqual(rm.reading_candidates(at(12, 30, 20), 13), {44})
        self.assertEqual(rm.reading_candidates(at(12, 30, 0), 13), {43})
        # Within the slack of a flip both neighbours stay possible (the ±1).
        self.assertEqual(rm.reading_candidates(at(12, 30, 1), 13), {43, 44})

    def test_rounding_up_model(self):
        self.assertEqual(rm.reading_candidates(at(12, 30, 20), 14, rm.MODEL_CEIL), {44})

    def test_minute_wrap_and_hour_boundary(self):
        # 12:59:30 + 0 min (truncated): the reset is 13:00 -> minute 0.
        self.assertEqual(rm.reading_candidates(at(12, 59, 30), 0), {0})
        # 12:30:10 + 29 min: 12:59:10 -> 13:00.
        self.assertEqual(rm.reading_candidates(at(12, 30, 10), 29), {0})
        # 23:58:40 + 1 min -> 00:00 of the next day.
        self.assertEqual(rm.reading_candidates(at(23, 58, 40), 1), {0})
        # :59 itself.
        self.assertEqual(rm.reading_candidates(at(12, 10, 30), 48), {59})


class DetectorTests(unittest.TestCase):
    def test_narrowing_the_plus_minus_one(self):
        detector = rm.ResetMinuteDetector()
        detector.observe(at(12, 30, 1), 13)          # {43, 44}
        self.assertIsNone(detector.detected)
        detector.observe(at(12, 35, 40), 8)          # {44}
        self.assertEqual(detector.detected, 44)
        self.assertEqual(detector.agree, 1)
        detector.observe(at(12, 40, 5), 3)           # {44}
        self.assertTrue(detector.confirmed)

    def test_disagreeing_readings_start_again(self):
        detector = rm.ResetMinuteDetector()
        detector.observe(at(12, 30, 20), 13)
        detector.observe(at(12, 31, 20), 12)
        self.assertTrue(detector.confirmed)
        detector.observe(at(12, 32, 20), 20)         # the server now resets at :53
        self.assertEqual(detector.detected, 53)
        self.assertFalse(detector.confirmed)

    def test_sixty_means_rounding_up_and_restarts(self):
        detector = rm.ResetMinuteDetector()
        detector.observe(at(12, 30, 20), 14)         # truncated reading: 45
        detector.observe(at(12, 44, 10), 60)         # only a rounding-up clock shows 60
        self.assertEqual(detector.model, rm.MODEL_CEIL)
        self.assertEqual(detector.detected, 44)
        self.assertEqual(detector.agree, 1)

    def test_claim_line_is_used_only_where_it_shares_the_roll_minute(self):
        detector = rm.ResetMinuteDetector()
        self.assertEqual(detector.observe(at(12, 30, 20), None, 133), frozenset())   # not learnt yet
        detector.observe(at(12, 31, 20), 12, 132)
        self.assertTrue(detector.claim_shares)
        self.assertEqual(detector.observe(at(12, 32, 20), None, 131), {44})
        other = rm.ResetMinuteDetector()
        other.observe(at(12, 31, 20), 12, 100)        # claim ends on another minute here
        self.assertFalse(other.claim_shares)
        self.assertEqual(other.observe(at(12, 32, 20), None, 131), frozenset())

    def test_state_round_trip(self):
        detector = rm.ResetMinuteDetector()
        detector.observe(at(12, 30, 20), 13)
        again = rm.ResetMinuteDetector(json.loads(json.dumps(detector.to_state())))
        again.observe(at(12, 31, 20), 12)
        self.assertTrue(again.confirmed)


class TrackerTests(unittest.TestCase):
    def make(self, manual=None, auto=True, save_result=True, state=None, server_id=None):
        calls = {"adopt": [], "save": [], "persist": [], "log": []}

        def save(minute, expected):
            calls["save"].append((minute, expected))
            return save_result

        tracker = rm.ResetMinuteTracker(
            manual, auto_correct=auto, state=state,
            adopt=lambda minute, correction: calls["adopt"].append((minute, correction)),
            save=save, persist=calls["persist"].append,
            log=lambda message, level: calls["log"].append((level, message)), server_id=server_id)
        return tracker, calls

    def infos(self, calls, level="INFO"):
        return [message for lvl, message in calls["log"] if lvl == level]

    def test_empty_value_adopted_at_once_and_saved_once(self):
        tracker, calls = self.make()
        tracker.observe(at(12, 30, 20), 13)
        self.assertEqual(calls["adopt"], [(44, False)])
        self.assertEqual(calls["save"], [])
        tracker.observe(at(12, 31, 20), 12)
        self.assertEqual(calls["save"], [(44, None)])
        self.assertEqual(self.infos(calls), ["Roll reset minute detected: XX:44 past each hour (saved)."])
        for minute in range(5):
            tracker.observe(at(12, 32 + minute, 20), 11 - minute)
        self.assertEqual(len(calls["save"]), 1)
        self.assertEqual(len(self.infos(calls)), 1)
        self.assertEqual(calls["adopt"], [(44, False)])
        self.assertEqual(tracker.state()["saved"], 44)

    def test_saved_record_is_not_saved_again_after_a_restart(self):
        tracker, _ = self.make()
        tracker.observe(at(12, 30, 20), 13)
        tracker.observe(at(12, 31, 20), 12)
        again, calls = self.make(state=json.loads(json.dumps(tracker.state())))
        again.observe(at(13, 0, 20), 43)
        again.observe(at(13, 1, 20), 42)
        self.assertEqual(calls["save"], [])

    def test_pending_save_is_logged_and_kept_in_the_record(self):
        tracker, calls = self.make(save_result="pending")
        tracker.observe(at(12, 30, 20), 13)
        tracker.observe(at(12, 31, 20), 12)
        self.assertEqual(tracker.state()["pending"], {"minute": 44, "expected": None})
        self.assertEqual(len(self.infos(calls)), 1)

    def test_an_alt_saves_silently(self):
        tracker, calls = self.make(save_result="already")
        tracker.observe(at(12, 30, 20), 13)
        tracker.observe(at(12, 31, 20), 12)
        self.assertEqual(self.infos(calls), [])

    def test_manual_value_kept_when_the_switch_is_off(self):
        tracker, calls = self.make(manual=40, auto=False)
        for step in range(6):
            tracker.observe(at(12, 30 + step, 20), 13 - step)
        self.assertEqual(calls["adopt"], [])
        self.assertEqual(calls["save"], [])
        warns = self.infos(calls, "WARN")
        self.assertEqual(len(warns), 1)
        self.assertIn("keeping your value", warns[0])

    def test_manual_value_corrected_after_three_disagreeing_readings(self):
        tracker, calls = self.make(manual=40)
        tracker.observe(at(12, 30, 20), 13)
        tracker.observe(at(12, 31, 20), 12)   # confirmed: 1st disagreement
        tracker.observe(at(12, 32, 20), 11)   # 2nd
        self.assertEqual(calls["adopt"], [])
        tracker.observe(at(12, 33, 20), 10)   # 3rd
        self.assertEqual(calls["adopt"], [(44, True)])
        self.assertEqual(calls["save"], [(44, 40)])
        self.assertEqual(len(self.infos(calls, "WARN")), 1)
        tracker.observe(at(12, 34, 20), 9)
        self.assertEqual(len(calls["save"]), 1)

    def test_agreeing_manual_value_stays_quiet(self):
        tracker, calls = self.make(manual=44)
        for step in range(5):
            tracker.observe(at(12, 30 + step, 20), 13 - step)
        self.assertEqual((calls["adopt"], calls["save"], self.infos(calls, "WARN")), ([], [], []))

    def test_another_server_forgets_the_record(self):
        tracker, _ = self.make(server_id=1)
        tracker.observe(at(12, 30, 20), 13)
        tracker.observe(at(12, 31, 20), 12)
        other, calls = self.make(state=tracker.state(), server_id=2)
        self.assertIsNone(other.detector.detected)
        self.assertIsNone(other.saved_minute)

    def test_state_is_persisted_only_when_it_changes(self):
        tracker, calls = self.make()
        tracker.observe(at(12, 30, 20), None, None)
        self.assertEqual(calls["persist"], [])
        tracker.observe(at(12, 30, 20), 13)
        self.assertEqual(len(calls["persist"]), 1)


class AnchorTests(unittest.TestCase):
    def test_nearby_boundary_is_pinned_without_a_new_cycle(self):
        anchor = ResetAnchor("roll", 60)
        anchor.observe(at(12, 44, 22), at(12, 30, 20))
        cycle = anchor.cycle_id_for_boundary()
        self.assertFalse(anchor.adopt_minute(44, at(12, 31)))
        self.assertEqual(anchor.next_boundary_at_utc, at(12, 44))
        self.assertEqual(anchor.cycle_id_for_boundary(), cycle)

    def test_a_far_boundary_starts_a_new_schedule(self):
        anchor = ResetAnchor("roll", 60, authoritative_minute=40)
        anchor.advance_through(at(12, 30))
        self.assertTrue(anchor.adopt_minute(44, at(12, 31)))
        self.assertEqual(anchor.next_boundary_at_utc, at(12, 44))
        self.assertEqual(anchor.authoritative_minute, 44)


class FileSaveTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "presets.json")

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, data):
        with open(self.path, "w", encoding="utf-8") as handle:
            json.dump(data, handle)

    def read(self):
        with open(self.path, encoding="utf-8") as handle:
            return json.load(handle)

    def test_only_the_key_changes_and_only_while_it_is_unchanged(self):
        self.write({"A": {"server_reset_minute": None, "min_kakera": 77}, "B": {"x": 1}})
        self.assertTrue(rm.save_minute_to_presets_file(self.path, "A", 44, None))
        self.assertEqual(self.read(), {"A": {"server_reset_minute": 44, "min_kakera": 77}, "B": {"x": 1}})
        self.assertEqual(rm.save_minute_to_presets_file(self.path, "A", 44, None), "already")
        # The user typed 12 meanwhile: their edit wins.
        self.write({"A": {"server_reset_minute": "12"}})
        self.assertFalse(rm.save_minute_to_presets_file(self.path, "A", 44, None))
        self.assertEqual(self.read()["A"]["server_reset_minute"], "12")
        self.assertFalse(rm.save_minute_to_presets_file(self.path, "missing", 44, None))


class _Store:
    def __init__(self, profiles):
        self.profiles = profiles
        self.saves = 0

    def load(self):
        return json.loads(json.dumps(self.profiles), object_pairs_hook=OrderedDict), {}

    def save(self, profiles, tokens):
        self.saves += 1
        self.profiles = json.loads(json.dumps(profiles))


class BridgeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.clock = [1000.0]
        self.store = _Store({"Main": {"profile_id": "p1", "account_role": "main", "server_reset_minute": None,
                                      "min_kakera": 5}})
        self.bridge = UiBridge(self.store, None, schema={"fields": {"server_reset_minute": {"type": "text"}}},
                               state_dir=self.tmp.name, clock=lambda: self.clock[0])

    def tearDown(self):
        self.tmp.cleanup()

    def put_record(self, record):
        with open(os.path.join(self.tmp.name, "mudafork_account_state.json"), "w", encoding="utf-8") as handle:
            json.dump({"version": 1, "accounts": {"p1#1": {"reset_minute": record}}}, handle)

    def test_pending_minute_is_stored_once_through_the_bridge(self):
        self.put_record({"detected": 44, "candidates": [44], "saved": 44, "pending": {"minute": 44, "expected": None}})
        self.bridge.poll()
        self.assertEqual(self.store.profiles["Main"]["server_reset_minute"], 44)
        self.assertEqual(self.store.profiles["Main"]["min_kakera"], 5)
        saves = self.store.saves
        self.clock[0] += 60
        self.bridge.poll()
        self.assertEqual(self.store.saves, saves)
        note = self.bridge.handle("profile.get", {"id": "p1"})["notes"]["server_reset_minute"]
        self.assertEqual(note, "Detected: XX:44 past each hour (saved)")

    def test_an_edit_made_meanwhile_wins(self):
        self.store.profiles["Main"]["server_reset_minute"] = 30
        self.put_record({"detected": 44, "candidates": [44], "pending": {"minute": 44, "expected": None}})
        self.bridge.poll()
        self.assertEqual(self.store.profiles["Main"]["server_reset_minute"], 30)

    def test_note_while_detecting(self):
        self.put_record({"detected": None, "candidates": [43, 44]})
        note = self.bridge.handle("profile.get", {"id": "p1"})["notes"]["server_reset_minute"]
        self.assertEqual(note, "Detecting… (XX:43 or XX:44)")


if __name__ == "__main__":
    unittest.main()


class RuntimeIntegrationTests(unittest.IsolatedAsyncioTestCase):
    """check_status of a real (faked) client: adopt at once, save once into presets.json."""

    async def test_two_status_checks_adopt_and_save_the_minute(self):
        from unittest import mock
        from mudae_core.account_state import AccountStateStore
        from mudae_core.status_keeper import HourlyQuestion
        from test_private_roll_sync_delay import _attach_status_channel, _create_test_client

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        presets_path = os.path.join(tmp.name, "presets.json")
        with open(presets_path, "w", encoding="utf-8") as handle:
            json.dump({"test_account": {"server_reset_minute": None, "min_kakera": 100}}, handle)
        store = AccountStateStore(os.path.join(tmp.name, "mudafork_account_state.json"))
        with mock.patch.object(mudae_bot, "_account_state_store", store):
            client = _create_test_client(server_reset_minute=None, last_tu_snapshot_complete=False,
                                         humanization_enabled=False)
        client._preset_reload.path = presets_path
        channel = _attach_status_channel(client)
        now = datetime.datetime.now(UTC)
        reply_times = iter([now.replace(second=20, microsecond=0), now.replace(second=40, microsecond=0)])
        channel.snapshot = channel.snapshot.replace("Next rolls reset in **60**", "Next rolls reset in **13**")
        send = channel.send

        async def send_with_reply_time(content, **kwargs):
            if content == "$tu":
                client._tu_reply_created_at = next(reply_times)
            return await send(content, **kwargs)

        channel.send = send_with_reply_time
        expected = (now.replace(second=20, microsecond=0) + datetime.timedelta(minutes=14)).minute
        logs = []
        real_log = mudae_bot.BotLogger.log

        def capture(message, preset_name="MudaFork", log_type="INFO", client_ref=None):
            logs.append((log_type, message))
            return real_log(message, preset_name, log_type, client_ref)

        with mock.patch.object(mudae_bot._tu_interval_coordinator, "reserve", return_value=0), \
                mock.patch.object(mudae_bot, "pause_interruptible_sleep", new=mock.AsyncMock(return_value=True)), \
                mock.patch.object(mudae_bot.BotLogger, "log", side_effect=capture), \
                mock.patch.object(mudae_bot, "_account_state_store", store):
            # The real listener stamps the reply time when it captures the reply; the fake does it on send.
            await client._runtime_check_status(client, channel, "$", proceed_to_rolls=False)
            self.assertEqual(client.server_reset_minute, expected)
            self.assertEqual(client.claim_reset_anchor.snap_minute, expected)
            with open(presets_path, encoding="utf-8") as handle:
                self.assertIsNone(json.load(handle)["test_account"]["server_reset_minute"])
            client.status_keeper.question = HourlyQuestion()  # the next hour's check
            mudae_bot.mark_status_dirty(client, {"rolls"}, reason="test")
            await client._runtime_check_status(client, channel, "$", proceed_to_rolls=False)
        self.assertEqual(channel.sent.count("$tu"), 2)
        with open(presets_path, encoding="utf-8") as handle:
            saved = json.load(handle)["test_account"]
        self.assertEqual(saved, {"server_reset_minute": expected, "min_kakera": 100})
        self.assertEqual([m for level, m in logs if level == "INFO" and "Roll reset minute" in m],
                         [rm.detected_line(expected)])
        self.assertEqual(client._preset_reload.initial["server_reset_minute"], expected)
        # Reading the saved file back needs no restart: the account already runs with that minute.
        reread = dict(client._preset_reload.initial, server_reset_minute=expected)
        self.assertEqual(client._preset_reload.restart_required(reread), [])

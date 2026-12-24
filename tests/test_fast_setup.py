import asyncio
import os
import tempfile
import unittest

from mudae_core.account_state import AccountStateStore
from mudae_core.config import ensure_profile_ids, rename_profile
from mudae_core.fast_setup import (
    FAST_SETUP_MESSAGE, FAST_SETUP_SECTION, FastSetup, fast_setup_commands, fast_setup_message, rearm,
    validate_fast_setup_settings,
)

# 6.1.9: the owner's «($setfooter) & ($perstogglebutton 2) will be included on fast setup».
ALL = [FAST_SETUP_MESSAGE, "$setfooter", "$perstogglebutton 2"]
from mudae_core.totals import account_key


class _Sender:
    def __init__(self, result=True):
        self.sent = []
        self.result = result

    async def __call__(self, channel, text):
        if isinstance(self.result, Exception):
            raise self.result
        self.sent.append((channel, text))
        return self.result


def run(coro):
    return asyncio.run(coro)


class FastSetupTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "state.json")
        self.presets = {"Main": {"fast_setup": True}}
        ensure_profile_ids(self.presets)
        self.key = account_key(self.presets["Main"]["profile_id"], 1)

    def tearDown(self):
        self.tmp.cleanup()

    def test_message_is_the_owners_exact_text(self):
        self.assertEqual(
            FAST_SETUP_MESSAGE,
            "$ta claim rolls daily jump kakerareact kakerapower kakerainfo kakerastock jump rt dk vote "
            "jump oh spherestock perk9b perk8 perk8b perk9 omegakeys shop6",
        )
        self.assertEqual(fast_setup_message("$"), FAST_SETUP_MESSAGE)
        self.assertTrue(fast_setup_message("!").startswith("!ta claim rolls"))

    def test_sent_once_then_off(self):
        setup = FastSetup(AccountStateStore(self.path), self.key)
        send = _Sender()
        self.assertTrue(run(setup.run(True, 0, send, "chan")))
        self.assertFalse(run(setup.run(True, 0, send, "chan")))
        self.assertEqual(send.sent, [("chan", text) for text in ALL])
        self.assertFalse(setup.effective_enabled(True, 0))

    def test_off_setting_sends_nothing(self):
        send = _Sender()
        self.assertFalse(run(FastSetup(AccountStateStore(self.path), self.key).run(False, 0, send, "c")))
        self.assertEqual(send.sent, [])

    def test_survives_restart_and_reload(self):
        run(FastSetup(AccountStateStore(self.path), self.key).run(True, 0, _Sender(), "c"))
        send = _Sender()
        fresh = FastSetup(AccountStateStore(self.path), self.key)  # a new process
        self.assertFalse(run(fresh.run(True, 0, send, "c")))
        self.assertEqual(send.sent, [])

    def test_survives_rename(self):
        run(FastSetup(AccountStateStore(self.path), self.key).run(True, 0, _Sender(), "c"))
        rename_profile(self.presets, "Main", "Renamed")
        key = account_key(self.presets["Renamed"]["profile_id"], 1)
        self.assertEqual(key, self.key)
        send = _Sender()
        self.assertFalse(run(FastSetup(AccountStateStore(self.path), key).run(True, 0, send, "c")))
        self.assertEqual(send.sent, [])

    def test_each_account_of_a_profile_is_separate(self):
        store = AccountStateStore(self.path)
        run(FastSetup(store, self.key).run(True, 0, _Sender(), "c"))
        second = account_key(self.presets["Main"]["profile_id"], 2)
        self.assertTrue(FastSetup(store, second).is_due(True, 0))

    def test_send_again_rearms_once(self):
        store = AccountStateStore(self.path)
        setup = FastSetup(store, self.key)
        send = _Sender()
        run(setup.run(True, 0, send, "c"))
        data = rearm({"fast_setup": False, "fast_setup_round": 0})
        self.assertEqual(data, {"fast_setup": True, "fast_setup_round": 1})
        self.assertTrue(run(setup.run(data["fast_setup"], data["fast_setup_round"], send, "c")))
        self.assertFalse(run(setup.run(data["fast_setup"], data["fast_setup_round"], send, "c")))
        self.assertEqual([text for _, text in send.sent], ALL + ALL)

    def test_not_sent_now_is_retried_later(self):
        setup = FastSetup(AccountStateStore(self.path), self.key)
        self.assertFalse(run(setup.run(True, 0, _Sender(result=False), "c")))
        self.assertTrue(setup.is_due(True, 0))
        self.assertTrue(run(setup.run(True, 0, _Sender(), "c")))

    def test_uncertain_send_is_never_repeated(self):
        setup = FastSetup(AccountStateStore(self.path), self.key)
        self.assertFalse(run(setup.run(True, 0, _Sender(result=RuntimeError("net")), "c")))
        self.assertFalse(setup.is_due(True, 0))

    def test_commands_in_order_with_the_accounts_prefix(self):
        self.assertEqual([text for _, text in fast_setup_commands("$")], ALL)
        self.assertEqual([text for _, text in fast_setup_commands("!")][1:], ["!setfooter", "!perstogglebutton 2"])

    def test_commands_are_paced_and_a_stop_leaves_the_rest_for_later(self):
        setup = FastSetup(AccountStateStore(self.path), self.key)
        send, waits = _Sender(), []

        async def stop_after_first(seconds):
            waits.append(seconds)
            return False

        self.assertFalse(run(setup.run(True, 0, send, "c", wait=stop_after_first)))
        self.assertEqual([text for _, text in send.sent], ALL[:1])
        self.assertEqual(len(waits), 1)
        self.assertTrue(setup.is_due(True, 0))
        again = _Sender()
        self.assertTrue(run(setup.run(True, 0, again, "c")))
        self.assertEqual([text for _, text in again.sent], ALL[1:])   # only what was still missing

    def test_a_refused_middle_command_is_tried_again_alone(self):
        setup = FastSetup(AccountStateStore(self.path), self.key)

        class _RefuseSecond(_Sender):
            async def __call__(self, channel, text):
                if text == "$setfooter":
                    return False
                return await super().__call__(channel, text)

        first = _RefuseSecond()
        self.assertFalse(run(setup.run(True, 0, first, "c")))
        self.assertEqual([text for _, text in first.sent], ALL[:1])
        later = _Sender()
        self.assertTrue(run(setup.run(True, 0, later, "c")))
        self.assertEqual([text for _, text in later.sent], ALL[1:])
        self.assertFalse(setup.is_due(True, 0))

    def test_an_uncertain_middle_command_ends_the_round(self):
        setup = FastSetup(AccountStateStore(self.path), self.key)

        class _FailSecond(_Sender):
            async def __call__(self, channel, text):
                if text == "$setfooter":
                    raise RuntimeError("net")
                return await super().__call__(channel, text)

        self.assertFalse(run(setup.run(True, 0, _FailSecond(), "c")))
        self.assertFalse(setup.is_due(True, 0))

    def test_a_round_finished_before_6_1_9_stays_done(self):
        store = AccountStateStore(self.path)
        store.put(self.key, FAST_SETUP_SECTION, {"round": 0, "state": "sent", "at": "2026-11-01T00:00:00+00:00"})
        send = _Sender()
        self.assertFalse(run(FastSetup(store, self.key).run(True, 0, send, "c")))
        self.assertEqual(send.sent, [])

    def test_an_own_message_replaces_only_the_ta_text(self):
        self.assertEqual(fast_setup_message("m!", "  $tuarrange claim $daily  "), "m!tuarrange claim $daily")
        self.assertEqual(fast_setup_message("!", "  "), "!" + FAST_SETUP_MESSAGE[1:])
        setup = FastSetup(AccountStateStore(self.path), self.key)
        send = _Sender()
        self.assertTrue(run(setup.run(True, 0, send, "c", prefix="!", message="$ta claim rolls")))
        self.assertEqual([text for _, text in send.sent], ["!ta claim rolls", "!setfooter", "!perstogglebutton 2"])

    def test_a_second_run_waits_for_the_one_that_is_sending(self):
        setup = FastSetup(AccountStateStore(self.path), self.key)
        sent = []

        async def scenario():
            sending, finish = asyncio.Event(), asyncio.Event()

            async def slow_send(channel, text):
                sent.append(text)
                sending.set()
                await finish.wait()
                return True

            first = asyncio.ensure_future(setup.run(True, 0, slow_send, "c"))
            await sending.wait()
            second = asyncio.ensure_future(setup.run(True, 0, slow_send, "c"))
            await asyncio.sleep(0)
            self.assertEqual(sent, ALL[:1])
            finish.set()
            return await first, await second

        self.assertEqual(run(scenario()), (True, False))
        self.assertEqual(sent, ALL)

    def test_own_message_validation(self):
        for message in ("", " \t", "  $ta claim  ", "$tuarrange " + "x" * 1889):
            with self.subTest(message=message):
                self.assertEqual(validate_fast_setup_settings({"fast_setup_message": message}), [])
        for message in ("$tu", "$ta ", "!ta claim", "$ta claim\nrolls", "$ta " + "x" * 1897, 123):
            with self.subTest(message=message):
                self.assertTrue(validate_fast_setup_settings({"fast_setup_message": message}))

    def test_validation(self):
        self.assertEqual(validate_fast_setup_settings({"fast_setup_round": 2}), [])
        self.assertTrue(validate_fast_setup_settings({"fast_setup_round": -1}))
        self.assertTrue(validate_fast_setup_settings({"fast_setup_round": True}))


if __name__ == "__main__":
    unittest.main()

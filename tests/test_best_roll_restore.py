"""«Claim the best roll…» with $rt, and the «$rt not used» log line, on the real bot wiring (fakes only)."""

import asyncio
import time
import unittest
from types import SimpleNamespace
from unittest import mock

import mudae_bot
from tests.test_kakera_snipe_ownership import _create_test_client, _build_roll_message


class BestRollRestoreTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.bot, self.channel = _create_test_client()
        self.bot.claim_right_available = False
        self.bot.rt_available = True
        self.bot.auto_rt_enabled = True
        self.bot.min_kakera = 300
        self.bot.rt_min_kakera = 150
        self.bot.wishlist = []
        # The claim coordinator is process-wide: a fresh roll id for each test.
        BestRollRestoreTests.next_id = getattr(BestRollRestoreTests, "next_id", 99300) + 1
        self.message, _ = _build_roll_message(self.channel, BestRollRestoreTests.next_id,
                                              self.bot.user.id, self.bot.user.name)
        self.message.embeds[0].description = "Re:Zero\n**170**<:kakera:1>"
        self.claim_button = SimpleNamespace(emoji=SimpleNamespace(name="\U0001f496"), disabled=False,
                                            custom_id="claim", click=mock.AsyncMock())
        self.message.components = [SimpleNamespace(children=[self.claim_button])]
        self.channel.fetch_message = mock.AsyncMock(return_value=self.message)
        self.bot.cached_messages = [self.message]
        self.logs = []
        original_send = self.channel.send

        async def send_and_ack(content, **kwargs):
            sent = await original_send(content, **kwargs)
            if str(content).endswith("rt"):
                # Mudae's ✅ on the $rt command.
                payload = SimpleNamespace(message_id=sent.id, user_id=mudae_bot.TARGET_BOT_ID,
                                          emoji=SimpleNamespace(name="✅"))
                asyncio.get_running_loop().call_later(
                    0.05, lambda: asyncio.ensure_future(self.bot.events["on_raw_reaction_add"](payload)))
            return sent

        self.channel.send = send_and_ack
        # The shared fake loop drops tasks; the claim click needs a real one.
        tasks = []

        def create_task(coroutine):
            task = asyncio.get_running_loop().create_task(coroutine)
            tasks.append(task)
            return task

        self.bot.loop.create_task = create_task
        self.addCleanup(lambda: [task.cancel() for task in tasks])
        cells = dict(zip(self.bot._runtime_claim_character.__code__.co_freevars,
                         self.bot._runtime_claim_character.__closure__))
        cells["verify_snipe_outcome"].cell_contents = mock.AsyncMock(return_value=mudae_bot.ClaimOutcome.SUCCESS)

    async def claim(self, use_restore=True):
        with mock.patch.object(mudae_bot.BotLogger, "log",
                               side_effect=lambda text, *a, **k: self.logs.append(str(text))):
            return await asyncio.wait_for(self.bot._account_link.claim_best_roll(
                self.message.id, self.channel.id, "Rem", 170, "main", True, time.monotonic() + 30, use_restore), 5)

    def sent_rt(self):
        return [text for text in self.channel.sent if str(text).endswith("rt")]

    async def test_no_claim_rt_minimum_met_sends_rt_then_claims(self):
        self.assertTrue(await self.claim())
        self.assertEqual(len(self.sent_rt()), 1)
        self.claim_button.click.assert_awaited()
        # BEST2: one line, after the claim
        self.assertEqual([line for line in self.logs if "the best roll" in line],
                         ["Nothing met the minimum this round; claimed the best roll with $rt: ⁨Rem⁩ (170 ka)"])

    async def test_zero_rt_minimum_never_rt(self):
        self.bot.rt_min_kakera = 0
        self.assertFalse(await self.claim())
        self.assertEqual(self.sent_rt(), [])
        self.claim_button.click.assert_not_awaited()

    async def test_below_rt_minimum_or_auto_rt_off(self):
        for change, why in ((dict(rt_min_kakera=200), "below the $rt minimum of 200"),
                            (dict(auto_rt_enabled=False), "«Use $rt Automatically» is off")):
            with self.subTest(why=why):
                self.setUp()
                for key, value in change.items():
                    setattr(self.bot, key, value)
                self.assertFalse(await self.claim())
                self.assertEqual(self.sent_rt(), [])
                self.assertTrue(any(line.endswith("$rt not used: " + why) for line in self.logs), self.logs)

    async def test_without_the_restore_route_it_still_never_rts(self):
        self.assertFalse(await self.claim(use_restore=False))
        self.assertEqual(self.sent_rt(), [])

    async def test_too_late_in_the_window(self):
        with mock.patch.object(mudae_bot.BotLogger, "log",
                               side_effect=lambda text, *a, **k: self.logs.append(str(text))):
            claimed = await self.bot._account_link.claim_best_roll(
                self.message.id, self.channel.id, "Rem", 170, "main", True, time.monotonic() + 3, True)
        self.assertFalse(claimed)
        self.assertEqual(self.sent_rt(), [])
        self.assertTrue(any("too late in the roll's claim window for $rt" in line for line in self.logs), self.logs)

    def test_restore_precheck_reads_the_accounts_own_settings(self):
        link = self.bot._account_link
        link.is_ready = lambda: True
        self.bot.is_paused = False
        self.assertIsNone(link.best_roll_restore_precheck(self.channel.id, True, 170))
        self.assertEqual(link.best_roll_precheck(self.channel.id), "has no claim now")
        self.assertIsNone(link.best_roll_precheck(self.channel.id, need_claim=False))
        self.bot.rt_only_self_rolls = True
        self.assertEqual(link.best_roll_restore_precheck(self.channel.id, False, 170),
                         "«Private Restore» is on and it is not this account's roll")
        self.assertTrue(link.best_roll_restore_possible())
        self.bot.rt_min_kakera = 0
        self.assertFalse(link.best_roll_restore_possible())


class RtNotUsedLogTests(unittest.IsolatedAsyncioTestCase):
    """A card the claim rules want, claim spent, $rt not spent: one line says why."""

    async def own_roll(self, **state):
        bot, channel = _create_test_client(rolling_enabled=True, enable_reactive_self_snipe_preset=True)
        bot.is_actively_rolling = True
        bot.claim_right_available = False
        bot.rt_available = True
        bot.min_kakera = 300
        bot.current_min_kakera_for_roll_claim = 300
        bot.wishlist = []
        for key, value in state.items():
            setattr(bot, key, value)
        RtNotUsedLogTests.next_id = getattr(RtNotUsedLogTests, "next_id", 99400) + 1
        message, _ = _build_roll_message(channel, RtNotUsedLogTests.next_id, bot.user.id, bot.user.name, client=bot)
        message.embeds[0].description = "Re:Zero\n**400**<:kakera:1>"
        button = SimpleNamespace(emoji=SimpleNamespace(name="\U0001f496"), disabled=False, custom_id="claim",
                                 click=mock.AsyncMock())
        message.components = [SimpleNamespace(children=[button])]
        channel.fetch_message = mock.AsyncMock(return_value=message)
        logs = []
        with mock.patch.object(mudae_bot.BotLogger, "log", side_effect=lambda text, *a, **k: logs.append(str(text))), \
                mock.patch.object(mudae_bot, "pause_interruptible_sleep", mock.AsyncMock(return_value=True)):
            try:
                await asyncio.wait_for(bot.events["on_message"](message), 2)
            except asyncio.TimeoutError:
                pass
        return logs, [text for text in channel.sent if str(text).endswith("rt")]

    async def test_rt_minimum_above_the_card(self):
        logs, sent = await self.own_roll(rt_min_kakera=500)
        self.assertEqual(sent, [])
        self.assertIn("Not claiming rem (400 ka): the claim is used and $rt was not used: "
                      "below the $rt minimum of 500.", logs)

    async def test_auto_rt_off(self):
        logs, sent = await self.own_roll(auto_rt_enabled=False)
        self.assertEqual(sent, [])
        self.assertIn("Not claiming rem (400 ka): the claim is used and $rt was not used: "
                      "«Use $rt Automatically» is off.", logs)

    async def test_rt_sent_when_allowed(self):
        logs, sent = await self.own_roll(rt_min_kakera=150)
        self.assertEqual(len(sent), 1)
        self.assertFalse(any("$rt was not used" in line for line in logs), logs)

    def test_pure_reason(self):
        from mudae_core.claiming import restore_skip_reason
        base = dict(auto_rt_enabled=True, rt_available=True, kakera_value=100, restore_minimum=150)
        self.assertEqual(restore_skip_reason(**base), "below the $rt minimum of 150")
        self.assertIsNone(restore_skip_reason(**dict(base, kakera_value=150)))
        self.assertIsNone(restore_skip_reason(**base, is_wishlist_target=True, restore_for_wishlist=True))
        self.assertEqual(restore_skip_reason(**dict(base, rt_available=False)), "no $rt available")
        self.assertEqual(restore_skip_reason(**dict(base, kakera_value=200), is_snipe=True, rt_only_self_rolls=True),
                         "«Private Restore» is on and it is not your roll")


if __name__ == "__main__":
    unittest.main()

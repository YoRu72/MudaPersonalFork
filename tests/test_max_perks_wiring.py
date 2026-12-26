"""«Max perks» inside the bot: events in, commands out, and who waits for whom."""

import asyncio
import datetime
import os
import tempfile
import unittest
from types import SimpleNamespace as NS
from unittest import mock

import mudae_bot
from mudae_core.account_roles import roll_batch_blocker
from mudae_core.account_state import AccountStateStore
from mudae_core.activity_events import ActivityClassifier
from mudae_core.logs import FEATURES, classify_feature, classify_kind
from mudae_core.shop_upgrade import _Turns
from mudae_core.sphere_give import PERK10_OFF_REASON
from mudae_core.totals import SPHERES
from tests.max_perks_mudae import MaxPerksMudae
from tests.test_kakera_snipe_ownership import _Channel, _create_test_client

MUDAE = mudae_bot.TARGET_BOT_ID
HAREM = {"Alpha Made Up": 20_000, "Beta Made Up": 200, "Gamma": 30_000}


class WiringTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.lines = []

        async def sleep(_client, _seconds, *_args, **_kwargs):
            await asyncio.sleep(0)
            return True

        def log(text, _preset=None, _level="INFO", *_more):
            self.lines.append(text)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        store = AccountStateStore(os.path.join(folder.name, "state.json"))
        for patch in (mock.patch.object(mudae_bot.BotLogger, "log", log),
                      mock.patch.object(mudae_bot, "_account_state_store", store),
                      mock.patch.object(mudae_bot, "pause_interruptible_sleep", sleep)):
            patch.start()
            self.addCleanup(patch.stop)

    def make(self, stock=40_000, harem=HAREM, account_index=1, script=None, **options):
        """A started account whose commands, lists, messages and reactions go through the bot's own event functions."""
        bot, _rolls = _create_test_client(_account_index=account_index, **options)
        upgrader = bot.max_perks.upgrader
        channel = _Channel(5678, lambda: bot)
        bot._fetched_channels[5678] = channel
        upgrader._turns = _Turns()
        upgrader.question_timeout = upgrader.ack_timeout = upgrader.reader.reply_timeout = upgrader.reader.edit_timeout = 0.3
        bot._perk10_sphere_status_seen = True
        bot.account_totals.set_total(SPHERES, stock, "$tu")
        mudae = MaxPerksMudae(harem, stock, buys="skip", script=script, per_page=2, owner=str(bot.user.name))

        def as_message(message):
            return NS(id=message.id, channel=channel, author=NS(id=MUDAE, name="game bot", bot=True),
                      content=getattr(message, "content", ""), embeds=message.embeds, components=message.components,
                      flags=NS(value=0, ephemeral=False), reference=message.reference, interaction=None, mentions=[],
                      guild=channel.guild, created_at=datetime.datetime.now(datetime.timezone.utc), edited_at=None, type=None)

        class Events:
            """Stands where the made-up Mudae expects the upgrader: hands every event to the bot instead."""
            def on_message(_self, message, _text):
                asyncio.ensure_future(bot.events["on_message"](as_message(message)))

            def on_edit(_self, message):
                asyncio.ensure_future(bot.events["on_message_edit"](as_message(message), as_message(message)))

            def on_ack(_self, message_id):
                asyncio.ensure_future(bot.events["on_raw_reaction_add"](
                    NS(message_id=message_id, channel_id=5678, user_id=MUDAE, emoji=NS(name="✅"))))

            def on_refused(_self, message_id):
                asyncio.ensure_future(bot.events["on_raw_reaction_add"](
                    NS(message_id=message_id, channel_id=5678, user_id=MUDAE, emoji=NS(name="⛔"))))
        mudae.upgrader = Events()

        async def send(content, **_more):
            return await mudae.send(channel, content)
        channel.send = send
        upgrader.reader._click = mudae.click

        def create_task(coroutine):
            name = getattr(coroutine, "__qualname__", "")
            if name.startswith(("UpgradeService.", "MaxPerksService.")):
                return asyncio.get_running_loop().create_task(coroutine)
            coroutine.close()
            return None
        bot.loop.create_task = create_task
        return bot, mudae

    async def settle(self, bot):
        if bot.max_perks._task is not None:
            await asyncio.wait_for(asyncio.shield(bot.max_perks._task), 5)

    def change(self, bot, **changes):
        bot.saved_here = {**getattr(bot, "saved_here", bot._preset_reload.active_preset), **changes}
        return bot._preset_reload.apply(dict(bot.saved_here))

    async def test_turning_it_on_maximizes_through_the_bots_own_events(self):
        for script in (None, {"yes": ["tick on the command"]}):
            bot, mudae = self.make(script=script)
            self.change(bot, auto_max_perks=True)
            await self.settle(bot)
            self.assertEqual(mudae.sent, ["$mmz%-z=", "$oiall Alpha Made Up $ Beta Made Up", "yes"], self.lines[-6:])
            self.assertEqual((bot.account_totals.spheres, mudae.stock), (200, 200))
            self.assertIn("Max perks: 2 character(s) finished", bot.max_perks.upgrader.status)
            self.assertTrue(any("after maximizing perks" in line for line in self.lines))

    async def test_the_owners_amount_starts_it_when_the_stock_is_read(self):
        bot, mudae = self.make(stock=29_800)
        self.change(bot, auto_max_perks=True)
        await self.settle(bot)
        self.assertEqual(mudae.sent, [])
        self.change(bot, max_perks_min_spheres=29_800)
        await self.settle(bot)
        self.assertEqual(mudae.answers, ["yes"])
        # A new $tu looks again; perk 10 and the shop are asked at the same moment.
        bot, mudae = self.make(stock=29_800, auto_max_perks=True)
        bot.max_perks.schedule("$tu")
        await self.settle(bot)
        bot.account_totals.set_total(SPHERES, 30_000, "$tu")
        mudae.stock = 30_000
        bot.max_perks.schedule("$tu")
        await self.settle(bot)
        self.assertEqual(mudae.answers, ["yes"])

    async def test_main_and_alts_have_their_own_switch(self):
        for index, name, other in ((1, "auto_max_perks", "side_max_perks"), (2, "side_max_perks", "auto_max_perks")):
            bot, mudae = self.make(account_index=index)
            self.change(bot, **{other: True})
            await self.settle(bot)
            self.assertEqual(mudae.sent, [], name)
            self.change(bot, **{name: True})
            await self.settle(bot)
            self.assertEqual(mudae.answers, ["yes"], name)

    async def test_an_alt_that_maximizes_keeps_its_spheres(self):
        """Giving them to the main at every chance would keep it below the amount for ever."""
        bot, mudae = self.make(stock=5_000, account_index=2, auto_give_spheres=True, side_max_perks=True,
                               main_account_id="4711")
        others = bot.loop.create_task
        gives = []
        bot.loop.create_task = lambda work: (gives.append(asyncio.ensure_future(work)) or gives[-1]
                                             if "run_sphere_give" in work.__qualname__ else others(work))
        self.change(bot, sphere_give_interval_min=31)
        await gives[-1]
        self.assertEqual((mudae.sent, bot.sphere_giver.status), ([], PERK10_OFF_REASON + "."))
        bot.sphere_giver.question_timeout = 0.05
        self.change(bot, side_max_perks=False)
        await gives[-1]
        self.assertEqual((len(gives), mudae.sent), (2, ["$givesp <@4711> 5000"]))

    async def press(self, bot, **changes):
        self.change(bot, max_perks_now_round=1, **changes)
        await self.until_idle(bot)

    async def until_idle(self, bot):
        for _ in range(400):
            await asyncio.sleep(0.005)
            if not bot.max_perks.upgrader.active and not bot.max_perks.upgrader._manual_in_flight:
                break

    async def test_the_now_button(self):
        bot, mudae = self.make(stock=600)
        await self.press(bot)
        self.assertEqual((mudae.answers, bot.account_totals.spheres), (["yes"], 0))
        bot, mudae = self.make(account_index=2)
        await self.press(bot)
        self.assertEqual(mudae.sent, [])
        self.assertTrue(any("«Maximize perks now»" in line and "turn on «Let side accounts maximize perks too»" in line
                            for line in self.lines))
        await asyncio.sleep(0)
        bot, mudae = self.make(account_index=2)
        await self.press(bot, side_max_perks=True, max_perks_min_spheres=1_000_000)
        self.assertEqual(mudae.answers, ["yes"])

    async def test_a_press_that_waits_takes_the_settings_of_when_it_starts(self):
        """Saving another setting meanwhile neither loses the press nor blocks the button."""
        for index, changes, answers, words in (
                (1, {"max_perks_min_spheres": 25_000}, ["yes"], "1 character(s) finished"),
                (1, {"max_perks_keep_spheres": 1_000}, ["n"], "only 4,000 are free"),
                (2, {"side_max_perks": False}, [], "not run — this alt does not maximize perks")):
            with self.subTest(changes=changes):
                bot, mudae = self.make(stock=5_000, harem={"Alpha Made Up": 25_000}, account_index=index, side_max_perks=index == 2)
                self.change(bot, max_perks_daily_cap=9)
                await self.settle(bot)
                self.lines.clear()
                bot.account_totals.set_total(SPHERES, None, "$tu")
                self.change(bot, max_perks_now_round=1)
                for _ in range(5):
                    await asyncio.sleep(0)
                self.change(bot, **changes)
                for _ in range(5):
                    await asyncio.sleep(0)
                self.assertEqual(mudae.sent, [])
                bot.account_totals.set_total(SPHERES, 5_000, "$tu")
                await self.until_idle(bot)
                self.assertEqual(mudae.answers, answers, self.lines)
                self.assertTrue(any(words in line for line in self.lines), self.lines)
                self.assertFalse(any("the settings changed" in line for line in self.lines), self.lines)

    async def test_what_the_shop_saves_is_left(self):
        bot, mudae = self.make(stock=40_000, auto_shop=True, shop_perks=[5])
        bot.shop.upgrader.turns = _Turns()
        bot.shop.upgrader.reserved = lambda _settings: 28_000
        self.change(bot, auto_max_perks=True, max_perks_min_spheres=1_000)
        await self.settle(bot)
        self.assertEqual(mudae.sent[1:], ["$oiall Alpha Made Up $ Beta Made Up", "n", "$oiall Alpha Made Up", "yes"])
        self.assertEqual(bot.account_totals.spheres, 30_000)

    async def test_perk_10_goes_first(self):
        bot, mudae = self.make()
        steps = []
        bot._perk10_task = object()
        wait = bot.max_perks._delay

        async def delay(seconds):
            steps.append((bot.max_perks._wait_to_start(), list(mudae.sent)))
            if len(steps) == 3:
                bot._perk10_task = None
            return await wait(seconds)
        bot.max_perks._delay = delay
        self.change(bot, auto_max_perks=True)
        await self.settle(bot)
        self.assertEqual(steps[:3], [("perk 10 goes first", [])] * 3)
        self.assertEqual(mudae.answers, ["yes"])

    async def test_the_others_wait_while_it_runs(self):
        bot, mudae = self.make()
        seen = []
        send = mudae.send

        async def spy(channel, text):
            service = bot.max_perks
            seen.append((service.holds, bot.shop._busy(), service._busy()))
            return await send(channel, text)
        mudae.send = spy
        self.change(bot, auto_max_perks=True)
        await self.settle(bot)
        self.assertEqual(set(seen), {(True, "maximizing perks", None)})
        self.assertFalse(bot.max_perks.holds)
        self.assertIsNone(bot.shop._busy())
        self.assertIn("max perks run", roll_batch_blocker(maximizing_perks=True))

    async def test_rolls_do_not_wait_for_the_whole_run(self):
        bot, mudae = self.make(script={"ask": [["the question"]]})
        ways = []
        send = mudae.send

        async def rolls_come(channel, text):
            if text.startswith("$oiall"):
                ways.append(asyncio.ensure_future(bot.max_perks.make_way()))
                await asyncio.sleep(0)
            return await send(channel, text)
        mudae.send = rolls_come
        self.change(bot, auto_max_perks=True)
        await self.settle(bot)
        self.assertTrue(await ways[0])
        self.assertEqual((mudae.answers, bot.account_totals.spheres), (["n"], 40_000))
        self.assertIn("rolls are due", bot.max_perks.upgrader.status)

    async def test_a_changed_setting_ends_a_run(self):
        bot, mudae = self.make()
        send = mudae.send

        async def switch_off(channel, text):
            if text.startswith("$oiall"):
                self.change(bot, auto_max_perks=False)
            return await send(channel, text)
        mudae.send = switch_off
        self.change(bot, auto_max_perks=True)
        await self.settle(bot)
        self.assertEqual((mudae.answers, bot.account_totals.spheres), (["n"], 40_000))


class LogTests(unittest.TestCase):
    def test_feature_and_events(self):
        self.assertIn("max_perks", FEATURES)
        line = ("Max perks: spent 15,000 spheres: 1 character(s) finished (Alpha Made Up), Beta Made Up got 5,000 "
                "(25,000 to go); 0 left (1 today).")
        for text in (line, "alt 1: " + line, "Max perks list ($mmz%-z=): sent $mmz%-z=", "Max perks «Maximize perks now»: not run — x."):
            self.assertEqual((classify_feature(text), classify_kind(text)), ("max_perks", "PERK"), text)
        for text in ("Perk 10: upgraded 2 character(s) for 2,000 spheres", "Perk 10 list ($mmz-): sent $mmz-"):
            self.assertEqual(classify_feature(text), "perk10")
        events = ActivityClassifier().classify("SUCCESS", line)
        self.assertEqual([(name, data["spheres"]) for name, data in events], [("max_perks", 15_000)])
        self.assertIn("Alpha Made Up", events[0][1]["message"])
        events = ActivityClassifier().classify("WARN", "Max perks stopped: the game bot refused the command (⛔). Next try in 10 min.")
        self.assertEqual([name for name, _data in events], ["max_perks_stopped"])


if __name__ == "__main__":
    unittest.main()

"""The shop upgrade inside the bot: events in, presses out, and who waits for whom."""

import asyncio
import datetime
import os
import tempfile
from types import SimpleNamespace as NS
import unittest
from unittest import mock

import mudae_bot
from mudae_core import shop_service
from mudae_core.account_state import AccountStateStore
from mudae_core.activity_events import ActivityClassifier
from mudae_core.logs import classify_feature
from mudae_core.totals import SPHERES
from tests.shop_cards import FakeShop
from tests.test_kakera_snipe_ownership import _Channel, _create_test_client

START = {1: 0, 2: 2, 3: 3, 4: 10, 5: 6, 6: 10, 7: 2, 8: 0, 9: 1, 10: 4}
MUDAE = mudae_bot.TARGET_BOT_ID


class WiringTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.lines = []

        async def sleep(_client, _seconds, *_args, **_kwargs):
            await asyncio.sleep(0)
            return True

        def log(text, _preset=None, level="INFO", *_more):
            self.lines.append(text)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        store = AccountStateStore(os.path.join(folder.name, "state.json"))
        for patch in (mock.patch.object(mudae_bot.BotLogger, "log", log),
                      mock.patch.object(mudae_bot, "_account_state_store", store),
                      mock.patch.object(mudae_bot, "pause_interruptible_sleep", sleep)):
            patch.start()
            self.addCleanup(patch.stop)

    def make(self, levels=START, stock=140_000, answers=("edit",), account_index=1, **options):
        """A started account whose shop, messages and reactions go through the bot's own event functions."""
        bot, _rolls = _create_test_client(_account_index=account_index, **{"shop_perks": [5], "shop_auto_pick": False, **options})
        for section in ("shop", "shop_line"):
            bot.shop.upgrader.store.put(bot._totals_key, section, None)
        channel = _Channel(5678, lambda: bot)
        bot._fetched_channels[5678] = channel
        bot.shop.upgrader.turns = shop_service.ShopUpgrader.__init__.__kwdefaults__["turns"].__class__()
        for name, value in (("card_timeout", 0.2), ("result_timeout", 0.2), ("grace", 0.05)):
            setattr(bot.shop.upgrader, name, value)
        bot._perk10_sphere_status_seen = True
        bot.account_totals.set_total(SPHERES, stock, "$tu")
        shop = FakeShop(levels, stock, answers)
        shop.channel = channel

        async def send(content, **_more):
            return await shop.send(channel, content)
        channel.send = send

        class Events:
            """Stands where the shop expects the upgrader: hands every event to the bot instead."""
            async def on_message(_self, message):
                raw = {**message.raw, "author": {"id": str(MUDAE)}, "channel_id": "5678"}
                bot.shop.raw.remember(raw)
                flags = NS(value=raw["flags"], ephemeral=bool(raw["flags"] & 64))
                await bot.events["on_message"](NS(
                    id=message.id, channel=channel, author=NS(id=MUDAE, name="game bot", bot=True), content=raw["content"],
                    embeds=[], components=[], flags=flags, reference=None, interaction=None, mentions=[], guild=channel.guild,
                    created_at=datetime.datetime.now(datetime.timezone.utc)))

            def on_edit(_self, message_id, data, _totals=None):
                asyncio.ensure_future(bot.events["on_raw_message_edit"](
                    NS(message_id=message_id, channel_id=5678, data={**data, "author": {"id": str(MUDAE)}}, cached_message=None)))

            def on_ack(_self, message_id):
                asyncio.ensure_future(bot.events["on_raw_reaction_add"](
                    NS(message_id=message_id, channel_id=5678, user_id=MUDAE, emoji=NS(name="✅"))))
        shop.upgrader = Events()

        class Press:
            def __init__(self, _client, _channel, data, custom_id):
                self.args = (channel, data, custom_id)

            async def click(self):
                return await shop.press(*self.args)
        patch = mock.patch.object(shop_service, "RawButtonPress", Press)
        patch.start()
        self.addCleanup(patch.stop)

        def create_task(coroutine):
            name = getattr(coroutine, "__qualname__", "")
            if name.startswith(("UpgradeService.", "ShopService.", "ShopUpgrader.")):
                return asyncio.get_running_loop().create_task(coroutine)
            coroutine.close()
            return None
        bot.loop.create_task = create_task
        return bot, shop

    async def settle(self, bot):
        if bot.shop._task is not None:
            # Well under a second here; a busy Windows runner has needed more than 5. A real hang still fails.
            await asyncio.wait_for(asyncio.shield(bot.shop._task), 30)

    def change(self, bot, **changes):
        return bot._preset_reload.apply({**dict(bot._preset_reload.active_preset), **changes})

    async def test_turning_it_on_buys_through_the_bots_own_events(self):
        for answers in (["edit"], ["private"], ["tick"], ["question, tick"]):
            with self.subTest(answers=answers):
                bot, shop = self.make(answers=answers)
                self.change(bot, auto_shop=True)
                await self.settle(bot)
                self.assertEqual(shop.bought, [(5, 7), (5, 8), (5, 9), (5, 10)], self.lines)
                self.assertEqual(bot.account_totals.spheres, 4_000)
                self.assertFalse([text for text in shop.sent if "tu" in text])
                self.assertFalse(bot.desync_detected if hasattr(bot, "desync_detected") else False)

    async def test_the_bot_chooses_by_itself_and_reads_the_shop_at_once(self):
        """Nothing is known yet, no sphere stock and games are open: saving the switch alone reads the levels."""
        bot, shop = self.make(shop_auto_pick=True, shop_perks=[])
        bot.account_totals.set_total(SPHERES, None, "$tu")
        bot.sphere_game_counts = {"oh": 1}
        self.change(bot, auto_shop=True)
        await self.settle(bot)
        self.assertEqual((shop.sent, shop.presses, bot.shop.upgrader.levels()), (["$shop"], [], START), self.lines)
        self.change(bot, auto_shop=True, shop_keep_spheres=1)
        await self.settle(bot)
        self.assertEqual(shop.sent, ["$shop"])

    async def test_main_and_alts_have_their_own_switch(self):
        for index, name, other in ((1, "auto_shop", "side_shop"), (2, "side_shop", "auto_shop")):
            bot, shop = self.make(account_index=index)
            self.change(bot, **{other: True})
            await self.settle(bot)
            self.assertEqual(shop.sent, [], name)
            self.change(bot, **{name: True})
            await self.settle(bot)
            self.assertEqual(len(shop.bought), 4, name)

    async def test_the_now_button(self):
        bot, shop = self.make()
        self.change(bot, shop_now_round=1)
        for _ in range(400):
            await asyncio.sleep(0.005)
            if len(shop.bought) == 4 and not bot.shop.upgrader.active:
                break
        self.assertEqual(len(shop.bought), 4, self.lines)
        self.change(bot, shop_keep_spheres=5)   # another save does not press it again
        await asyncio.sleep(0.02)
        self.assertEqual(shop.sent.count("$shop"), 1)

    async def test_an_alt_without_the_alts_switch_ignores_the_now_button(self):
        bot, shop = self.make(account_index=2)
        self.change(bot, shop_now_round=1)
        await asyncio.sleep(0.05)
        self.assertEqual(shop.sent, [])
        self.assertIn("this alt does not use the shop", "\n".join(self.lines))

    async def test_turning_it_off_stops_before_the_next_press(self):
        bot, shop = self.make()
        shop.before_press = lambda: setattr(bot, "auto_shop", False) if len(shop.presses) == 1 else None
        self.change(bot, auto_shop=True)
        await self.settle(bot)
        self.assertEqual(shop.bought, [(5, 7), (5, 8)])

    async def test_a_saved_change_counts_from_the_next_press(self):
        for changes in ({"shop_perks": [3]}, {"shop_perks": []}, {"shop_keep_spheres": 112_000},
                        {"shop_save_up": False, "shop_keep_spheres": 100_000}):
            bot, shop = self.make()
            shop.before_press = lambda: self.change(bot, auto_shop=True, **changes)
            self.change(bot, auto_shop=True)
            await self.settle(bot)
            self.assertEqual((shop.bought, shop.stock), ([(5, 7)], 112_000), changes)

    async def test_an_alts_waiting_request_ends_when_its_switch_goes_off(self):
        bot, shop = self.make(account_index=2)
        bot.account_totals.set_total(SPHERES, None, "$tu")
        self.change(bot, side_shop=True)
        await self.settle(bot)
        shop.sent.clear()
        self.change(bot, side_shop=True, shop_now_round=1)
        await asyncio.sleep(0)
        self.change(bot, side_shop=False, shop_now_round=1)
        bot.account_totals.set_total(SPHERES, 140_000, "$tu")
        await asyncio.sleep(0.05)
        self.assertEqual((shop.sent, shop.bought), ([], []), self.lines)
        self.assertIn("not run — this alt does not use the shop", "\n".join(self.lines))

    async def test_another_accounts_shop_in_the_channel_is_waited_for(self):
        bot, shop = self.make()
        shop.reference = False
        other = NS(id=300000000000000009, name="other", bot=False)
        await bot.events["on_message"](NS(
            id=71, channel=shop.channel, author=other, content="$shop", embeds=[], components=[], flags=NS(value=0, ephemeral=False),
            reference=None, interaction=None, mentions=[], guild=shop.channel.guild, created_at=datetime.datetime.now(datetime.timezone.utc)))
        waits = []
        bot.shop._delay = lambda seconds: self.wait_and_forget(bot, waits, seconds)
        self.change(bot, auto_shop=True)
        await self.settle(bot)
        self.assertGreaterEqual(len(waits), 2)
        self.assertEqual((shop.sent, len(shop.bought)), (["$shop"], 4))

    @staticmethod
    async def wait_and_forget(bot, waits, seconds):
        waits.append(seconds)
        if len(waits) == 3:   # the other shop is long ago now
            bot.shop.upgrader._foreign.clear()
        await asyncio.sleep(0)
        return True

    async def test_rolls_do_not_wait_for_the_whole_perk_and_need_no_new_status(self):
        bot, shop = self.make()
        waits = []
        shop.before_press = lambda: waits or waits.append(asyncio.ensure_future(bot.shop.make_way()))
        self.change(bot, auto_shop=True)
        await self.settle(bot)
        self.assertTrue(await waits[0])
        self.assertLessEqual(len(shop.bought), 2)
        shop.before_press = None
        bot.shop.schedule("test")   # the rest afterwards
        await self.settle(bot)
        self.assertEqual(shop.bought[-1], (5, 10))

    async def test_one_stock_with_perk_10_and_giving(self):
        bot, shop = self.make(stock=100_000)
        self.assertEqual(bot.shop.spheres_left.spheres, 100_000)   # the shop is off
        self.change(bot, auto_shop=True)
        await self.settle(bot)
        self.assertEqual(shop.sent, ["$shop"])
        self.assertEqual((bot.shop.spheres_left.spheres, bot.shop.spheres_to_give.spheres), (0, 0))
        bot.account_totals.set_total(SPHERES, 161_000, "$tu")
        self.assertEqual(bot.shop.spheres_left.spheres, 25_000)
        blocked = bot.perk_upgrader.blocker(
            mudae_bot.Perk10Settings.from_preset({"auto_perk10": True, "perk10_min_spheres": 30_000}),
            stock=bot.shop.spheres_left.spheres, held=bot.shop.spheres_left.held_note)
        self.assertIn("(136,000 are kept for the shop)", blocked)

    async def test_the_keep_of_an_alt_is_left_once_and_by_both(self):
        bot, _shop = self.make(stock=100_000, account_index=2, spheres_keep=2_000)
        self.change(bot, side_shop=True)
        await self.settle(bot)
        self.assertEqual(bot.shop.settings().keep, 2_000)
        bot.account_totals.set_total(SPHERES, 150_000, "$tu")
        self.assertEqual(bot.shop.spheres_left.spheres, 12_000)
        self.assertEqual(bot.shop.spheres_to_give.spheres, 14_000)   # the give itself leaves 2,000: 12,000 go

    async def test_the_others_wait_while_the_shop_is_open(self):
        bot, _shop = self.make()
        seen = []
        original = _shop.press

        async def press(*args):
            seen.append((bot.shop.holds, bot.shop._others_busy(), bot.shop._busy()))
            return await original(*args)
        _shop.press = press
        self.change(bot, auto_shop=True)
        await self.settle(bot)
        self.assertEqual(seen[0], (True, "upgrading in the shop", None))
        self.assertFalse(bot.shop.holds)

    async def test_the_line_on_the_account_follows_the_stock(self):
        bot, _shop = self.make(stock=84_000)
        self.change(bot, auto_shop=True)
        await self.settle(bot)
        store = bot.shop.upgrader.store
        self.assertEqual(store.get(bot._totals_key, "shop_line"),
                         {"text": "Shop perk 5: level 6 → 10, 84,000 of 136,000 spheres.", "have": 84_000, "cost": 136_000})
        bot.account_totals.set_total(SPHERES, 90_000, "$tu")
        bot.shop.refresh()
        self.assertEqual(store.get(bot._totals_key, "shop_line")["have"], 90_000)
        self.change(bot, auto_shop=False)
        self.assertIsNone(store.get(bot._totals_key, "shop_line"))

    async def test_a_shop_opened_by_hand_teaches_the_levels(self):
        bot, shop = self.make(stock=100_000)
        await bot.events["on_message"](NS(
            id=70, channel=shop.channel, author=NS(id=bot.user.id, name="me", bot=False), content="$shop", embeds=[], components=[],
            flags=NS(value=0, ephemeral=False), reference=None, interaction=None, mentions=[], guild=shop.channel.guild,
            created_at=datetime.datetime.now(datetime.timezone.utc)))
        shop.on_shop(70)
        await asyncio.sleep(0.02)
        self.assertEqual(bot.shop.upgrader.levels(), START, self.lines)

    async def test_lines_belong_to_the_shop(self):
        for text in ("Shop perk 10: level 7 bought for 28,000 spheres.", "Shop stopped: x. Next try in 10 min.",
                     "Shop levels: 1: 0, 5: 6.", "Alt 2: Shop waits: off (settings changed)."):
            self.assertEqual(classify_feature(text), "shop", text)
        self.assertEqual(classify_feature("Perk 10: level 3 → 4 (5,000 spheres)"), "perk10")
        kind, event = ActivityClassifier().classify(
            "SUCCESS",
            "Shop: perk 5 is now level 10 (136,000 spheres) — every chosen perk is at level 10.")[0]
        self.assertEqual((kind, event["spheres"], event["message"]),
                         ("shop_upgrade", 136_000, "Shop: perk 5 is now level 10 for 136,000 spheres"))
        kind, event = ActivityClassifier().classify("SUCCESS", "Shop stopped: the game bot refused. Next try in 10 min. Bot said: «no»")[0]
        self.assertEqual((kind, event["message"]), ("shop_stopped", "Shop stopped: the game bot refused"))

if __name__ == "__main__":
    unittest.main()

"""Behaviour hand-ported from the original project (BORROW1), adapted to MudaFork's own structure."""
import asyncio
import unittest
from types import SimpleNamespace
from unittest import mock

import mudae_bot
from mudae_core.totals import SOURCE_TU, SPHERES
from tests.test_account_totals import GAME_FULL
from tests.test_kakera_snipe_ownership import _Channel, _create_test_client


def _bot_message(message_id, channel, content):
    return SimpleNamespace(
        id=message_id, channel=channel, content=content, embeds=[], components=[],
        author=SimpleNamespace(id=mudae_bot.TARGET_BOT_ID, name="Mudae", bot=True),
        interaction=None, interaction_metadata=None, reference=None,
        created_at=None, guild=getattr(channel, "guild", None), mentions=[],
    )


class SphereResultOwnBoardTests(unittest.IsolatedAsyncioTestCase):
    """Item 1: a sphere game result counts only on a board this account's own game produced."""

    def setUp(self):
        patch = mock.patch.object(mudae_bot.BotLogger, "log")
        patch.start()
        self.addCleanup(patch.stop)
        self.bot, self.channel = _create_test_client()
        self.command_channel = _Channel(5678, lambda: self.bot)
        self.bot._fetched_channels[5678] = self.command_channel

    async def test_other_players_result_in_the_same_channel_is_ignored_during_our_game(self):
        bot = self.bot
        bot.account_totals.set_total(SPHERES, 1000, SOURCE_TU)
        bot._sphere_game_response_kind = "oh"
        bot._sphere_game_response_channel_id = self.command_channel.id
        try:
            other = _bot_message(901, self.command_channel, GAME_FULL)
            await bot.events["on_message"](other)
            self.assertEqual(bot.account_totals.spheres, 1000)

            ours = _bot_message(902, self.command_channel, GAME_FULL)
            bot.sphere_runtime.remember_own_board(ours)
            await bot.events["on_message"](ours)
            self.assertEqual(bot.account_totals.spheres, 8635)
        finally:
            bot._sphere_game_response_kind = None
            bot._sphere_game_response_channel_id = None

    async def test_own_board_edit_still_counts_after_the_game_ended(self):
        bot = self.bot
        bot.account_totals.set_total(SPHERES, 1000, SOURCE_TU)
        board = _bot_message(903, self.command_channel, "")
        bot.sphere_runtime.remember_own_board(board)
        edited = _bot_message(903, self.command_channel, GAME_FULL)
        await bot.events["on_message_edit"](board, edited)
        self.assertEqual(bot.account_totals.spheres, 8635)

    def test_board_memory_is_bounded(self):
        for message_id in range(80):
            self.bot.sphere_runtime.remember_own_board(SimpleNamespace(id=message_id))
        self.assertEqual(len(self.bot._own_sphere_board_ids), 50)
        self.assertNotIn(0, self.bot._own_sphere_board_ids)
        self.assertIn(79, self.bot._own_sphere_board_ids)


class Perk10IndependentSwitchesBotTests(unittest.IsolatedAsyncioTestCase):
    """Item 8: «Upgrade perk 10 automatically» is the main's switch, «Let side accounts upgrade too» the alts'."""

    def setUp(self):
        async def sleep(_client, seconds, *args, **kwargs):
            return True

        for patch in (mock.patch.object(mudae_bot.BotLogger, "log"),
                      mock.patch.object(mudae_bot, "pause_interruptible_sleep", sleep)):
            patch.start()
            self.addCleanup(patch.stop)

    def make(self, account_index, **options):
        bot, _channel = _create_test_client(_account_index=account_index, **options)
        command_channel = _Channel(5678, lambda: bot)
        bot._fetched_channels[5678] = command_channel
        bot.perk_upgrader.maybe_upgrade = mock.AsyncMock(return_value=SimpleNamespace(status="skipped", reason="test"))
        fake_create_task = bot.loop.create_task

        def create_task(coroutine):
            # The harness loop drops every task; let the perk-10 pass really run.
            if getattr(coroutine, "__name__", "") == "run_perk10":
                return asyncio.get_running_loop().create_task(coroutine)
            return fake_create_task(coroutine)

        bot.loop.create_task = create_task
        return bot

    async def settle(self, bot):
        task = getattr(bot, "_perk10_task", None)
        if task is not None:
            await asyncio.wait_for(task, 5)

    def settings(self, bot, **changes):
        data = dict(bot._preset_reload.active_preset)
        data.update(changes)
        return data

    async def test_side_switch_alone_schedules_the_alt_with_the_main_switch_off(self):
        alt = self.make(2, auto_perk10=False, side_perk10=False)
        self.assertEqual(mudae_bot.account_role_for(alt), "side")
        self.assertFalse(mudae_bot.perk10_enabled_for(alt))
        changed = alt._preset_reload.apply(self.settings(alt, auto_perk10=False, side_perk10=True))
        self.assertIn("side_perk10", changed)
        self.assertIsNotNone(alt._perk10_task, "turning on side_perk10 alone must schedule the alt")
        await self.settle(alt)
        alt.perk_upgrader.maybe_upgrade.assert_awaited_once()
        self.assertTrue(alt.perk_upgrader.maybe_upgrade.await_args.args[1].enabled)

    async def test_main_does_not_run_with_only_the_side_switch(self):
        main = self.make(1, auto_perk10=False, side_perk10=False)
        self.assertEqual(mudae_bot.account_role_for(main), "main")
        main._preset_reload.apply(self.settings(main, auto_perk10=False, side_perk10=True))
        self.assertIsNone(main._perk10_task)
        self.assertFalse(mudae_bot.perk10_enabled_for(main))
        main.perk_upgrader.maybe_upgrade.assert_not_awaited()

    async def test_a_running_automatic_pass_stops_when_its_switch_is_turned_off(self):
        # Item 6: the automatic pass re-checks this account's switch between commands and before Y.
        for index, on, off in ((1, {"auto_perk10": True}, {"auto_perk10": False}),
                               (2, {"side_perk10": True}, {"side_perk10": False})):
            with self.subTest(account_index=index):
                bot = self.make(index, auto_perk10=False, side_perk10=False)
                bot._preset_reload.apply(self.settings(bot, **on))
                await self.settle(bot)
                busy = bot.perk_upgrader.maybe_upgrade.await_args.kwargs["busy"]
                self.assertIsNone(busy())
                bot._preset_reload.apply(self.settings(bot, **off))
                self.assertEqual(busy(), "automatic perk 10 was turned off")

    async def test_alt_with_the_side_switch_off_does_not_run_when_the_main_switch_is_on(self):
        alt = self.make(2, auto_perk10=False, side_perk10=False)
        alt._preset_reload.apply(self.settings(alt, auto_perk10=True, side_perk10=False))
        self.assertIsNone(alt._perk10_task)
        alt.perk_upgrader.maybe_upgrade.assert_not_awaited()


class Perk10SettingsUiTests(unittest.TestCase):
    def test_side_switch_is_usable_and_its_hint_no_longer_depends_on_the_main_switch(self):
        import json
        import os
        import tempfile
        from pathlib import Path
        from android.generate_schema import main as generate_schema
        root = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as directory:
            generate_schema(str(root), directory)
            with open(os.path.join(directory, "android_schema.json"), encoding="utf-8") as handle:
                fields = json.load(handle)["fields"]
        for key in ("side_perk10", "perk10_min_spheres", "perk10_daily_cap"):
            self.assertNotIn("visible_when", fields[key], key)
        self.assertNotIn("With «Upgrade perk 10 automatically» on", fields["side_perk10"]["description"])
        self.assertIn("whether or not", fields["side_perk10"]["description"])
        for source in ("mudae_preset_editor.py", "ui/shared/fixture.schema.js"):
            text = (root / source).read_text(encoding="utf-8")
            self.assertNotIn("With «Upgrade perk 10 automatically» on", text, source)
            self.assertNotIn("Alts upgrade too only with", text, source)


def _rolling_client(channel_guild_id, target_channel_id=10, cached=True):
    channel = SimpleNamespace(id=target_channel_id, guild=SimpleNamespace(id=channel_guild_id))
    channels = {target_channel_id: channel} if cached else {}
    return SimpleNamespace(target_channel_id=target_channel_id, get_channel=channels.get,
                           _fetched_channels={} if cached else {target_channel_id: channel})


class SharedResetGuildTests(unittest.TestCase):
    """Item 3: a shared roll reset is taken only from the server the bot rolls in."""

    def test_bot_rolling_in_the_same_server_takes_the_reset(self):
        self.assertTrue(mudae_bot._client_rolls_in_guild(_rolling_client(1), 1))

    def test_fetched_roll_channel_is_found_outside_the_gateway_cache(self):
        self.assertTrue(mudae_bot._client_rolls_in_guild(_rolling_client(1, cached=False), 1))

    def test_bot_that_only_shares_membership_ignores_the_reset(self):
        self.assertFalse(mudae_bot._client_rolls_in_guild(_rolling_client(2), 1))

    def test_unknown_roll_channel_or_server_ignores_the_reset(self):
        unknown = SimpleNamespace(target_channel_id=10, get_channel=lambda _cid: None, _fetched_channels={})
        self.assertFalse(mudae_bot._client_rolls_in_guild(unknown, 1))
        self.assertFalse(mudae_bot._client_rolls_in_guild(_rolling_client(1), None))


class HandTuAnyChannelOfTheServerTests(unittest.IsolatedAsyncioTestCase):
    """Item 4: a $tu the owner types by hand is read from any channel of the bot's server."""

    def setUp(self):
        patch = mock.patch.object(mudae_bot.BotLogger, "log")
        patch.start()
        self.addCleanup(patch.stop)
        self.bot, self.channel = _create_test_client()   # rolls in server 777
        self.bot.rt_available = None

    def message(self, message_id, channel, author_id, content):
        message = _bot_message(message_id, channel, content)
        message.author = SimpleNamespace(id=author_id, name="x", bot=author_id == mudae_bot.TARGET_BOT_ID)
        return message

    def tu_reply(self):
        return (f"**{self.bot.user.name}**, you can claim now!\n"
                "You have **7** rolls left. Next rolls reset in **30** min.\n$rt is available!")

    async def send_tu(self, channel, first_id):
        await self.bot.events["on_message"](self.message(first_id, channel, self.bot.user.id, "$tu"))
        await self.bot.events["on_message"](
            self.message(first_id + 1, channel, mudae_bot.TARGET_BOT_ID, self.tu_reply()))

    async def test_tu_in_another_channel_of_the_same_server_is_read(self):
        lounge = _Channel(4545, lambda: self.bot)            # same server (777), not a bot channel
        lounge.guild = SimpleNamespace(id=777, get_member=lambda _member_id: None)
        await self.send_tu(lounge, 9110)
        self.assertIn(9111, self.bot._manual_tu_seen_ids)
        self.assertIs(self.bot.rt_available, True)

    async def test_tu_in_another_server_is_ignored(self):
        elsewhere = _Channel(4444, lambda: self.bot)
        elsewhere.guild = SimpleNamespace(id=888, get_member=lambda _member_id: None)
        await self.send_tu(elsewhere, 9120)
        self.assertNotIn(9121, self.bot._manual_tu_seen_ids)
        self.assertIsNone(self.bot.rt_available)

    async def test_other_hand_commands_there_are_tracked_too(self):
        # BORROW2 C: hand commands from any channel of the bot's own server count (as upstream).
        lounge = _Channel(4545, lambda: self.bot)
        await self.bot.events["on_message"](self.message(9130, lounge, self.bot.user.id, "$givek <@5> 100"))
        self.assertIsNotNone(self.bot.manual_watch.busy_reason())

    async def test_hand_commands_in_another_server_are_not_tracked(self):
        elsewhere = _Channel(4444, lambda: self.bot)
        elsewhere.guild = SimpleNamespace(id=888, get_member=lambda _member_id: None)
        await self.bot.events["on_message"](self.message(9140, elsewhere, self.bot.user.id, "$givek <@5> 100"))
        self.assertIsNone(self.bot.manual_watch.busy_reason())

    async def test_marriage_in_another_channel_of_the_server_uses_the_claim(self):
        lounge = _Channel(4545, lambda: self.bot)
        lounge.guild = SimpleNamespace(id=777, get_member=lambda _member_id: None)
        self.bot.claim_right_available = True
        await self.bot.events["on_message"](self.message(
            9150, lounge, mudae_bot.TARGET_BOT_ID, f"**{self.bot.user.name}** and **Satella** are now married!"))
        self.assertIs(self.bot.claim_right_available, False)

    async def test_marriage_in_another_server_is_ignored(self):
        elsewhere = _Channel(4444, lambda: self.bot)
        elsewhere.guild = SimpleNamespace(id=888, get_member=lambda _member_id: None)
        self.bot.claim_right_available = True
        await self.bot.events["on_message"](self.message(
            9160, elsewhere, mudae_bot.TARGET_BOT_ID, f"**{self.bot.user.name}** and **Satella** are now married!"))
        self.assertIs(self.bot.claim_right_available, True)


async def _nothing(*_args, **_kwargs):
    return None


class _NoStore:
    def get(self, key, section):
        return None

    def put(self, key, section, value):
        pass


class Perk10PromptOwnershipTests(unittest.TestCase):
    """Item 5: a perk-10 «do you really want to spend…» prompt addressed to ANOTHER player is never ours."""

    def setUp(self):
        from mudae_core.perk_upgrade import PerkUpgrader, _Attempt
        self.upgrader = PerkUpgrader(key="1", store=_NoStore(), send=_nothing, click=_nothing,
                                     wait=_nothing, log=lambda message, level: None)
        self.upgrader._attempt = _Attempt(channel_id=5, own_id="1", own_names=("Tester", "tester_alt"))
        self.upgrader._attempt.sent_ids.add(42)

    def owns(self, text, reference_id=None):
        from mudae_core.kakera_give import BotReply
        return self.upgrader._addressed_to_self(BotReply(10, 5, text, reference_id))

    def test_prompt_led_by_another_players_name_is_not_ours(self):
        self.assertFalse(self.owns("Someone, do you really want to spend 1,000 <:spR:1>? (y/n/yes/no)"))
        self.assertFalse(self.owns("**Someone**, do you really want to spend 1,000 <:spR:1>? (y/n/yes/no)"))

    def test_prompt_led_by_our_name_is_ours(self):
        self.assertTrue(self.owns("Tester, do you really want to spend 1,000 <:spR:1>? (y/n/yes/no)"))
        self.assertTrue(self.owns("**tester_alt**, do you really want to spend 1,000 <:spR:1>? (y/n/yes/no)"))

    def test_unaddressed_prompt_and_reply_to_our_command_still_count(self):
        self.assertTrue(self.owns("Do you really want to spend 10,000 <:spR:1> for 10 characters? (y/n/yes/no)"))
        self.assertTrue(self.owns("Do you really want to spend 1,000 <:spR:1>? (y/n/yes/no)", reference_id=42))
        self.assertFalse(self.owns("Do you really want to spend 1,000 <:spR:1>? (y/n/yes/no)", reference_id=77))

    def test_foreign_mention_is_not_ours(self):
        self.assertFalse(self.owns("<@999> do you really want to spend 10,000 <:spR:1> for 10 characters?"))


class EmojiArtworkUnwritableFolderTests(unittest.IsolatedAsyncioTestCase):
    """Item 7: an artwork folder that cannot be created or written stops the retries for the session."""

    def setUp(self):
        import tempfile
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        for patch in (mock.patch.object(mudae_bot, "_mudae_emoji_asset_disabled", False),
                      mock.patch.object(mudae_bot, "MUDAE_EMOJI_ASSET_DIR", self.folder.name + "/art"),
                      mock.patch.object(mudae_bot.BotLogger, "log")):
            patch.start()
            self.addCleanup(patch.stop)
        self.log = mudae_bot.BotLogger.log
        self.emoji = SimpleNamespace(name="kakeraP", id=123)
        self.message = SimpleNamespace(components=[SimpleNamespace(children=[SimpleNamespace(emoji=self.emoji)])])

    def warnings(self):
        return [call for call in self.log.call_args_list if len(call.args) > 2 and call.args[2] == "WARN"]

    async def test_folder_that_cannot_be_created_disables_the_cache_with_one_log_line(self):
        with mock.patch.object(mudae_bot.os, "makedirs", side_effect=PermissionError(13, "denied")) as makedirs, \
                mock.patch.object(mudae_bot.requests, "get") as get:
            await mudae_bot.cache_mudae_emoji_asset(self.emoji)
            await mudae_bot.cache_mudae_emoji_asset(SimpleNamespace(name="kakeraY", id=124))
        self.assertTrue(mudae_bot._mudae_emoji_asset_disabled)
        self.assertEqual(makedirs.call_count, 1)
        get.assert_not_called()
        self.assertEqual(len(self.warnings()), 1)
        loop = SimpleNamespace(create_task=mock.Mock())
        mudae_bot.schedule_mudae_emoji_asset_cache(SimpleNamespace(loop=loop), self.message)
        loop.create_task.assert_not_called()

    async def test_file_that_cannot_be_written_disables_the_cache(self):
        response = SimpleNamespace(content=b"png", raise_for_status=lambda: None)
        with mock.patch.object(mudae_bot.requests, "get", return_value=response), \
                mock.patch("builtins.open", side_effect=PermissionError(13, "denied")):
            await mudae_bot.cache_mudae_emoji_asset(self.emoji)
        self.assertTrue(mudae_bot._mudae_emoji_asset_disabled)
        self.assertEqual(len(self.warnings()), 1)

    async def test_a_download_failure_does_not_disable_the_cache(self):
        def fail(*_args, **_kwargs):
            raise mudae_bot.requests.ConnectionError("offline")

        with mock.patch.object(mudae_bot.requests, "get", side_effect=fail):
            await mudae_bot.cache_mudae_emoji_asset(self.emoji)
        self.assertFalse(mudae_bot._mudae_emoji_asset_disabled)
        self.assertEqual(self.warnings(), [])


if __name__ == "__main__":
    unittest.main()

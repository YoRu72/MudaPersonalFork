"""The Discord interaction table stays bounded and the memory report stays readable (BORROW2 A)."""
import collections
import os
import asyncio
import unittest
from types import SimpleNamespace
from unittest import mock

from mudae_core import memory_diag


class _State:
    """Mimics discord.py-self: stores every interaction without a limit."""

    def __init__(self):
        self._interactions = collections.OrderedDict()

    def parse_interaction_create(self, data):
        self._interactions[int(data["id"])] = data

    def parse_interaction_success(self, data):
        self._interactions[int(data["id"])] = data


class InteractionLimitTests(unittest.TestCase):
    def test_interactions_do_not_pile_up(self):
        cls = type("State", (_State,), {})
        self.assertTrue(memory_diag.install_interaction_limit(cls))
        state = cls()
        for i in range(500):
            state.parse_interaction_create({"id": i})
            state.parse_interaction_success({"id": 10000 + i})
        self.assertEqual(len(state._interactions), memory_diag.INTERACTION_LIMIT)
        self.assertEqual(next(reversed(state._interactions)), 10499)

    def test_plain_dict_table_is_trimmed_oldest_first(self):
        state = SimpleNamespace(_interactions={i: i for i in range(20)})
        self.assertEqual(memory_diag.trim_interactions(state), 5)
        self.assertEqual(list(state._interactions), list(range(5, 20)))

    def test_installing_twice_wraps_once(self):
        cls = type("State", (_State,), {})
        memory_diag.install_interaction_limit(cls)
        self.assertFalse(memory_diag.install_interaction_limit(cls))

    def test_missing_handler_or_table_is_a_no_op(self):
        self.assertFalse(memory_diag.install_interaction_limit(type("Bare", (), {})))
        self.assertFalse(memory_diag.install_interaction_limit(None))
        cls = type("NoTable", (), {"parse_interaction_create": lambda self, data: "kept"})
        self.assertTrue(memory_diag.install_interaction_limit(cls))
        self.assertEqual(cls().parse_interaction_create({}), "kept")   # no _interactions: nothing breaks
        self.assertEqual(memory_diag.trim_interactions(SimpleNamespace(_interactions=5)), 0)

    def test_the_original_handler_error_still_surfaces(self):
        def broken(self, data):
            raise KeyError("id")

        cls = type("Broken", (), {"parse_interaction_create": broken})
        memory_diag.install_interaction_limit(cls)
        with self.assertRaises(KeyError):
            cls().parse_interaction_create({})

    def test_import_of_the_bot_tolerates_the_installed_discord_state(self):
        import mudae_bot
        self.assertIn(mudae_bot._install_interaction_limit(), (True, False))


class _BotRequested(Exception):
    pass


def _bot_options():
    """The options run_bot gives the Discord client."""
    import mudae_bot
    options = {}

    def bot(**kwargs):
        options.update(kwargs)
        raise _BotRequested

    mudae_bot._mobile_runtime_stop_event.clear()
    with mock.patch.object(mudae_bot.commands, "Bot", side_effect=bot):
        try:
            mudae_bot.run_bot("memory-test", {"token": "dummy", "channel_id": 2})
        except _BotRequested:
            pass
    return options


def _member(user_id, **extra):
    user = {"id": str(user_id), "username": "user{}".format(user_id), "discriminator": "0",
            "global_name": None, "avatar": None, "public_flags": 0}
    return dict({"user": user, "roles": [], "joined_at": "2024-01-01T00:00:00+00:00", "nick": None,
                 "avatar": None, "premium_since": None, "flags": 0, "pending": False,
                 "deaf": False, "mute": False}, **extra)


class MemberCacheTests(unittest.TestCase):
    """Busy servers send thousands of member events. Only our own member is needed."""

    OWN_ID = 5

    def _run(self, scenario):
        import discord
        from discord.ext import commands
        options = _bot_options()

        async def main():
            client = commands.Bot(**options)
            client.loop = asyncio.get_running_loop()
            state = client._connection
            state.loop = client.loop
            state.user = discord.ClientUser(state=state, data=dict(
                _member(self.OWN_ID)["user"], email=None, verified=True, mfa_enabled=False,
                locale="en-US", premium_type=0, flags=0, bio="", phone=None))
            state._add_guild_from_data({
                "id": "1", "name": "server", "member_count": 70000, "owner_id": "9",
                "roles": [{"id": "1", "name": "@everyone", "permissions": "3072", "position": 0, "color": 0,
                           "hoist": False, "managed": False, "mentionable": False}],
                "channels": [
                    {"id": "2", "type": 0, "name": "mudae", "position": 0, "permission_overwrites": []},
                    {"id": "3", "type": 2, "name": "voice", "position": 1, "permission_overwrites": [],
                     "bitrate": 64000, "user_limit": 0}],
                "emojis": [], "stickers": [], "features": [], "presences": [], "voice_states": [], "threads": [],
                "members": [_member(self.OWN_ID)],
            })
            scenario(state, state._get_guild(1))
            await asyncio.sleep(0)

        asyncio.run(main())

    def test_member_events_of_others_are_not_kept(self):
        def scenario(state, guild):
            for user_id in range(100, 300):
                state.parse_guild_member_update(_member(user_id, guild_id="1"))
            for user_id in range(300, 500):
                state.parse_guild_member_add(_member(user_id, guild_id="1"))
            self.assertEqual(list(guild._members), [self.OWN_ID])

        self._run(scenario)

    def test_members_are_dropped_when_they_leave_voice(self):
        def scenario(state, guild):
            for channel_id in ("3", None):
                state.parse_voice_state_update({
                    "guild_id": "1", "channel_id": channel_id, "user_id": "100", "member": _member(100),
                    "session_id": "s", "deaf": False, "mute": False, "self_deaf": False, "self_mute": False,
                    "self_video": False, "suppress": False, "request_to_speak_timestamp": None})
            self.assertEqual(list(guild._members), [self.OWN_ID])

        self._run(scenario)

    def test_own_member_still_works(self):
        def scenario(state, guild):
            self.assertTrue(guild.get_channel(2).permissions_for(guild.me).send_messages)
            state.parse_guild_member_update(_member(self.OWN_ID, guild_id="1", nick="renamed"))
            self.assertEqual(guild.get_member(self.OWN_ID).display_name, "renamed")

        self._run(scenario)


class MemoryReportTests(unittest.TestCase):
    def test_report_lists_caches_and_types(self):
        guild = SimpleNamespace(_members={1: 1, 2: 2}, _channels={3: 3})
        state = SimpleNamespace(_guilds={9: guild}, _messages=[1, 2, 3], _interactions={},
                                _guild_presences={9: {1: 1, 2: 2, 3: 3, 4: 4}})
        client = SimpleNamespace(_connection=state, sniped_messages={5}, collected_rolls=[])
        line = memory_diag.memory_report(client)
        self.assertTrue(line.startswith("Memory: rss="))
        for part in ("guilds=1", "members=2", "messages=3", "sniped_messages=1", "top="):
            self.assertIn(part, line)
        self.assertNotIn("collected_rolls", line)

    def test_report_survives_a_bare_client(self):
        line = memory_diag.memory_report(SimpleNamespace(), include_types=False)
        self.assertTrue(line.startswith("Memory: rss="))
        self.assertNotIn("top=", line)

    def test_schedule_is_ten_minutes_then_hourly(self):
        due = [n for n in range(1, 200) if memory_diag.should_report(n)]
        self.assertEqual(due, [10, 70, 130, 190])


class ReleaseFreeMemoryTests(unittest.TestCase):
    def setUp(self):
        self.addCleanup(setattr, memory_diag, "_malloc_trim", memory_diag._malloc_trim)

    def test_freed_pages_are_handed_back(self):
        calls = []
        memory_diag._malloc_trim = lambda pad: calls.append(pad) or 1
        self.assertTrue(memory_diag.release_free_memory())
        self.assertEqual(calls, [0])

    def test_a_platform_without_glibc_does_nothing(self):
        memory_diag._malloc_trim = False
        self.assertFalse(memory_diag.release_free_memory())
        memory_diag._malloc_trim = None
        self.assertIn(memory_diag.release_free_memory(), (True, False))

    def test_the_health_monitor_calls_it_hourly(self):
        with open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "mudae_bot.py"),
                  encoding="utf-8") as handle:
            source = handle.read()
        monitor = source[source.index("async def health_monitor_task("):]
        self.assertIn("release_free_memory()", monitor[:monitor.index("\n    async def ", 10)])


if __name__ == "__main__":
    unittest.main()

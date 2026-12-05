"""The Discord interaction table stays bounded and the memory report stays readable (BORROW2 A)."""
import collections
import unittest
from types import SimpleNamespace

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


class MemoryReportTests(unittest.TestCase):
    def test_report_lists_caches_and_types(self):
        guild = SimpleNamespace(_members={1: 1, 2: 2}, _presences={}, _channels={3: 3})
        state = SimpleNamespace(_guilds={9: guild}, _messages=[1, 2, 3], _interactions={})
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


if __name__ == "__main__":
    unittest.main()

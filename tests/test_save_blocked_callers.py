"""What each caller of the shared save does when the file stays in use (Windows errors simulated; made-up data)."""
import errno
import json
import os
import sys
import tempfile
import unittest
from collections import OrderedDict
from unittest import mock

from mudae_core import config, ui_bridge, versioning
from mudae_core.config import SaveBlockedError
from mudae_core.pc_host import PresetsStore
from mudae_core.ui_bridge import UiBridge

from tests.test_ui_bridge import SCHEMA, FakeRuntime, FakeStore, stored_profile


def winerror(code):
    error = PermissionError(errno.EACCES, "denied")
    error.winerror = code
    return error


class BridgeSaveBlocked(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="save-blocked-")
        store = FakeStore(OrderedDict((("Main", stored_profile("pMAIN0000000001")),)), {})
        self.store = store
        self.bridge = UiBridge(store, FakeRuntime(), schema=SCHEMA, logs_path=os.path.join(self.dir, "x.log"), state_dir=self.dir)

    def call(self, method, **params):
        return json.loads(self.bridge.call(json.dumps({"v": 1, "id": 1, "method": method, "params": params})))

    def test_profile_save_reports_the_friendly_message(self):
        got = self.call("profile.get", id="pMAIN0000000001")["result"]
        with mock.patch.object(self.store, "save", side_effect=SaveBlockedError("presets.json is open in another program or the folder is protected; close it or move MudaFork out of a protected folder.")):
            reply = self.call("profile.save", id="pMAIN0000000001", revision=got["revision"], patch={"min_kakera": 300})
        self.assertFalse(reply["ok"])
        self.assertEqual(reply["error"]["code"], "save_blocked")
        self.assertIn("open in another program", reply["error"]["message"])
        self.assertNotIn("SaveBlockedError", reply["error"]["message"])

    def test_clearing_logs_reports_instead_of_losing_the_change_silently(self):
        with mock.patch.object(ui_bridge, "atomic_write_json", side_effect=SaveBlockedError("x.json is open in another program")):
            reply = self.call("logs.clear")
        self.assertFalse(reply["ok"])
        self.assertEqual(reply["error"]["code"], "storage")
        self.assertIn("open in another program", reply["error"]["message"])

    def test_clear_offset_saved_through_the_shared_helper(self):
        self.assertTrue(self.call("logs.clear")["ok"])
        state = [n for n in os.listdir(self.dir) if n.endswith(".json")]
        self.assertTrue(state)
        self.assertFalse([n for n in os.listdir(self.dir) if n.endswith(".tmp")])


class StoreAndSettings(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="save-blocked-")

    def test_presets_store_save_raises_the_friendly_error_and_keeps_the_old_file(self):
        path = os.path.join(self.dir, "presets.json")
        with open(path, "w", encoding="utf-8") as handle:
            json.dump({"Main": {"profile_id": "pMAIN0000000001"}}, handle)
        secrets = mock.Mock()
        secrets.profile_key.return_value = "k"
        store = PresetsStore(path, secrets)
        store.load = lambda: None
        # Other test modules reload mudae_core; use the config module the store itself resolves at call time.
        live = sys.modules["mudae_core.config"]
        with mock.patch.object(live.os, "replace", side_effect=winerror(5)), mock.patch.multiple(
                live, _REPLACE_RETRY_DELAYS=(0,),
                _write_in_place=mock.Mock(side_effect=live.SaveBlockedError("presets.json is open in another program"))):
            with self.assertRaises(PermissionError) as caught:
                store.save(OrderedDict((("Main", OrderedDict(profile_id="pMAIN0000000001", channel_id="1")),)), {})
        self.assertIn("open in another program", str(caught.exception))
        with open(path, encoding="utf-8") as handle:
            self.assertEqual(json.load(handle), {"Main": {"profile_id": "pMAIN0000000001"}})
        self.assertFalse([n for n in os.listdir(self.dir) if n.endswith(".tmp")])

    def test_store_load_rides_out_a_brief_lock(self):
        path = os.path.join(self.dir, "presets.json")
        with open(path, "w", encoding="utf-8") as handle:
            json.dump({"Main": {"channel_id": "1"}}, handle)
        real_open = open
        calls = {"n": 0}

        def flaky(file, *args, **kwargs):
            if str(file) == path and calls["n"] < 2:
                calls["n"] += 1
                raise winerror(32)
            return real_open(file, *args, **kwargs)

        secrets = mock.Mock()
        secrets.profile_key.side_effect = lambda name, data=None: name
        secrets.get_profile_tokens.return_value = []
        with mock.patch("builtins.open", flaky):
            profiles, _ = PresetsStore(path, secrets).load()
        self.assertIn("Main", profiles)
        self.assertEqual(calls["n"], 2)

    def test_settings_write_survives_a_locked_replace_and_leaves_no_temp(self):
        with open(os.path.join(self.dir, "settings.json"), "w", encoding="utf-8") as handle:
            json.dump({"old": 1}, handle)
        with mock.patch.object(versioning, "get_settings_path", return_value=os.path.join(self.dir, "settings.json")), \
                mock.patch.object(config.os, "replace", side_effect=winerror(32)), mock.patch.object(config, "_REPLACE_RETRY_DELAYS", (0,)):
            versioning._write_settings({"update_channel": "beta"})
        with open(os.path.join(self.dir, "settings.json"), encoding="utf-8") as handle:
            self.assertEqual(json.load(handle), {"old": 1, "update_channel": "beta"})
        self.assertFalse([n for n in os.listdir(self.dir) if n.endswith(".tmp") or ".tmp." in n])

    def test_secret_store_values_leave_no_backup_copy(self):
        path = os.path.join(self.dir, "secrets.json")
        config.atomic_write_json(path, {"a": "old"})
        with mock.patch.object(config.os, "replace", side_effect=winerror(5)), mock.patch.object(config, "_REPLACE_RETRY_DELAYS", (0,)):
            config.atomic_write_json(path, {"a": "new"}, keep_backup=False)
        self.assertFalse(os.path.exists(path + ".bak"))
        with open(path, encoding="utf-8") as handle:
            self.assertEqual(json.load(handle), {"a": "new"})


if __name__ == "__main__":
    unittest.main()

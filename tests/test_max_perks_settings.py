"""«Maximize characters' perks»: its settings in the profile, the generated schema, the editor and the bridge."""

import ast
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from mudae_core import bot_config
from mudae_core.config import validate_preset
from mudae_core.logs import FEATURES
from mudae_core.max_perks import LEAST_PRICE, MAX_PERKS_DEFAULTS, MaxPerksSettings, own_list
from mudae_core.ui_bridge import COMPANION_FIELDS, build_schema, validate_value
from tests.test_ui_bridge import BridgeCase

try:
    import mudae_preset_editor as editor
except ModuleNotFoundError as error:   # a machine without Tk
    if error.name != "tkinter":
        raise
    editor = None

ROOT = Path(__file__).resolve().parents[1]
ROWS = ["auto_max_perks", "max_perks_min_spheres", "side_max_perks", "max_perks_list", "max_perks_keep_spheres",
        "max_perks_daily_cap"]


class _Value:
    def __init__(self, value):
        self.value = value

    def get(self):
        return self.value


class SchemaTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with tempfile.TemporaryDirectory() as out:
            subprocess.run([sys.executable, "-I", str(ROOT / "android" / "generate_schema.py"), str(ROOT), out], check=True)
            cls.fields = build_schema(json.loads(Path(out, "android_schema.json").read_text(encoding="utf-8")))["fields"]

    def test_generated_fields(self):
        self.assertEqual(set(ROWS), set(MAX_PERKS_DEFAULTS))
        for key in ROWS:
            self.assertEqual(self.fields[key]["default"], MAX_PERKS_DEFAULTS[key], key)
            self.assertEqual(self.fields[key]["section"], "Main & alts", key)
            self.assertNotIn("visible_when", self.fields[key], key)   # the alts' switch and the button read them too
            self.assertLessEqual(self.fields[key]["description"].count("."), 2, key)
        self.assertEqual([self.fields[key]["label"] for key in ROWS], [
            "Maximize characters' perks", "When spheres reach this amount or more", "Let side accounts maximize perks too",
            "Characters to take", "Spheres to leave untouched", "Runs a day"])

    def test_they_stand_after_the_perk_10_rows(self):
        first = self.fields["perk10_amount"]["order"] + 1
        self.assertEqual([self.fields[key]["order"] for key in ROWS], list(range(first, first + len(ROWS))))
        self.assertEqual(self.fields["max_perks_now_round"]["order"], self.fields["perk10_now_round"]["order"] + 1)
        self.assertEqual(self.fields["max_perks_now_round"]["widget"], "request_now")

    def test_the_fixture_is_the_generators(self):
        fixture = (ROOT / "ui" / "shared" / "fixture.schema.js").read_text(encoding="utf-8")
        data = json.loads(fixture[fixture.index("{"):fixture.rindex("}") + 1])["fields"]
        for key in ROWS + ["max_perks_now_round"]:
            for name in ("label", "description", "default", "choices", "min", "order"):
                self.assertEqual(data[key].get(name), self.fields[key].get(name), (key, name))

    def test_what_the_page_may_save(self):
        amount = self.fields["max_perks_min_spheres"]
        self.assertIsNone(validate_value(amount, LEAST_PRICE))
        self.assertIsNotNone(validate_value(amount, LEAST_PRICE - 1))
        self.assertIsNotNone(validate_value(self.fields["max_perks_daily_cap"], 0))
        for value, good in (("mmz=", True), ("mmz-", True), ("hybrid", True), ("mmz-10", True), ("mmz", False),
                            ("custom", False), ("$mmz-20", True), ("$divorce Rem", False), ("", False), (None, False)):
            self.assertEqual(validate_value(self.fields["max_perks_list"], value) is None, good, value)
        self.assertEqual(self.fields["max_perks_list"]["picker"], "own_list")
        added = COMPANION_FIELDS["max_perks_own_lists"]
        for value, good in (([], True), (["$mmz-20", "$mmrz"], True), (["$divorce Rem"], False), ("$mmz-20", False),
                            (["$mmz-20"] * 21, False)):
            self.assertEqual(validate_value(added, value) is None, good, value)

    def test_commands_as_the_player_writes_them(self):
        for text, stored in (("$mmz-20", "$mmz-20"), ("  MMZ%-z= ", "$mmz%-z="), ("$mmrz-  $ Some  Series", "$mmrz- $ Some Series")):
            self.assertEqual(own_list(text), stored)
        for text in ("", "$", "$mm", "$mmrk", "$mmzi", "$oiall Rem", "$give Rem <@1>", "$mmz <@123>", "$mmz 123456789012345678",
                     "$mmz-10 | max 5\n$divorce Rem", "$mmz-10\n$divorce Rem", "$mmz " + "a" * 200, None, 5):
            self.assertIsNone(own_list(text), text)


class ProfileTests(unittest.TestCase):
    def test_the_editors_defaults_are_the_modules(self):
        tree = ast.parse((ROOT / "mudae_preset_editor.py").read_text(encoding="utf-8"))
        found = {node.targets[0].id: ast.literal_eval(node.value) for node in tree.body
                 if isinstance(node, ast.Assign) and getattr(node.targets[0], "id", "") in ("DEFAULTS", "MAX_PERKS_LIST_CHOICES")}
        self.assertEqual({key: found["DEFAULTS"][key] for key in ROWS}, MAX_PERKS_DEFAULTS)
        self.assertEqual(list(found["MAX_PERKS_LIST_CHOICES"]), ["mmz=", "mmz-", "hybrid", "mmz-10"])
        example = json.loads((ROOT / "presets.example.json").read_text(encoding="utf-8"))
        for preset in example.values():
            for key in set(ROWS) & set(preset):
                self.assertEqual(preset[key], MAX_PERKS_DEFAULTS[key], key)

    @unittest.skipIf(editor is None, "needs Tk")
    def test_the_editor_keeps_the_request_counter_and_reads_the_fields(self):
        widgets = {"auto_max_perks": _Value(True), "side_max_perks": _Value(False), "max_perks_list": _Value("mmz-"),
                   "max_perks_min_spheres": _Value("45,000"), "max_perks_keep_spheres": _Value("2,000"),
                   "max_perks_daily_cap": _Value("")}
        data = {}
        self.assertEqual(editor.collect_mudafork_fields(widgets, data, {"max_perks_now_round": 4}), [])
        self.assertEqual([data[key] for key in ROWS + ["max_perks_now_round"]], [True, 45000, False, "mmz-", 2000, 3, 4])
        chosen = _Value("$mmz-20")
        chosen.own_lists = ["$mmz-20", "$mmrz"]
        self.assertEqual(editor.collect_mudafork_fields({"max_perks_list": chosen}, data, {}), [])
        self.assertEqual((data["max_perks_list"], data["max_perks_own_lists"]), ("$mmz-20", ["$mmz-20", "$mmrz"]))
        self.assertTrue(editor.collect_mudafork_fields({"max_perks_min_spheres": _Value("100")}, {}, {}))

    def test_a_profile_from_before_starts_at_30000_and_off(self):
        settings = MaxPerksSettings.from_preset({})
        self.assertEqual((settings.enabled, settings.min_spheres, settings.list_kind), (False, 30_000, "mmz="))
        errors = "\n".join(validate_preset({"max_perks_min_spheres": 100}, require_runtime=False))
        self.assertIn("When spheres reach this amount or more", errors)

    def test_a_command_that_is_no_list_is_refused(self):
        def errors(value):
            return "\n".join(validate_preset({"max_perks_list": value}, require_runtime=False))
        self.assertIn("«Characters to take» must be a $mm list", errors("$divorce Rem"))
        self.assertNotIn("Characters to take", errors("$mmz-20"))
        self.assertEqual(MaxPerksSettings.from_preset({"max_perks_list": "$mmz-20"}).list_kind, "$mmz-20")

    def test_every_setting_is_applied_to_a_running_account(self):
        for key in ROWS + ["max_perks_now_round"]:
            self.assertIn(key, bot_config.LIVE_CONFIG_ATTRIBUTES)


class PageTests(BridgeCase):
    def test_the_button_counts_one_request_with_the_settings_in_sight(self):
        profile = self.store.profiles["Main garden"]
        seen = self.ok("profile.get", id="pMAIN0000000001")["revision"]
        profile["max_perks_keep_spheres"] = 5000   # saved by somebody else meanwhile
        refused = self.call("profile.action", id="pMAIN0000000001", action="max_perks_now", revision=seen)
        self.assertEqual(refused["error"]["code"], "conflict")
        now = self.ok("profile.get", id="pMAIN0000000001")["revision"]
        self.ok("profile.action", id="pMAIN0000000001", action="max_perks_now", revision=now)
        self.assertEqual(self.store.profiles["Main garden"]["max_perks_now_round"], 1)

    def test_the_log_filter_has_the_same_features_in_the_same_order(self):
        source = (ROOT / "ui" / "shared" / "model" / "logs.js").read_text(encoding="utf-8")
        block = source[source.index("FEATURES = [") + 12:]
        listed = [name.strip().strip("'") for name in block[:block.index("]")].replace("\n", " ").split(",") if name.strip()]
        self.assertEqual(listed, list(FEATURES))
        self.assertIn("'feature.max_perks': 'Max perks'", (ROOT / "ui" / "shared" / "strings.js").read_text(encoding="utf-8"))

    def test_the_kotlin_screen_has_the_button_too(self):
        source = (ROOT / "android/app/src/main/java/com/mudaremote/android/MainActivity.kt").read_text(encoding="utf-8")
        self.assertIn('"max_perks_now_round" -> requestMaxPerks()', source)
        self.assertIn('"max_perks" to "PERK"', source)


if __name__ == "__main__":
    unittest.main()

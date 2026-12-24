import hashlib
import json
import os
import re
import unittest


PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class ReleaseManifestTests(unittest.TestCase):
    def test_manifest_hashes_match_source_tree(self):
        with open(os.path.join(PROJECT_ROOT, "version.json"), "r", encoding="utf-8") as handle:
            manifest = json.load(handle)
        for entry in manifest["source_files"]:
            path = os.path.join(PROJECT_ROOT, *entry["path"].split("/"))
            with open(path, "rb") as handle:
                actual = hashlib.sha256(handle.read()).hexdigest()
            self.assertEqual(actual, entry["sha256"], entry["path"])

    def test_manifest_contains_every_runtime_core_module(self):
        with open(os.path.join(PROJECT_ROOT, "version.json"), "r", encoding="utf-8") as handle:
            manifest_paths = {entry["path"] for entry in json.load(handle)["source_files"]}
        core_directory = os.path.join(PROJECT_ROOT, "mudae_core")
        expected = {
            "mudae_core/{}".format(filename)
            for filename in os.listdir(core_directory)
            if filename.endswith(".py")
        }
        self.assertTrue(expected.issubset(manifest_paths), sorted(expected - manifest_paths))

    def test_runtime_and_manifest_versions_match(self):
        with open(os.path.join(PROJECT_ROOT, "version.json"), "r", encoding="utf-8") as handle:
            version = json.load(handle)["version"]
        with open(os.path.join(PROJECT_ROOT, "mudae_core", "versioning.py"), "r", encoding="utf-8") as handle:
            match = re.search(r'^CURRENT_VERSION = "([^"]+)"', handle.read(), re.MULTILINE)
        self.assertIsNotNone(match)
        self.assertEqual(match.group(1), version)

        import mudae_bot
        self.assertEqual(mudae_bot.CURRENT_VERSION, version)

        from mudae_core.versioning import CURRENT_VERSION as VERSIONING_VERSION
        from mudae_core import CURRENT_VERSION as CORE_VERSION
        self.assertEqual(VERSIONING_VERSION, version)
        self.assertEqual(CORE_VERSION, version)
    def test_manifest_includes_changelog_for_update_confirmation(self):
        with open(os.path.join(PROJECT_ROOT, "version.json"), "r", encoding="utf-8") as handle:
            changelog = json.load(handle).get("changelog")
        self.assertTrue(changelog)

    def test_executable_manifest_checksum_is_well_formed(self):
        with open(os.path.join(PROJECT_ROOT, "version.json"), "r", encoding="utf-8") as handle:
            manifest = json.load(handle)
        if manifest.get("platforms") == ["android"]:
            # An Android-only release names no Windows exe at all (see AndroidOnlyManifestTests).
            self.assertNotIn("exe_sha256", manifest)
            self.assertNotIn("exe_download_url", manifest)
            return
        expected = manifest["exe_sha256"]
        self.assertTrue(
            expected == "pending-github-actions" or re.fullmatch(r"[0-9a-f]{64}", expected),
            expected,
        )

    def test_release_description_matches_discord_update_log(self):
        with open(os.path.join(PROJECT_ROOT, "version.json"), encoding="utf-8") as handle:
            manifest = json.load(handle)
        notes_path = os.path.join(PROJECT_ROOT, "packaging", "release-notes-v{}.md".format(manifest["version"]))
        with open(notes_path, encoding="utf-8") as handle:
            self.assertEqual(handle.read().strip(), manifest["changelog"].strip())

    def test_windows_release_workflow_targets_manifest_version(self):
        with open(os.path.join(PROJECT_ROOT, "version.json"), encoding="utf-8") as handle:
            manifest = json.load(handle)
        version = manifest["version"]
        workflow_path = os.path.join(PROJECT_ROOT, ".github", "workflows", "windows-release.yml")
        with open(workflow_path, encoding="utf-8") as handle:
            workflow = handle.read()
        if manifest.get("platforms") == ["android"]:
            # Android-only: the Windows workflow keeps the last PC version, so running it stops at its
            # version check instead of publishing an exe for this release.
            self.assertNotIn("RELEASE_VERSION: {}".format(version), workflow)
            return
        self.assertIn("group: windows-release-v{}".format(version), workflow)
        self.assertIn("RELEASE_VERSION: {}".format(version), workflow)
        self.assertIn("RELEASE_TAG: v{}".format(version), workflow)
        self.assertIn("RELEASE_TITLE: MudaFork v{}".format(version), workflow)
        self.assertIn("release-notes-v{}.md".format(version), workflow)


class AndroidOnlyManifestTests(unittest.TestCase):
    """6.1.1 ships for Android only: phones see the new APK and engine, Windows 6.1.0 sees nothing to install."""

    def setUp(self):
        with open(os.path.join(PROJECT_ROOT, "version.json"), encoding="utf-8") as handle:
            self.manifest = json.load(handle)
        if self.manifest.get("platforms") != ["android"]:
            self.skipTest("not an Android-only manifest")

    def test_apk_fields_name_the_app_of_this_tree(self):
        # The same version as the engine, or an older one after a code update without a new APK.
        from mudae_core.versioning import is_newer_version
        m = self.manifest
        self.assertFalse(is_newer_version(m["apk_version"], m["version"]))
        self.assertEqual(m["apk_url"], "https://github.com/YoRu72/MudaPersonalFork/releases/download/v{0}/MudaFork-{0}.apk".format(m["apk_version"]))
        with open(os.path.join(PROJECT_ROOT, "android", "app", "build.gradle.kts"), encoding="utf-8") as handle:
            gradle = handle.read()
        self.assertIn('versionName = "{}"'.format(m["apk_version"]), gradle)
        self.assertIn("versionCode = {}".format(m["apk_version_code"]), gradle)
        for entry in m["source_files"]:
            self.assertIn("/v{}/".format(m["version"]), entry["url"])

    def _discover(self, frozen, current):
        from mudae_core.updater import discover_update_manifest
        manifest = self.manifest

        class Session:
            def get(self, url, timeout=None, headers=None):
                class Response:
                    status_code = 200
                    content = json.dumps(manifest).encode("utf-8")

                    def raise_for_status(self):
                        pass
                return Response()
        return discover_update_manifest(Session(), current_version=current, channel="main", frozen=frozen)

    def test_windows_exe_sees_no_update_and_no_error(self):
        # main's version.json and the latest release's version.json both carry this manifest
        found = self._discover(frozen=True, current="6.1.0")
        self.assertEqual(found["status"], "current")
        self.assertEqual(found["version"], "6.1.0")
        self.assertIsNone(found["manifest"])

    def test_phones_and_source_copies_see_the_new_version(self):
        found = self._discover(frozen=False, current="6.1.0")
        self.assertEqual(found["status"], "available")
        self.assertEqual(found["version"], self.manifest["version"])

    def test_frozen_install_refuses_cleanly_without_an_exe(self):
        import tempfile
        from unittest import mock
        from mudae_core import updater
        with mock.patch.object(updater, "_find_update_powershell", return_value="powershell.exe"):
            with self.assertRaises(updater.UpdateError) as caught:
                updater._stage_frozen_update_locked(None, self.manifest, tempfile.mkdtemp(), "MudaFork.exe")
        self.assertIn("verified executable is not available", str(caught.exception))

    def test_pc_version_list_leaves_out_an_android_only_release(self):
        from mudae_core.versioning import fetch_available_releases

        releases = [
            {"tag_name": "v6.1.1", "prerelease": False, "assets": [
                {"name": "MudaFork-6.1.1.apk", "browser_download_url": "https://github.com/YoRu72/MudaPersonalFork/releases/download/v6.1.1/MudaFork-6.1.1.apk"},
                {"name": "MudaFork-6.1.1.apk.sha256"}, {"name": "version.json"}]},
            {"tag_name": "v6.1.0", "prerelease": False, "assets": [
                {"name": "MudaFork.exe"}, {"name": "version.json"},
                {"name": "MudaFork-6.1.0.apk", "browser_download_url": "https://github.com/YoRu72/MudaPersonalFork/releases/download/v6.1.0/MudaFork-6.1.0.apk"}]},
        ]

        class Session:
            def get(self, url, timeout=None, headers=None):
                class Response:
                    headers = {}

                    def raise_for_status(self):
                        pass

                    def json(self):
                        return releases
                return Response()
        pc = [r["tag"] for r in fetch_available_releases(Session(), platform="pc", channel="main")]
        self.assertEqual(pc, ["v6.1.0"])
        every = [r["tag"] for r in fetch_available_releases(Session(), platform="all", channel="main")]
        self.assertEqual(every, ["v6.1.1", "v6.1.0"])


if __name__ == "__main__":
    unittest.main()

import unittest
from updater import evaluate_release, extract_build_sha


class UpdaterTests(unittest.TestCase):
    def _release(self, sha="bbbbbbb", published="2026-12-31T12:00:00Z"):
        return {
            "tag_name": "latest",
            "body": f"<!-- build_sha: {sha} -->",
            "published_at": published,
            "html_url": "https://github.com/mohamedmagdy233/quran-reminder/releases/tag/latest",
            "assets": [
                {"name": "QuranReminder-Setup.exe", "browser_download_url": "https://example.com/setup.exe"},
                {"name": "QuranReminder-macOS.dmg", "browser_download_url": "https://example.com/app.dmg"},
                {"name": "QuranReminder-Linux.deb", "browser_download_url": "https://example.com/app.deb"},
            ],
        }

    def test_extract_build_sha(self):
        self.assertEqual(extract_build_sha("<!-- build_sha: abc1234deadbeef -->"), "abc1234deadbeef")
        self.assertEqual(extract_build_sha("no sha here"), "")

    def test_no_local_info_skips_update(self):
        self.assertIsNone(evaluate_release(self._release(), {}, system="Linux"))

    def test_same_sha_no_update(self):
        local = {"sha": "bbbbbbb", "built_at": "2026-12-31T11:00:00Z"}
        self.assertIsNone(evaluate_release(self._release(sha="bbbbbbb"), local, system="Linux"))

    def test_within_grace_window_no_update_when_no_sha(self):
        local = {"built_at": "2026-12-31T11:59:00Z"}
        rel = self._release(sha="", published="2026-12-31T12:00:00Z")
        rel["body"] = "no sha"
        self.assertIsNone(evaluate_release(rel, local, system="Windows"))

    def test_reused_latest_tag_old_published_at_still_detects_new_sha(self):
        # Exact real-world bug: GitHub keeps original published_at when updating 'latest' tag!
        local = {"sha": "aaaaaaa", "built_at": "2026-12-31T08:00:00Z"}
        rel = self._release(sha="bbbbbbb", published="2026-12-30T11:48:26Z")
        update = evaluate_release(rel, local, system="Windows")
        self.assertIsNotNone(update)
        self.assertEqual(update["sha"], "bbbbbbb")

    def test_newer_release_detected_per_os(self):
        local = {"sha": "aaaaaaa", "built_at": "2026-12-31T10:00:00Z"}
        win = evaluate_release(self._release(), local, system="Windows")
        mac = evaluate_release(self._release(), local, system="Darwin")
        lin = evaluate_release(self._release(), local, system="Linux")
        self.assertEqual(win["asset_name"], "QuranReminder-Setup.exe")
        self.assertEqual(mac["asset_name"], "QuranReminder-macOS.dmg")
        self.assertEqual(lin["asset_name"], "QuranReminder-Linux.deb")
        self.assertEqual(lin["sha"], "bbbbbbb")

    def test_invalid_payload_safe(self):
        self.assertIsNone(evaluate_release(None, {"sha": "aaa"}, system="Linux"))
        self.assertIsNone(evaluate_release({}, {"sha": "aaa"}, system="Linux"))


if __name__ == "__main__":
    unittest.main()

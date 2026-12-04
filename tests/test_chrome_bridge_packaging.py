import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class ChromeBridgePackagingTests(unittest.TestCase):
    def test_manifest_uses_chrome_mv3_without_native_messaging(self):
        manifest = json.loads((ROOT / "browser-extension" / "manifest.json").read_text())
        self.assertEqual(manifest["manifest_version"], 3)
        self.assertNotIn("nativeMessaging", manifest.get("permissions", []))
        self.assertIn("alarms", manifest.get("permissions", []))
        self.assertIn("scripting", manifest.get("permissions", []))
        self.assertTrue((ROOT / "browser-extension" / "background.js").exists())

    def test_no_native_host_or_registry_installer_remains(self):
        self.assertFalse((ROOT / "native").exists())
        bg = (ROOT / "browser-extension" / "background.js").read_text()
        self.assertIn("ws://127.0.0.1:43127/", bg)
        self.assertNotIn("connectNative", bg)

    def test_background_recovers_discarded_tabs_and_missing_content_script(self):
        bg = (ROOT / "browser-extension" / "background.js").read_text()
        # Memory Saver discard recovery: reload instead of waiting forever.
        self.assertIn("tab.discarded", bg)
        self.assertIn("chrome.tabs.reload", bg)
        # Injection fallback for tabs opened before the extension was enabled.
        self.assertIn("chrome.scripting.executeScript", bg)
        content = (ROOT / "browser-extension" / "content" / "google_translate.js").read_text()
        # The content script must be idempotent under repeated injection and
        # must not rely on timer polling (throttled in hidden tabs).
        self.assertIn("__calcTranslatorBridgeLoaded", content)
        self.assertIn("MutationObserver", content)
        self.assertNotIn("await sleep(", content)

    def test_provider_uses_loopback_websocket_server(self):
        source = (ROOT / "translator" / "google_browser_advanced.py").read_text()
        self.assertIn('server.bind((HOST, PORT))', source)
        self.assertIn('_is_allowed_extension_origin', source)
        self.assertIn('BRIDGE_TOKEN', source)
        self.assertNotIn('EXTENSION_ORIGIN =', source)

    def test_provider_splits_at_google_ui_input_limit(self):
        source = (ROOT / "translator" / "google_browser_advanced.py").read_text()
        self.assertIn('MAX_CHUNK_CHARS = 4500', source)
        self.assertIn('_split_text', source)


if __name__ == "__main__":
    unittest.main()

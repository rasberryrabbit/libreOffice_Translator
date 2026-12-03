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
        self.assertTrue((ROOT / "browser-extension" / "background.js").exists())

    def test_no_native_host_or_registry_installer_remains(self):
        self.assertFalse((ROOT / "native").exists())
        bg = (ROOT / "browser-extension" / "background.js").read_text()
        self.assertIn("ws://127.0.0.1:43127/", bg)
        self.assertNotIn("connectNative", bg)

    def test_provider_uses_loopback_websocket_server(self):
        source = (ROOT / "translator" / "google_browser_advanced.py").read_text()
        self.assertIn('server.bind((HOST, PORT))', source)
        self.assertIn('_is_allowed_extension_origin', source)
        self.assertIn('BRIDGE_TOKEN', source)
        self.assertNotIn('EXTENSION_ORIGIN =', source)


if __name__ == "__main__":
    unittest.main()

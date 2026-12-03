import json
import unittest
from unittest.mock import patch, MagicMock
from translator import create_translator
from translator.google_browser_advanced import GoogleBrowserAdvancedTranslator

class BrowserAdvancedTests(unittest.TestCase):
    def test_factory_returns_browser_provider_without_api_key(self):
        obj = create_translator({"provider":"google_browser_advanced", "target_language":"KO"})
        self.assertIsInstance(obj, GoogleBrowserAdvancedTranslator)

    @patch("translator.google_browser_advanced.socket.create_connection")
    def test_sends_request_and_returns_matching_response(self, connect):
        stream = MagicMock()
        response = {"id":"rid", "ok":True, "text":"번역"}
        stream.readline.return_value = (json.dumps(response)+"\n").encode()
        sock = MagicMock()
        sock.makefile.return_value = stream
        connect.return_value.__enter__.return_value = sock
        obj = GoogleBrowserAdvancedTranslator("", "ja", "KO")
        with patch("translator.google_browser_advanced.uuid.uuid4") as uid:
            uid.return_value.hex = "rid"
            self.assertEqual(obj.translate("こんにちは"), "번역")
        sent = stream.write.call_args[0][0].decode()
        self.assertIn('"text": "こんにちは"', sent)

if __name__ == "__main__": unittest.main()

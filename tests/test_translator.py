import unittest
from unittest.mock import patch

from translator import create_translator, TranslationError
from translator.deepl import DeepLTranslator
from translator.google import GoogleTranslator
from translator.openai import OpenAITranslator


class FactoryTests(unittest.TestCase):
    def test_missing_key(self):
        with self.assertRaises(TranslationError):
            create_translator({"provider": "deepl", "api_key": ""})

    def test_googletrans_does_not_require_api_key(self):
        from translator.googletrans import GoogleTransTranslator
        instance = create_translator({"provider": "googletrans", "api_key": ""})
        self.assertIsInstance(instance, GoogleTransTranslator)

    def test_unknown_provider(self):
        with self.assertRaises(TranslationError):
            create_translator({"provider": "unknown", "provider_options": [], "api_key": "x"})

    def test_removed_google_web_advanced_provider_is_rejected(self):
        with self.assertRaisesRegex(TranslationError, "Unknown provider"):
            create_translator({"provider": "google_advanced", "api_key": "unused"})


FULL_TEXT = "정의는… 반드시 온다. 그러므로 기다려라… 반드시.\n제2장 끝."


class ApiProvidersStaySingleRequestTests(unittest.TestCase):
    """Sentence splitting (with ending validation) is a Google web provider
    workaround for truncated responses. The API-key providers must keep
    receiving the FULL text as exactly one request."""

    @patch("translator.deepl.post_json")
    def test_deepl_sends_full_text_in_one_request(self, mock_post):
        mock_post.return_value = {"translations": [{"text": "T"}]}
        result = DeepLTranslator("key:fx", "", "KO").translate(FULL_TEXT)
        mock_post.assert_called_once()
        payload = mock_post.call_args.args[1]
        self.assertEqual(payload["text"], [FULL_TEXT])
        self.assertEqual(result, "T")

    @patch("translator.google.post_json")
    def test_google_cloud_sends_full_text_in_one_request(self, mock_post):
        mock_post.return_value = {"data": {"translations": [{"translatedText": "T"}]}}
        result = GoogleTranslator("key", "", "KO").translate(FULL_TEXT)
        mock_post.assert_called_once()
        payload = mock_post.call_args.args[1]
        self.assertEqual(payload["q"], [FULL_TEXT])
        self.assertEqual(result, "T")

    @patch("translator.openai.post_json")
    def test_openai_sends_full_text_in_one_request(self, mock_post):
        mock_post.return_value = {"output": [
            {"type": "message",
             "content": [{"type": "output_text", "text": "T"}]},
        ]}
        result = OpenAITranslator("key", "", "KO").translate(FULL_TEXT)
        mock_post.assert_called_once()
        payload = mock_post.call_args.args[1]
        self.assertEqual(payload["input"], FULL_TEXT)
        self.assertEqual(result, "T")


if __name__ == "__main__":
    unittest.main()

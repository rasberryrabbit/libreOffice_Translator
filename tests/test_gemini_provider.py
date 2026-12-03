import json
import unittest
from unittest.mock import patch
from translator import create_translator
from translator.base import TranslationError
from translator.gemini import GeminiTranslator


class FakeResponse:
    def __init__(self, data): self.data = data
    def __enter__(self): return self
    def __exit__(self, *args): return False
    def read(self): return json.dumps(self.data).encode("utf-8")


class GeminiProviderTests(unittest.TestCase):
    def test_create_requires_key(self):
        with self.assertRaises(TranslationError):
            create_translator({"provider": "gemini", "api_key": "", "target_language": "KO"})

    def test_create_gemini_provider(self):
        instance = create_translator({"provider": "gemini", "api_key": "secret",
                                      "target_language": "KO", "gemini_model": "gemini-test"})
        self.assertIsInstance(instance, GeminiTranslator)
        self.assertEqual(instance.model, "gemini-test")

    @patch("translator.gemini.urlopen")
    def test_whole_text_sent_in_one_request_and_response_extracted(self, mock_urlopen):
        source = "第一文。第二文。第三文。"
        mock_urlopen.return_value = FakeResponse({"candidates": [{"content": {"parts": [{"text": "첫째. 둘째. 셋째."}]}}]})
        instance = GeminiTranslator("test-key", "ja", "ko")
        result = instance.translate(source)
        self.assertEqual(result, "첫째. 둘째. 셋째.")
        self.assertEqual(mock_urlopen.call_count, 1)
        request = mock_urlopen.call_args.args[0]
        self.assertEqual(request.get_header("X-goog-api-key"), "test-key")
        body = json.loads(request.data.decode("utf-8"))
        self.assertIn(source, body["contents"][0]["parts"][0]["text"])


if __name__ == "__main__": unittest.main()

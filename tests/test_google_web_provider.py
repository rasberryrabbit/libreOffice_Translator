import json
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs
from translator import create_translator
from translator.google_web import GoogleWebTranslator


class _FakeResponse:
    def __init__(self, payload):
        self.payload = payload
    def __enter__(self):
        return self
    def __exit__(self, *args):
        return False
    def read(self):
        return json.dumps(self.payload, ensure_ascii=False).encode("utf-8")


class GoogleWebProviderTests(unittest.TestCase):
    def test_google_web_does_not_require_api_key(self):
        instance = create_translator({
            "provider": "google_web", "api_key": "",
            "source_language": "", "target_language": "KO",
        })
        self.assertIsInstance(instance, GoogleWebTranslator)

    @patch("translator.google_web.urlopen")
    def test_source_text_is_posted_as_utf8_form_body(self, mock_urlopen):
        source = '「正義……ＡＢＣ！？＃％＆＋＝」'
        translated = '「정의…… ABC!? #％＆＋＝」'
        mock_urlopen.return_value = _FakeResponse([[[translated, source, None, None, 1]]])
        instance = GoogleWebTranslator("", "", "KO")
        result = instance._translate_chunk(source)
        self.assertEqual(result, translated)
        request = mock_urlopen.call_args.args[0]
        self.assertEqual(request.get_method(), "POST")
        self.assertTrue(request.full_url.startswith(instance.ENDPOINT + "?"))
        self.assertNotIn(source, request.full_url)
        self.assertIn("application/x-www-form-urlencoded", request.get_header("Content-type"))
        form = parse_qs(request.data.decode("ascii"), keep_blank_values=True)
        self.assertEqual(form["q"][0], source)
        query = parse_qs(request.full_url.split("?", 1)[1])
        self.assertEqual(query["client"][0], "gtx")
        self.assertEqual(query["sl"][0], "auto")
        self.assertEqual(query["tl"][0], "ko")

    def test_split_text_preserves_every_character(self):
        source = ("ＡＢＣ！？「正義……」\n" * 400)
        chunks = GoogleWebTranslator._split_text(source)
        self.assertEqual("".join(chunks), source)
        self.assertTrue(all(len(chunk) <= GoogleWebTranslator.MAX_CHUNK_CHARS for chunk in chunks))


if __name__ == "__main__":
    unittest.main()

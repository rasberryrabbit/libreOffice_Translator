import json
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs
from translator import create_translator
from translator.google_advanced import GoogleAdvancedTranslator
from translator.base import TranslationError


def _batchexecute_response(translated, source, model=1):
    """A batchexecute body shaped like the real MkEWBc reply (captured 0.5.6)."""
    args = [source, "ja", "ko", True, None, model]
    inner = json.dumps(
        [[None, None, None,
          [[[0, [[[None, 14]], [True]]]], 14], None, None, args],
         [[[None, None, None, None, None,
            [[translated, None, None, None, None, None, source, 1]],
            None, None, []]], "ko", 1, "ja", args],
         "ja", None, None, None, None, [[[0], [[6, 1]]]]],
        ensure_ascii=False)
    payload = json.dumps([["wrb.fr", "MkEWBc", inner, None, None, None,
                           "generic"]], ensure_ascii=False)
    return ")]}'\n430\n%s\n25\n[[\"e\",4,null,null,582]]\n" % payload


class _FakeResponse:
    def __init__(self, raw):
        self.raw = raw
    def __enter__(self):
        return self
    def __exit__(self, *args):
        return False
    def read(self):
        return self.raw.encode("utf-8")


class GoogleAdvancedProviderTests(unittest.TestCase):
    def test_factory_returns_google_advanced_without_api_key(self):
        instance = create_translator({
            "provider": "google_advanced", "api_key": "",
            "source_language": "", "target_language": "KO",
        })
        self.assertIsInstance(instance, GoogleAdvancedTranslator)

    @patch("translator.google_advanced.urlopen")
    def test_sends_mkewbc_rpc_with_advanced_model_flag(self, mock_urlopen):
        source = "猫の手も借りたいほど忙しい。"
        translated = "고양이의 손도 빌리고 싶을 정도로 바빠서 잘 부탁드립니다."
        mock_urlopen.return_value = _FakeResponse(
            _batchexecute_response(translated, source))
        instance = GoogleAdvancedTranslator("", "JA", "KO")
        result = instance._translate_chunk(source)
        self.assertEqual(result, translated)
        request = mock_urlopen.call_args.args[0]
        self.assertEqual(request.get_method(), "POST")
        self.assertTrue(request.full_url.startswith(instance.ENDPOINT + "?"))
        self.assertIn("rpcids=MkEWBc", request.full_url)
        # The captured web-UI request shape: 6th argument selects the model.
        freq = parse_qs(request.data.decode("ascii"), encoding="utf-8")["f.req"][0]
        self.assertIn("MkEWBc", freq)
        self.assertIn(source, freq)
        self.assertIn(', 1, null, 1]', freq)

    @patch("translator.google_advanced.urlopen")
    def test_classic_model_flag_can_be_selected(self, mock_urlopen):
        source = "猫の手も借りたいほど忙しい。"
        translated = "고양이의 손도 빌리고 싶을 정도로 바빠서 잘 부탁드립니다."
        mock_urlopen.return_value = _FakeResponse(
            _batchexecute_response(translated, source, model=2))
        instance = GoogleAdvancedTranslator("", "JA", "KO")

        class Classic(GoogleAdvancedTranslator):
            MODEL = 2

        instance = Classic("", "JA", "KO")
        self.assertEqual(instance._translate_chunk(source), translated)
        freq = parse_qs(mock_urlopen.call_args.args[0].data.decode("ascii"),
                        encoding="utf-8")["f.req"][0]
        self.assertIn(', 1, null, 2]', freq)

    @patch("translator.google_advanced.urlopen")
    def test_echoed_source_raises(self, mock_urlopen):
        source = "猫の手も借りたいほど忙しい。"
        # Degradation signature observed on flagged clients (0.5.6): the
        # source comes back untranslated.
        mock_urlopen.return_value = _FakeResponse(
            _batchexecute_response(source, source))
        instance = GoogleAdvancedTranslator("", "JA", "KO")
        with self.assertRaises(TranslationError):
            instance._translate_chunk(source)

    @patch("translator.google_advanced.urlopen")
    def test_short_or_non_cjk_echo_passes(self, mock_urlopen):
        mock_urlopen.return_value = _FakeResponse(
            _batchexecute_response("BANANA", "BANANA"))
        instance = GoogleAdvancedTranslator("", "EN", "KO")
        # A short latin echo (proper nouns, codes) is not a degradation.
        self.assertEqual(instance._translate_chunk("BANANA"), "BANANA")

    @patch("translator.google_advanced.urlopen")
    def test_sentence_units_translate_one_request_each(self, mock_urlopen):
        source = "正義は勝つ。それから…終わる。"
        responses = [
            _FakeResponse(_batchexecute_response("정의는 이긴다.", source)),
            _FakeResponse(_batchexecute_response("그리고…", "それから…")),
            _FakeResponse(_batchexecute_response("끝난다.", "終わる。")),
        ]
        mock_urlopen.side_effect = responses
        instance = GoogleAdvancedTranslator("", "JA", "KO")
        result = instance.translate(source)
        self.assertEqual(mock_urlopen.call_count, 3)
        # Empty source separators are preserved (no whitespace was there).
        self.assertEqual(result, "정의는 이긴다.그리고…끝난다.")

    def test_extract_translation_ignores_garbage(self):
        self.assertEqual(GoogleAdvancedTranslator._extract_translation(")]}'\njunk"), "")
        self.assertEqual(GoogleAdvancedTranslator._extract_translation(""), "")
        self.assertEqual(GoogleAdvancedTranslator._extract_translation("[[\"e\",4]]"), "")


if __name__ == "__main__":
    unittest.main()

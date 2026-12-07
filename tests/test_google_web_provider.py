import json
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs
from translator import create_translator
from translator.google_web import GoogleWebTranslator
from translator.text_utils import truncation_check_enabled


class FakeResponse:
    def __init__(self, payload): self.payload = payload
    def __enter__(self): return self
    def __exit__(self, *args): return False
    def read(self): return json.dumps(self.payload, ensure_ascii=False).encode("utf-8")


class GoogleWebProviderTests(unittest.TestCase):
    def test_google_web_does_not_require_api_key(self):
        instance = create_translator({"provider": "google_web", "api_key": "",
                                      "source_language": "", "target_language": "KO"})
        self.assertIsInstance(instance, GoogleWebTranslator)

    @patch("translator.google_web.urlopen")
    def test_source_text_is_posted_as_utf8_form_body(self, mock_urlopen):
        source = '「正義……ＡＢＣ！？＃％＆＋＝」'
        translated = '「정의…… ABC!? #％＆＋＝」'
        mock_urlopen.return_value = FakeResponse([[[translated, source, None, None, 1]]])
        instance = GoogleWebTranslator("", "", "KO")
        self.assertEqual(instance._translate_chunk(source), translated)
        request = mock_urlopen.call_args.args[0]
        self.assertEqual(request.get_method(), "POST")
        self.assertNotIn(source, request.full_url)
        form = parse_qs(request.data.decode("ascii"), keep_blank_values=True)
        self.assertEqual(form["q"][0], source)

    @patch("translator.google_web.urlopen")
    def test_multiple_sentences_are_sent_together_in_one_request(self, mock_urlopen):
        source = "第一文。第二文。第三文。"
        mock_urlopen.return_value = FakeResponse([[["첫째.둘째.셋째.", source, None, None, 1]]])
        result = GoogleWebTranslator("", "ja", "ko").translate(source)
        self.assertEqual(result, "첫째.둘째.셋째.")
        self.assertEqual(mock_urlopen.call_count, 1)
        self.assertEqual(parse_qs(mock_urlopen.call_args.args[0].data.decode("ascii"))["q"][0], source)

    def test_split_text_is_only_for_transport_limit_and_preserves_characters(self):
        source = ("ＡＢＣ！？「正義……」\n" * 1000)
        chunks = GoogleWebTranslator._split_text(source)
        self.assertEqual("".join(chunks), source)
        self.assertTrue(all(len(chunk) <= GoogleWebTranslator.MAX_CHUNK_CHARS for chunk in chunks))


    def test_truncated_whole_response_recovers_remaining_sentences(self):
        source = "「第一文。第二文。第三文。」"
        # Non-ja source: 0.5.30 only converts corner brackets for ja, so this
        # keeps exercising the recovery machinery with the brackets intact.
        instance = GoogleWebTranslator("", "ko", "ko")
        with patch.object(instance, "_translate_chunk",
                          side_effect=["첫째.", "둘째.셋째."]) as request:
            result = instance.translate(source)
        self.assertEqual(result, "「첫째.둘째.셋째.」")
        self.assertEqual(request.call_count, 2)
        self.assertEqual(request.call_args_list[0].args[0], "第一文。第二文。第三文。")
        self.assertEqual(request.call_args_list[1].args[0], "第二文。第三文。")

    def test_mid_sentence_cut_retries_whole_text_without_appending_duplicate(self):
        source = "「第一文。第二文。」"
        instance = GoogleWebTranslator("", "ko", "ko")
        with patch.object(instance, "_translate_chunk",
                          side_effect=["途中で切れた", "첫째.둘째."]) as request:
            result = instance.translate(source)
        self.assertEqual(result, "「첫째.둘째.」")
        self.assertEqual(request.call_count, 2)
        self.assertEqual(request.call_args_list[1].args[0], "第一文。第二文。")

    def test_truncation_recovery_fails_instead_of_returning_incomplete_text(self):
        source = "「첫째 문장. 둘째 문장.」"
        instance = GoogleWebTranslator("", "ko", "ko")
        with patch.object(instance, "_translate_chunk",
                          side_effect=["첫 문장.", "둘째 문장"]):
            with self.assertRaisesRegex(Exception, "truncated, unrecoverable"):
                instance.translate(source)

    def test_truncation_check_is_skipped_without_fragile_characters(self):
        # 0.5.26: no … 「 」 〜 ― 『 』 in the source -> the terminal-run count
        # comparison and tail recovery are skipped even when the counts do
        # not match. The reply ends with punctuation, so the 0.5.27
        # final-ending check is satisfied and no re-request happens either.
        source = "第一文。第二文。"
        instance = GoogleWebTranslator("", "ja", "ko")
        with patch.object(instance, "_translate_chunk",
                          side_effect=["途中で切れた。"]) as request:
            result = instance.translate(source)
        self.assertEqual(result, "途中で切れた。")
        self.assertEqual(request.call_count, 1)

    def test_truncation_check_is_skipped_for_non_korean_targets(self):
        source = "「第一文。第二文。」"
        instance = GoogleWebTranslator("", "ko", "en")
        with patch.object(instance, "_translate_chunk",
                          side_effect=["途中で切れた。"]) as request:
            result = instance.translate(source)
        self.assertEqual(result, "「途中で切れた。」")
        self.assertEqual(request.call_count, 1)

    def test_mid_sentence_cut_without_gate_is_retried_then_rejected(self):
        # 0.5.27: the final-ending comparison runs for every request. A reply
        # that stops mid-sentence is re-requested whole once; when the ending
        # is still missing the request fails instead of writing incomplete text.
        source = "第一文。第二文。"
        instance = GoogleWebTranslator("", "ja", "ko")
        with patch.object(instance, "_translate_chunk",
                          side_effect=["途中で切れた", "やっぱり途中まで"]) as request:
            with self.assertRaisesRegex(Exception, "lost the final sentence ending"):
                instance.translate(source)
        self.assertEqual(request.call_count, 2)

    def test_mid_sentence_cut_recovers_by_whole_request_without_gate(self):
        source = "第一文。第二文。"
        instance = GoogleWebTranslator("", "ja", "ko")
        with patch.object(instance, "_translate_chunk",
                          side_effect=["途中で切れた", "첫째.둘째."]) as request:
            result = instance.translate(source)
        self.assertEqual(result, "첫째.둘째.")
        self.assertEqual(request.call_count, 2)

    def test_truncation_check_gate_conditions(self):
        for ch in "…「」〜―『』":
            self.assertTrue(truncation_check_enabled("가" + ch + "나", "KO"), repr(ch))
            self.assertFalse(truncation_check_enabled("가" + ch + "나", "EN"), repr(ch))
        self.assertFalse(truncation_check_enabled("第一文。第二文。", "KO"))
        self.assertFalse(truncation_check_enabled("「第一文」", "en"))
        self.assertFalse(truncation_check_enabled("", "KO"))


if __name__ == "__main__": unittest.main()

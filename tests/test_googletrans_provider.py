import json
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs
from translator.googletrans import GoogleTransTranslator


class FakeResponse:
    def __init__(self, payload): self.payload = payload
    def __enter__(self): return self
    def __exit__(self, *args): return False
    def read(self): return json.dumps(self.payload, ensure_ascii=False).encode("utf-8")


class GoogleTransTests(unittest.TestCase):
    @patch("translator.googletrans.urlopen")
    def test_multiple_sentences_are_sent_together_in_one_post(self, mock_urlopen):
        source = "「そうかもしれません……でも、ナッシャー卿……恐怖です。」"
        mock_urlopen.return_value = FakeResponse([[["그럴지도 몰라요……하지만 나셔 경……두려워요.", source, None, None, 1]]])
        result = GoogleTransTranslator("", "ja", "ko").translate(source)
        self.assertEqual(result, "「그럴지도 몰라요……하지만 나셔 경……두려워요.」")
        self.assertEqual(mock_urlopen.call_count, 1)
        request = mock_urlopen.call_args.args[0]
        self.assertEqual(request.get_method(), "POST")
        self.assertEqual(parse_qs(request.data.decode("ascii"))["q"][0], "そうかもしれません……でも、ナッシャー卿……恐怖です。")
        self.assertNotIn(source, request.full_url)

    def test_split_is_transport_only_and_preserves_ellipsis_pair(self):
        source = "A" * 4999 + "……" + "B" * 100
        chunks = GoogleTransTranslator._split_text(source)
        self.assertEqual("".join(chunks), source)
        self.assertTrue(all(len(chunk) <= GoogleTransTranslator.MAX_CHUNK_CHARS for chunk in chunks))
        for left, right in zip(chunks, chunks[1:]):
            self.assertFalse(left.endswith("…") and right.startswith("…"))


    def test_truncated_whole_response_recovers_remaining_sentences(self):
        source = "「第一文。第二文。第三文。」"
        instance = GoogleTransTranslator("", "ja", "ko")
        with patch.object(instance, "_translate_chunk",
                          side_effect=["첫째.", "둘째.셋째."]) as request:
            result = instance.translate(source)
        self.assertEqual(result, "「첫째.둘째.셋째.」")
        self.assertEqual(request.call_count, 2)
        self.assertEqual(request.call_args_list[0].args[0], "第一文。第二文。第三文。")
        self.assertEqual(request.call_args_list[1].args[0], "第二文。第三文。")

    def test_mid_sentence_cut_retries_whole_text_without_appending_duplicate(self):
        source = "第一文。第二文。"
        instance = GoogleTransTranslator("", "ja", "ko")
        with patch.object(instance, "_translate_chunk",
                          side_effect=["途中で切れた", "첫째.둘째."]) as request:
            result = instance.translate(source)
        self.assertEqual(result, "첫째.둘째.")
        self.assertEqual(request.call_count, 2)
        self.assertEqual(request.call_args_list[1].args[0], source)

    def test_truncation_recovery_fails_instead_of_returning_incomplete_text(self):
        source = "첫째 문장. 둘째 문장."
        instance = GoogleTransTranslator("", "ko", "ja")
        with patch.object(instance, "_translate_chunk",
                          side_effect=["첫 문장.", "둘째 문장"]):
            with self.assertRaisesRegex(Exception, "truncated, unrecoverable"):
                instance.translate(source)


if __name__ == "__main__": unittest.main()

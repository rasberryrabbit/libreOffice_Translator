import json
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from translator.base import TranslationError
from translator.google_web import GoogleWebTranslator
from translator.googletrans import GoogleTransTranslator
from translator.text_utils import (split_translation_units, translate_by_units,
                                   terminal_punctuation, validate_unit_ending)


def _rejoin(units):
    return "".join(lead + core + separator for lead, core, separator in units)


def _cores(text):
    return [core for _lead, core, _separator in split_translation_units(text)]


class _FakeResponse:
    def __init__(self, payload):
        self.payload = payload

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self):
        return json.dumps(self.payload, ensure_ascii=False).encode("utf-8")


class SplitTranslationUnitsTests(unittest.TestCase):
    def test_units_reconstruct_the_original_text_exactly(self):
        samples = [
            "Hello. World!",
            "그는 말했다… 그리고 나갔다.",
            "こんにちは。元気ですか。またね！",
            "말했다...그리고 나갔다",
            "3.14와 example.com/path 는 한 문장이다.",
            "첫 줄\n둘째 줄\r\n셋째 줄",
            "「정의……」이라고 말했다.",
            "A.\n\n\nB.",
            "...",
            "  끝.  ",
            "문단 끝 문자가 없는 한 문장",
            "",
        ]
        for text in samples:
            with self.subTest(text=text):
                self.assertEqual(_rejoin(split_translation_units(text)), text)

    def test_ellipsis_ends_a_unit_without_whitespace(self):
        self.assertEqual(_cores("그는 말했다…그리고 나갔다."),
                         ["그는 말했다…", "그리고 나갔다."])

    def test_double_ellipsis_is_one_boundary(self):
        self.assertEqual(_cores("말했다……나갔다."), ["말했다……", "나갔다."])

    def test_ascii_ellipsis_ends_a_unit_without_whitespace(self):
        self.assertEqual(_cores("말했다...그리고 나갔다"), ["말했다...", "그리고 나갔다"])

    def test_japanese_sentences_without_spaces_are_split(self):
        self.assertEqual(_cores("こんにちは。元気ですか"),
                         ["こんにちは。", "元気ですか"])

    def test_soft_ascii_end_requires_following_whitespace(self):
        # Decimals, URLs, and file names must stay in one unit.
        self.assertEqual(_cores("3.14"), ["3.14"])
        self.assertEqual(_cores("https://example.com/a.b?c=1"),
                         ["https://example.com/a.b?c=1"])
        self.assertEqual(_cores("A. B"), ["A.", "B"])

    def test_closing_quote_and_bracket_stay_with_their_sentence(self):
        self.assertEqual(_cores('말했다." 다음 문장.'), ['말했다."', "다음 문장."])
        self.assertEqual(_cores("（大丈夫！） 다음 문장."), ["（大丈夫！）", "다음 문장."])

    def test_newlines_are_boundaries_and_stay_in_the_separator(self):
        units = split_translation_units("첫 줄\n둘째 줄")
        self.assertEqual(units[0], ("", "첫 줄", "\n"))
        self.assertEqual(units[1], ("", "둘째 줄", ""))

    def test_whitespace_only_pieces_pass_through_untouched(self):
        units = split_translation_units("\n\nA.  ")
        self.assertEqual(units[:2], [("", "", "\n"), ("", "", "\n")])
        self.assertEqual(units[2], ("", "A.", "  "))


class TranslateByUnitsTests(unittest.TestCase):
    def test_each_core_is_translated_and_results_are_stripped_and_rejoined(self):
        calls = []

        def fake_translate(core):
            calls.append(core)
            return "  [%s]  " % core  # padded on purpose; must be stripped

        result = translate_by_units("첫 문장. 둘째 문장!", fake_translate)
        self.assertEqual(calls, ["첫 문장.", "둘째 문장!"])
        self.assertEqual(result, "[첫 문장.] [둘째 문장!]")

    def test_original_whitespace_layout_is_preserved(self):
        result = translate_by_units("A.  B.\n\nC.", lambda core: "x", validate=False)
        self.assertEqual(result, "x  x\n\nx")

    def test_cores_have_no_surrounding_whitespace(self):
        received = []

        def fake_translate(core):
            received.append(core)
            return core

        translate_by_units("  첫 문장.  둘째 문장. ", fake_translate)
        self.assertEqual(received, ["첫 문장.", "둘째 문장."])

    def test_blank_pieces_never_reach_the_translator(self):
        calls = []
        result = translate_by_units("\n\nA.\n\n\nB.", lambda core: calls.append(core) or core)
        self.assertEqual(calls, ["A.", "B."])
        self.assertEqual(result, "\n\nA.\n\n\nB.")

    def test_real_world_truncation_case_stays_whole(self):
        # Google used to return only up to "……" for this kind of cell when it
        # was sent as one request; per-sentence requests keep every sentence.
        text = "정의는… 반드시 온다. 그러므로 기다려라… 반드시.\n제2장 끝."
        units = split_translation_units(text)
        self.assertEqual(_rejoin(units), text)
        self.assertEqual([core for _l, core, _s in units],
                         ["정의는…", "반드시 온다.", "그러므로 기다려라…", "반드시.", "제2장 끝."])


class GoogleWebSentenceLevelTests(unittest.TestCase):
    SOURCE = "정의는… 반드시 온다. 그러므로 기다려라… 반드시.\n제2장 끝."

    def _sent_requests(self, mock_urlopen):
        sent = []
        for call in mock_urlopen.call_args_list:
            request = call.args[0]
            sent.append(parse_qs(request.data.decode("ascii"), keep_blank_values=True)["q"][0])
        return sent

    @patch("translator.google_web.urlopen")
    def test_cell_text_is_sent_one_sentence_per_request(self, mock_urlopen):
        # The fake endpoint echoes every request body back with a prefix; the
        # prefix keeps the ending punctuation so the validation passes.
        mock_urlopen.side_effect = lambda request, timeout=None: _FakeResponse(
            [[[("T" + parse_qs(request.data.decode("ascii"))["q"][0]),
               "src", None, None, 1]]])
        instance = GoogleWebTranslator("", "", "KO")
        result = instance.translate(self.SOURCE)
        sent = self._sent_requests(mock_urlopen)
        self.assertEqual(sent, ["정의는…", "반드시 온다.", "그러므로 기다려라…",
                                "반드시.", "제2장 끝."])
        self.assertEqual(result, "T정의는… T반드시 온다. T그러므로 기다려라… "
                                 "T반드시.\nT제2장 끝.")

    @patch("translator.google_web.urlopen")
    def test_no_request_contains_text_after_an_ellipsis_or_paragraph_end(self, mock_urlopen):
        """The old one-request-per-cell flow sent text that had content after an
        ellipsis; that is exactly the case Google used to truncate. Every
        per-sentence request must end at (or before) its own boundary, with
        only closing brackets and whitespace allowed after it."""
        mock_urlopen.side_effect = lambda request, timeout=None: _FakeResponse(
            [[["T" + parse_qs(request.data.decode("ascii"))["q"][0],
               "src", None, None, 1]]])
        instance = GoogleWebTranslator("", "", "KO")
        instance.translate(self.SOURCE)
        end_chars = set(".!?。！？…‥⋯")
        closers = '["\')\\]}〉》」』】〕›»”’）］｝'
        for q in self._sent_requests(mock_urlopen):
            stripped = q.rstrip(closers).rstrip()
            self.assertTrue(stripped, "empty request body")
            self.assertIn(stripped[-1], end_chars, q)

    @patch("translator.google_web.urlopen")
    def test_truncated_sentence_without_ending_punctuation_raises(self, mock_urlopen):
        """Google truncation usually swallows the sentence's final punctuation
        together with the missing tail; such a response must surface as an
        error instead of being written into the document."""
        mock_urlopen.return_value = _FakeResponse([[["끝이 없는", "src", None, None, 1]]])
        instance = GoogleWebTranslator("", "", "KO")
        with self.assertRaises(TranslationError):
            instance.translate("첫 문장. 둘째 문장.")

    @patch("translator.google_web.urlopen")
    def test_converted_ending_punctuation_is_accepted(self, mock_urlopen):
        # The punctuation kind may change in translation (。 -> .); only a
        # completely missing ending is an error.
        mock_urlopen.return_value = _FakeResponse([[["건강하세요.", "src", None, None, 1]]])
        instance = GoogleWebTranslator("", "", "KO")
        self.assertEqual(instance.translate("元気ですか。"), "건강하세요.")


class GoogleTransSentenceLevelTests(unittest.TestCase):
    SOURCE = "「そうかもしれません……でも、ナッシャー卿……恐怖です。」"

    def _sent_requests(self, mock_urlopen):
        return [parse_qs(urlsplit(call.args[0].full_url).query)["q"][0]
                for call in mock_urlopen.call_args_list]

    @patch("translator.googletrans.urlopen")
    def test_text_is_sent_one_sentence_per_request_and_rejoined(self, mock_urlopen):
        def echo(request, timeout=None):
            q = parse_qs(urlsplit(request.full_url).query)["q"][0]
            return _FakeResponse([[[q, "src", None, None, 1]]])

        mock_urlopen.side_effect = echo
        instance = GoogleTransTranslator("", "", "KO")
        result = instance.translate(self.SOURCE)
        sent = self._sent_requests(mock_urlopen)
        # The double ellipsis is a split point, so this text becomes three
        # requests; together the requests still cover the source exactly.
        self.assertEqual(sent, ["「そうかもしれません……", "でも、ナッシャー卿……",
                                "恐怖です。」"])
        self.assertEqual("".join(sent), self.SOURCE)
        self.assertEqual(sum(q.count("……") for q in sent), 2)
        self.assertEqual(result, self.SOURCE)
        request = mock_urlopen.call_args.args[0]
        self.assertEqual(request.get_method(), "GET")


class TerminalPunctuationTests(unittest.TestCase):
    def test_terminal_run_detection(self):
        self.assertEqual(terminal_punctuation("말했다."), ".")
        self.assertEqual(terminal_punctuation('말했다."'), ".")
        self.assertEqual(terminal_punctuation("끝…"), "…")
        self.assertEqual(terminal_punctuation("끝……」"), "……")
        self.assertEqual(terminal_punctuation("surely!"), "!")
        self.assertEqual(terminal_punctuation("??!"), "??!")
        self.assertEqual(terminal_punctuation("…"), "…")
        self.assertEqual(terminal_punctuation("없음"), "")
        self.assertEqual(terminal_punctuation(""), "")
        self.assertEqual(terminal_punctuation("a, b"), "")

    def test_validate_accepts_complete_translations(self):
        validate_unit_ending("끝.", "The end.")
        validate_unit_ending("끝…", "The end...")   # ellipsis -> dots is fine
        validate_unit_ending("元気ですか。", "건강하세요.")
        validate_unit_ending('말했다."', 'He said "yes."')
        validate_unit_ending("없음", "no punctuation source")  # unchecked

    def test_validate_rejects_truncated_translations(self):
        with self.assertRaises(TranslationError):
            validate_unit_ending("반드시 온다.", "Surely comes")
        with self.assertRaises(TranslationError):
            validate_unit_ending("말했다…", "he said")
        with self.assertRaises(TranslationError):
            validate_unit_ending("끝.", "gone mid-sent")


if __name__ == "__main__":
    unittest.main()

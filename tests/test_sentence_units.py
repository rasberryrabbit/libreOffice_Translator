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
        # requests. Since 0.5.4 the edge brackets (「 leading, 」 trailing)
        # never enter a request: they are stripped before it and re-attached
        # verbatim afterwards, so the echoed result still equals the source.
        self.assertEqual(sent, ["そうかもしれません……", "でも、ナッシャー卿……",
                                "恐怖です。"])
        self.assertEqual(sum(q.count("……") for q in sent), 2)
        self.assertEqual(result, self.SOURCE)
        self.assertFalse(any("「" in q or "」" in q for q in sent))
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


class BracketEdgePreservationTests(unittest.TestCase):
    """0.5.4: Google renders unmatched edge brackets unreliably (」 came back
    as a stray '"' segment, a leading 「 was turned into '"' or truncated the
    response), so they never enter a request and are re-attached verbatim."""

    USER_SENTENCE = ("「私は黒が似合う、それだけのことだ……地獄をあれほど恐ろしく"
                     "しているのは、その恣意的な性質なのだ。分かるか？"
                     "もし黒いのに理由があるなら、その黒さは住人の心への力を失うだろう。」")

    def test_trailing_bracket_never_enters_the_request_and_is_restored(self):
        requests = []

        def fake_translate(core):
            requests.append(core)
            return "그 검음은 힘을 잃을 것이다."

        result = translate_by_units(
            "もし黒いのに理由があるなら、その黒さは住人の心への力を失うだろう。」",
            fake_translate)
        self.assertEqual(requests,
                         ["もし黒いのに理由があるなら、その黒さは住人の心への力を失うだろう。"])
        self.assertEqual(result, "그 검음은 힘을 잃을 것이다.」")

    def test_provider_invented_closer_is_replaced_by_the_source_one(self):
        # 0.5.3 live observation: Google answered a 」-terminated sentence
        # with '...이다. "' — a stray quote instead of the bracket.
        result = translate_by_units("終わる。」", lambda core: '끝난다. "')
        self.assertEqual(result, "끝난다.」")

    def test_leading_bracket_never_enters_the_request_and_is_restored(self):
        requests = []
        result = translate_by_units(
            "「私は黒が似合う、それだけのことだ……",
            lambda core: requests.append(core) or core)
        self.assertEqual(requests, ["私は黒が似合う、それだけのことだ……"])
        self.assertEqual(result, "「私は黒が似合う、それだけのことだ……")

    def test_user_reported_sentence_keeps_both_brackets_and_clean_requests(self):
        requests = []
        result = translate_by_units(
            self.USER_SENTENCE, lambda core: requests.append(core) or core)
        self.assertTrue(result.startswith("「"))
        self.assertTrue(result.endswith("」"))
        self.assertEqual(result, self.USER_SENTENCE)  # echo round trip
        for q in requests:
            self.assertFalse("「" in q or "」" in q, q)
            self.assertIn(q[-1], set(".!?。！？…‥⋯"), q)

    def test_matched_quote_inside_one_unit_is_left_untouched(self):
        requests = []
        result = translate_by_units(
            '"Hello," he said.', lambda core: requests.append(core) or core)
        # The opener pairs with a closer inside the same request: nothing is
        # stripped, nothing is duplicated.
        self.assertEqual(requests, ['"Hello," he said.'])
        self.assertEqual(result, '"Hello," he said.')

    def test_trailing_apostrophe_is_not_treated_as_a_bracket(self):
        requests = []
        result = translate_by_units(
            "I don't.", lambda core: requests.append(core) or core)
        self.assertEqual(requests, ["I don't."])
        self.assertEqual(result, "I don't.")

    def test_fully_quoted_unit_sends_a_clean_body(self):
        requests = []
        result = translate_by_units(
            "（大丈夫！） 다음 문장.", lambda core: requests.append(core) or core)
        self.assertEqual(requests, ["大丈夫！", "다음 문장."])
        self.assertEqual(result, "（大丈夫！） 다음 문장.")

    def test_closers_only_unit_passes_through_verbatim(self):
        requests = []
        result = translate_by_units(
            "hello. 」", lambda core: requests.append(core) or core)
        self.assertEqual(requests, ["hello."])
        self.assertEqual(result, "hello. 」")


class MarkupTokenTests(unittest.TestCase):
    """0.5.5: Google degrades a request that mixes several [bracketed] tokens
    and <tags> with running text into just the first bracket section (the
    segment's orig field still holds the whole request). Each complete markup
    token is therefore its own unit; tags and code-like brackets pass through
    verbatim."""

    USER_TEXT = ("[プレイヤーは真の名を知っている]<StartAction>"
                 "[アリベスに真の名で命令する]</Start>「双子の魂のヴァールダリア……」")

    def test_markup_tokens_become_their_own_units(self):
        units = split_translation_units(self.USER_TEXT)
        # The trailing ……」 stays one quoted unit; translate_by_units strips
        # the 」 (and the 「) from the request and re-attaches them.
        self.assertEqual([core for _l, core, _s in units],
                         ["[プレイヤーは真の名を知っている]", "<StartAction>",
                          "[アリベスに真の名で命令する]", "</Start>",
                          "「双子の魂のヴァールダリア……」"])
        self.assertEqual("".join(l + c + s for l, c, s in units), self.USER_TEXT)

    def test_reported_text_translates_without_losing_the_tail(self):
        requests = []
        result = translate_by_units(
            self.USER_TEXT, lambda core: requests.append(core) or core)
        # Echo round trip: nothing may be lost, no matter how the provider
        # would degrade a mixed request.
        self.assertEqual(result, self.USER_TEXT)
        # Tags and the trailing 」 never reach the translator.
        self.assertFalse(any("<" in q or ">" in q for q in requests))
        self.assertFalse(any(q == "」" for q in requests))
        # Language brackets are translated with their brackets (Google keeps
        # them and answers completely for a token sent on its own).
        self.assertIn("[プレイヤーは真の名を知っている]", requests)
        self.assertIn("[アリベスに真の名で命令する]", requests)
        self.assertIn("双子の魂のヴァールダリア……", requests)

    def test_tags_and_code_brackets_pass_through_verbatim(self):
        requests = []
        result = translate_by_units(
            "A [SE-01] <b>bold</b> [1] B.",
            lambda core: requests.append(core) or core)
        self.assertEqual(result, "A [SE-01] <b>bold</b> [1] B.")
        self.assertFalse(any("SE-01" in q or "<" in q for q in requests))
        self.assertIn("bold", requests)

    def test_inline_ascii_bracketed_word_passes_through(self):
        requests = []
        result = translate_by_units(
            "彼は[OK]と言った", lambda core: requests.append(core) or core)
        self.assertEqual(result, "彼は[OK]と言った")
        self.assertEqual(requests, ["彼は", "と言った"])

    def test_bracket_with_spaces_is_language_and_is_translated(self):
        requests = []
        result = translate_by_units(
            "[Player Name]が来た", lambda core: requests.append(core) or core)
        self.assertIn("[Player Name]", requests)
        self.assertEqual(result, "[Player Name]が来た")

    def test_multibyte_bracketed_tag_stays_in_its_sentence(self):
        # Fullwidth brackets are quotes, not markup: splitting is unchanged.
        self.assertEqual(_cores("（大丈夫！） 다음 문장."),
                         ["（大丈夫！）", "다음 문장."])


class ExtractTranslationFallbackTests(unittest.TestCase):
    """A segment answered with no translation (None) must keep its original
    text instead of being dropped silently (0.5.5)."""

    PAYLOAD = [[["번역됨", "原文1", None, None, 1],
                [None, "原文2", None, None, 1]]]

    def test_google_web_keeps_original_for_none_segments(self):
        self.assertEqual(GoogleWebTranslator._extract_translation(self.PAYLOAD),
                         "번역됨原文2")

    def test_googletrans_keeps_original_for_none_segments(self):
        self.assertEqual(GoogleTransTranslator._extract_translation(self.PAYLOAD),
                         "번역됨原文2")


if __name__ == "__main__":
    unittest.main()

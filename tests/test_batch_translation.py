# -*- coding: utf-8 -*-
"""Batch translation of several Calc cells (0.5.28, token markers 0.5.29).

The cells of one planned group travel as a single ``<@0nn>``-marked list
through the provider's ordinary translate() path, and the reply is split
back by its markers. Every structural deviation falls back to per-cell
requests, so the tests pin down both the request-saving path and every
fallback trigger. A joined batch also bypasses the whole-text punctuation
machinery (final-ending check, gated terminal-run recovery), which cannot
tell a merged batch line from a truncation.
"""
import unittest

from translator.base import TranslationError
from translator.text_utils import (is_batch_source, join_numbered_batch,
                                   plan_text_batches, split_numbered_batch,
                                   translate_batch_group,
                                   translate_whole_with_recovery)


class RecordingTranslator:
    """Fake provider: canned answers in request order, records requests."""

    def __init__(self, answers):
        self.answers = list(answers)
        self.calls = []

    def translate(self, text):
        self.calls.append(text)
        if not self.answers:
            raise AssertionError("unexpected extra request: %r" % text)
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer


class PlanTests(unittest.TestCase):
    def test_empty_selection_has_no_batches(self):
        self.assertEqual(plan_text_batches([]), [])

    def test_single_cell_is_one_batch(self):
        self.assertEqual(plan_text_batches(["가나다"]), [[0]])

    def test_cells_cap_at_fifty_per_request(self):
        groups = plan_text_batches(["a"] * 60)
        self.assertEqual([len(group) for group in groups], [50, 10])

    def test_char_budget_splits_before_the_request_grows_too_large(self):
        groups = plan_text_batches(["x" * 1000] * 5)
        self.assertEqual([len(group) for group in groups], [3, 2])

    def test_one_oversized_cell_gets_its_own_batch(self):
        groups = plan_text_batches(["y" * 5000, "a"])
        self.assertEqual(groups, [[0], [1]])

    def test_batches_cover_every_index_in_order(self):
        texts = ["a", "b", "c", "d"]
        groups = plan_text_batches(texts)
        self.assertEqual([index for group in groups for index in group],
                         [0, 1, 2, 3])


class JoinTests(unittest.TestCase):
    def test_cells_become_a_token_marked_list(self):
        self.assertEqual(join_numbered_batch(["사과", "배"]),
                         "<@001> 사과\n<@002> 배")

    def test_markers_are_fixed_length_zero_padded(self):
        joined = join_numbered_batch(["a"] * 50)
        self.assertIn("<@001> a", joined)
        self.assertIn("<@050> a", joined)

    def test_is_batch_source_needs_two_markers(self):
        self.assertFalse(is_batch_source("일반 문장. <@001> 하나뿐"))
        self.assertFalse(is_batch_source("일반 문장."))
        self.assertTrue(is_batch_source(join_numbered_batch(["사과", "배"])))


class SplitTests(unittest.TestCase):
    def test_exact_marked_lines_split_cleanly(self):
        self.assertEqual(
            split_numbered_batch("<@001> 사과\n<@002> 배\n<@003> 포도", 3),
            ["사과", "배", "포도"])

    def test_merged_inline_markers_still_split(self):
        # The browser bridge collapses newlines; markers must still align.
        self.assertEqual(
            split_numbered_batch("<@001> 사과 <@002> 배 <@003> 포도", 3),
            ["사과", "배", "포도"])

    def test_piece_keeps_internal_newlines(self):
        joined = "<@001> 첫 줄\n둘째 줄\n<@002> 배"
        self.assertEqual(split_numbered_batch(joined, 2),
                         ["첫 줄\n둘째 줄", "배"])

    def test_full_width_markers_are_normalized(self):
        self.assertEqual(
            split_numbered_batch("＜＠００１＞りんご\n＜＠００２＞ばなな", 2),
            ["りんご", "ばなな"])

    def test_piece_content_keeps_its_original_full_width_digits(self):
        self.assertEqual(
            split_numbered_batch("＜＠００１＞１０００円\n＜＠００２＞２００円", 2),
            ["１０００円", "２００円"])

    def test_numbers_inside_a_piece_stay_in_the_piece(self):
        # "3." is content now: only <@0nn> tokens are markers.
        self.assertEqual(
            split_numbered_batch("<@001> 가격 3. 달러\n<@002> 배", 2),
            ["가격 3. 달러", "배"])

    def test_duplicate_own_marker_in_content_is_survived(self):
        self.assertEqual(
            split_numbered_batch("<@001> <@001> 사과\n<@002> 배", 2),
            ["<@001> 사과", "배"])

    def test_missing_marker_rejects_the_whole_split(self):
        self.assertIsNone(split_numbered_batch("<@001> 사과\n<@003> 포도", 2))

    def test_renumbered_prose_rejects_the_split(self):
        self.assertIsNone(split_numbered_batch("첫째 사과\n둘째 배", 2))

    def test_leading_preamble_rejects_the_split(self):
        self.assertIsNone(
            split_numbered_batch("번역 결과: <@001> 사과\n<@002> 배", 2))

    def test_empty_piece_rejects_the_split(self):
        # The realistic shape: the second cell's translation vanished and
        # nothing follows its marker.
        self.assertIsNone(split_numbered_batch("<@001> 사과\n<@002>", 2))

    def test_extra_section_after_the_last_piece_rejects_the_split(self):
        # Google split one cell into two marked lines: one section more than
        # requested means the reply cannot be mapped back safely.
        self.assertIsNone(
            split_numbered_batch("<@001> 사과\n<@002> 배\n<@003> 포도", 2))

    def test_marker_like_cell_content_breaks_the_sequence(self):
        # A cell whose own text holds a <@0nn> token misaligns the sequence;
        # the group must fall back instead of misattributing pieces.
        self.assertIsNone(
            split_numbered_batch("<@001> A\n<@002> <@003> B\n<@003> C", 3))

    def test_deep_reference_number_in_the_last_piece_rides_along(self):
        self.assertEqual(
            split_numbered_batch("<@001> 사과\n<@002> 배는 5. 장을 참고", 2),
            ["사과", "배는 5. 장을 참고"])


class TranslateGroupTests(unittest.TestCase):
    def test_single_cell_is_sent_as_is_without_markers(self):
        provider = RecordingTranslator(["안녕하세요 번역"])
        results = translate_batch_group(["안녕하세요"], provider.translate)
        self.assertEqual(provider.calls, ["안녕하세요"])
        self.assertEqual(results, [("안녕하세요 번역", None)])

    def test_group_travels_as_one_marked_request(self):
        provider = RecordingTranslator(
            ["<@001> 사과입니다 <@002> 배입니다 <@003> 포도입니다"])
        results = translate_batch_group(["사과", "배", "포도"],
                                        provider.translate)
        self.assertEqual(provider.calls,
                         ["<@001> 사과\n<@002> 배\n<@003> 포도"])
        self.assertEqual(results,
                         [("사과입니다", None), ("배입니다", None),
                          ("포도입니다", None)])

    def test_unparseable_reply_is_asked_once_more_then_per_cell(self):
        provider = RecordingTranslator(
            ["한 줄로 뭉개진 응답", "여전히 뭉개진 응답",
             "사과 번역", "배 번역", "포도 번역"])
        results = translate_batch_group(["사과", "배", "포도"],
                                        provider.translate)
        self.assertEqual(len(provider.calls), 5)
        self.assertEqual(provider.calls[0],
                         "<@001> 사과\n<@002> 배\n<@003> 포도")
        self.assertEqual(provider.calls[1], provider.calls[0])
        self.assertEqual([result for result, _error in results],
                         ["사과 번역", "배 번역", "포도 번역"])

    def test_one_retry_saves_a_transiently_mangled_batch(self):
        provider = RecordingTranslator(
            ["뭉개진 응답",
             "<@001> 사과 번역 <@002> 배 번역 <@003> 포도 번역"])
        results = translate_batch_group(["사과", "배", "포도"],
                                        provider.translate)
        self.assertEqual(len(provider.calls), 2)
        self.assertEqual([result for result, _error in results],
                         ["사과 번역", "배 번역", "포도 번역"])

    def test_failed_joined_requests_fall_back_to_per_cell(self):
        provider = RecordingTranslator(
            [RuntimeError("network down"), RuntimeError("network down"),
             "사과 번역", "배 번역"])
        results = translate_batch_group(["사과", "배"], provider.translate)
        self.assertEqual([result for result, _error in results],
                         ["사과 번역", "배 번역"])

    def test_per_cell_failure_is_reported_for_that_cell_only(self):
        provider = RecordingTranslator(
            [RuntimeError("network down"), RuntimeError("network down"),
             RuntimeError("bad cell"), "배 번역"])
        results = translate_batch_group(["사과", "배"], provider.translate)
        self.assertEqual(results[1], ("배 번역", None))
        self.assertEqual(results[0][0], None)
        self.assertEqual(str(results[0][1]), "bad cell")

    def test_blank_texts_never_trigger_a_request(self):
        provider = RecordingTranslator([])
        results = translate_batch_group(["", "   "], provider.translate)
        self.assertEqual(provider.calls, [])
        self.assertEqual(results, [("", None), ("", None)])

    def test_blank_cell_alongside_one_text_skips_marking(self):
        provider = RecordingTranslator(["배 번역"])
        results = translate_batch_group(["", "배"], provider.translate)
        self.assertEqual(provider.calls, ["배"])
        self.assertEqual(results, [("", None), ("배 번역", None)])


class BatchBypassesPunctuationMachineryTests(unittest.TestCase):
    """0.5.29: joined batches skip the whole-text punctuation machinery."""

    def test_batch_with_fragile_chars_runs_one_request_only(self):
        # Dialogue cells full of fragile characters (「」, …) into Korean:
        # without the bypass the final-ending check and the terminal-run
        # recovery re-request this reply and finally reject it.
        source = join_numbered_batch(["「안녕……」", "또 만났구나"])
        calls = []

        def request_whole(text):
            calls.append(text)
            return "<@001> 「안녕……」 <@002> 또 만났구나"

        result = translate_whole_with_recovery(source, request_whole,
                                               "Google web", "ko")
        self.assertEqual(calls, [source])
        self.assertEqual(result, "<@001> 「안녕……」 <@002> 또 만났구나")

    def test_non_batch_text_still_gets_the_punctuation_checks(self):
        # The same fragile single-cell text keeps the 0.5.27/0.5.26
        # machinery: final-ending re-request, then the gated recovery,
        # then the truncation failure.
        calls = []

        def request_whole(text):
            calls.append(text)
            return "인사뿐"

        with self.assertRaises(TranslationError):
            translate_whole_with_recovery("「안녕……」", request_whole,
                                          "Google web", "ko")
        self.assertEqual(len(calls), 3)

    def test_batch_bypass_keeps_transport_chunking(self):
        # The bypass only skips the punctuation machinery; a batch longer
        # than the provider's transport limit is still chunked and rejoined.
        source = join_numbered_batch(["가" * 3000, "나" * 3000])
        chunks = []

        def request_whole(text):
            # Transport splitting happens inside request_whole; reassemble
            # the whole passage from its chunks with markers intact.
            for index, chunk in enumerate(
                    [text[i:i + 4000] for i in range(0, len(text), 4000)]):
                chunks.append(chunk)
            return "".join("<@%03d> 조각 " % (index + 1)
                           for index in range(len(chunks)))

        result = translate_whole_with_recovery(source, request_whole,
                                               "Google web", "ko")
        self.assertEqual(len(chunks), 2)
        self.assertTrue(result.startswith("<@001> 조각 "))


if __name__ == "__main__":
    unittest.main()

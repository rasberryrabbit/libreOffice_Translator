# -*- coding: utf-8 -*-
"""Batch translation of several Calc cells (0.5.28).

The cells of one planned group travel as a single numbered list
("1. …\n2. …") through the provider's ordinary translate() path, and the
reply is split back by its numbers. Every structural deviation falls back
to per-cell requests, so the tests pin down both the request-saving path
and every fallback trigger.
"""
import unittest

from translator.text_utils import (join_numbered_batch, plan_text_batches,
                                   split_numbered_batch,
                                   translate_batch_group)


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
    def test_cells_become_a_numbered_list(self):
        self.assertEqual(join_numbered_batch(["사과", "배"]),
                         "1. 사과\n2. 배")


class SplitTests(unittest.TestCase):
    def test_exact_numbered_lines_split_cleanly(self):
        self.assertEqual(split_numbered_batch("1. 사과\n2. 배\n3. 포도", 3),
                         ["사과", "배", "포도"])

    def test_merged_inline_markers_still_split(self):
        # The browser bridge collapses newlines; numbers must still align.
        self.assertEqual(split_numbered_batch("1. 사과 2. 배 3. 포도", 3),
                         ["사과", "배", "포도"])

    def test_piece_keeps_internal_newlines(self):
        joined = "1. 첫 줄\n둘째 줄\n2. 배"
        self.assertEqual(split_numbered_batch(joined, 2),
                         ["첫 줄\n둘째 줄", "배"])

    def test_full_width_numbers_and_stop_are_normalized(self):
        self.assertEqual(split_numbered_batch("１．りんご\n２．ばなな", 2),
                         ["りんご", "ばなな"])

    def test_piece_content_keeps_its_original_full_width_digits(self):
        self.assertEqual(split_numbered_batch("１．１０００円\n２．２００円", 2),
                         ["１０００円", "２００円"])

    def test_paren_and_kana_comma_markers_are_accepted(self):
        self.assertEqual(split_numbered_batch("1) 사과\n2、배", 2),
                         ["사과", "배"])

    def test_numbers_inside_a_piece_stay_in_the_piece(self):
        self.assertEqual(split_numbered_batch("1. 가격 3. 달러\n2. 배", 2),
                         ["가격 3. 달러", "배"])

    def test_duplicate_own_number_in_content_is_survived(self):
        # A cell that starts with its own "1." keeps it inside the piece.
        self.assertEqual(split_numbered_batch("1. 1. 사과\n2. 배", 2),
                         ["1. 사과", "배"])

    def test_missing_number_rejects_the_whole_split(self):
        self.assertIsNone(split_numbered_batch("1. 사과\n3. 포도", 2))

    def test_renumbered_prose_rejects_the_split(self):
        self.assertIsNone(split_numbered_batch("첫째 사과\n둘째 배", 2))

    def test_leading_preamble_rejects_the_split(self):
        self.assertIsNone(split_numbered_batch("번역 결과: 1. 사과\n2. 배", 2))

    def test_empty_piece_rejects_the_split(self):
        # The realistic shape: the second cell's translation vanished and
        # nothing follows its number.
        self.assertIsNone(split_numbered_batch("1. 사과\n2.", 2))

    def test_extra_section_after_the_last_piece_rejects_the_split(self):
        # Google split one cell into two numbered lines: one section more
        # than requested means the reply cannot be mapped back safely.
        self.assertIsNone(split_numbered_batch("1. 사과\n2. 배\n3. 포도", 2))

    def test_deep_reference_number_in_the_last_piece_rides_along(self):
        self.assertEqual(
            split_numbered_batch("1. 사과\n2. 배는 5. 장을 참고", 2),
            ["사과", "배는 5. 장을 참고"])

    def test_repeated_section_number_rejects_the_split(self):
        self.assertIsNone(split_numbered_batch("1. 사과\n2. 배\n1. 다시 사과", 2))


class TranslateGroupTests(unittest.TestCase):
    def test_single_cell_is_sent_as_is_without_numbering(self):
        provider = RecordingTranslator(["안녕하세요 번역"])
        results = translate_batch_group(["안녕하세요"], provider.translate)
        self.assertEqual(provider.calls, ["안녕하세요"])
        self.assertEqual(results, [("안녕하세요 번역", None)])

    def test_group_travels_as_one_numbered_request(self):
        provider = RecordingTranslator(["1. 사과입니다 2. 배입니다 3. 포도입니다"])
        texts = ["사과", "배", "포도"]
        results = translate_batch_group(texts, provider.translate)
        self.assertEqual(provider.calls,
                         ["1. 사과\n2. 배\n3. 포도"])
        self.assertEqual(results,
                         [("사과입니다", None), ("배입니다", None),
                          ("포도입니다", None)])

    def test_unparseable_reply_falls_back_to_per_cell_requests(self):
        provider = RecordingTranslator(
            ["한 줄로 합쳐진 알아볼 수 없는 응답", "사과 번역", "배 번역", "포도 번역"])
        results = translate_batch_group(["사과", "배", "포도"], provider.translate)
        self.assertEqual(len(provider.calls), 4)
        self.assertEqual(provider.calls[0], "1. 사과\n2. 배\n3. 포도")
        self.assertEqual([result for result, _error in results],
                         ["사과 번역", "배 번역", "포도 번역"])

    def test_failed_joined_request_falls_back_to_per_cell_requests(self):
        provider = RecordingTranslator(
            [RuntimeError("network down"), "사과 번역", "배 번역"])
        results = translate_batch_group(["사과", "배"], provider.translate)
        self.assertEqual([result for result, _error in results],
                         ["사과 번역", "배 번역"])

    def test_per_cell_failure_is_reported_for_that_cell_only(self):
        provider = RecordingTranslator(
            [RuntimeError("network down"), RuntimeError("bad cell"), "배 번역"])
        results = translate_batch_group(["사과", "배"], provider.translate)
        self.assertEqual(results[1], ("배 번역", None))
        self.assertEqual(results[0][0], None)
        self.assertEqual(str(results[0][1]), "bad cell")

    def test_blank_texts_never_trigger_a_request(self):
        provider = RecordingTranslator([])
        results = translate_batch_group(["", "   "], provider.translate)
        self.assertEqual(provider.calls, [])
        self.assertEqual(results, [("", None), ("", None)])

    def test_blank_cell_alongside_one_text_skips_numbering(self):
        provider = RecordingTranslator(["배 번역"])
        results = translate_batch_group(["", "배"], provider.translate)
        self.assertEqual(provider.calls, ["배"])
        self.assertEqual(results, [("", None), ("배 번역", None)])


if __name__ == "__main__":
    unittest.main()

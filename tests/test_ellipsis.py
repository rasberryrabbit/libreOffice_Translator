import unittest
from translator.text_utils import prepare_japanese_ellipsis


class JapaneseEllipsisTests(unittest.TestCase):
    def test_preserves_each_japanese_ellipsis(self):
        for source in ("…", "……", "………", "…………"):
            with self.subTest(source=source):
                self.assertEqual(prepare_japanese_ellipsis("前" + source + "後"), "前" + source + "後")

    def test_ascii_three_dots_are_not_changed(self):
        self.assertEqual(prepare_japanese_ellipsis("A...B"), "A...B")

    def test_mixed_ascii_and_japanese_ellipsis(self):
        self.assertEqual(prepare_japanese_ellipsis("A...B……C...D"), "A...B……C...D")

    def test_other_text_is_unchanged(self):
        self.assertEqual(prepare_japanese_ellipsis("日本語 text 123 !?"), "日本語 text 123 !?")


if __name__ == "__main__":
    unittest.main()

import unittest
from translator.system_locale import parse_language, preferred_language


class FakeLocale(object):
    """Minimal stand-in for a com.sun.star.lang.Locale struct."""
    def __init__(self, language, country=""):
        self.Language = language
        self.Country = country


class ParseLanguageTests(unittest.TestCase):
    def test_common_locale_formats(self):
        self.assertEqual(parse_language("ko-KR"), "KO")
        self.assertEqual(parse_language("ko_KR.UTF-8"), "KO")
        self.assertEqual(parse_language("en_US@euro"), "EN")
        self.assertEqual(parse_language("zh-Hans-CN"), "ZH")
        self.assertEqual(parse_language("ja"), "JA")
        self.assertEqual(parse_language("fil-PH"), "FIL")
        self.assertEqual(parse_language("  de-AT "), "DE")

    def test_unusable_values_return_empty(self):
        self.assertEqual(parse_language(""), "")
        self.assertEqual(parse_language(None), "")
        self.assertEqual(parse_language("C"), "")
        self.assertEqual(parse_language("C.UTF-8"), "")
        self.assertEqual(parse_language("POSIX"), "")
        self.assertEqual(parse_language("123"), "")
        self.assertEqual(parse_language("x"), "")

    def test_locale_struct(self):
        self.assertEqual(parse_language(FakeLocale("ko", "KR")), "KO")
        self.assertEqual(parse_language(FakeLocale("en", "US")), "EN")
        self.assertEqual(parse_language(FakeLocale("", "US")), "")
        self.assertEqual(parse_language(FakeLocale("q")), "")


class PreferredLanguageTests(unittest.TestCase):
    def test_candidates_win_over_environment(self):
        self.assertEqual(
            preferred_language(("en-US",),
                               environ={"LANG": "ko_KR.UTF-8"}), "EN")

    def test_first_nonempty_candidate_wins(self):
        self.assertEqual(
            preferred_language(("", "fr-FR", "de-DE"), environ={}), "FR")
        self.assertEqual(
            preferred_language((FakeLocale("ja"), "ko-KR"), environ={}), "JA")

    def test_environment_fallback_chain(self):
        self.assertEqual(
            preferred_language((), environ={"LC_ALL": "de_DE.UTF-8",
                                            "LANG": "ko_KR.UTF-8"}), "DE")
        self.assertEqual(
            preferred_language((), environ={"LC_MESSAGES": "ru_RU"}), "RU")
        self.assertEqual(
            preferred_language((), environ={"LANG": "ko_KR.UTF-8"}), "KO")

    def test_fallback_when_nothing_detected(self):
        self.assertEqual(
            preferred_language(("", "C", None),
                               environ={"LANG": "C"}, fallback="KO"), "KO")
        self.assertEqual(
            preferred_language((), environ={}, fallback="EN"), "EN")


if __name__ == "__main__":
    unittest.main()

import unittest

from translator.shortcut_keys import (
    KEY_CODES, KEY_MODIFIER_ALT, KEY_MODIFIER_CTRL, KEY_MODIFIER_SHIFT,
    format_key_combo, key_name_for_code, parse_shortcut_tokens,
)


class ParseShortcutTests(unittest.TestCase):
    def test_basic_combinations(self):
        self.assertEqual(parse_shortcut_tokens(["Ctrl", "Alt", "T"]),
                         (KEY_MODIFIER_CTRL | KEY_MODIFIER_ALT, 531))
        self.assertEqual(parse_shortcut_tokens(["CTRL", "T"]), (KEY_MODIFIER_CTRL, 531))
        self.assertEqual(parse_shortcut_tokens(["Control", "T"]), (KEY_MODIFIER_CTRL, 531))
        self.assertEqual(parse_shortcut_tokens(["F9"]), (0, 776))
        self.assertEqual(parse_shortcut_tokens(["Ctrl", "Shift", "S"]), (3, 530))
        self.assertEqual(parse_shortcut_tokens(["Ctrl", "5"]), (KEY_MODIFIER_CTRL, 261))

    def test_tokens_are_trimmed_and_case_insensitive(self):
        self.assertEqual(parse_shortcut_tokens([" ctrl ", "alt", "t"]),
                         (KEY_MODIFIER_CTRL | KEY_MODIFIER_ALT, 531))

    def test_blank_means_no_shortcut(self):
        self.assertEqual(parse_shortcut_tokens([]), (0, 0))

    def test_typing_keys_are_rejected_without_modifier(self):
        with self.assertRaises(ValueError):
            parse_shortcut_tokens(["T"])
        with self.assertRaises(ValueError):
            parse_shortcut_tokens(["Shift", "T"])

    def test_unknown_tokens_are_rejected(self):
        with self.assertRaises(ValueError):
            parse_shortcut_tokens(["Win", "T"])
        with self.assertRaises(ValueError):
            parse_shortcut_tokens(["Ctrl", "BOGUS"])
        # With a resolver, non-table names resolve through it.
        modifiers, code = parse_shortcut_tokens(["Ctrl", "Space"], resolve=lambda n: 1288)
        self.assertEqual((modifiers, code), (KEY_MODIFIER_CTRL, 1288))

    def test_resolver_failure_is_a_value_error(self):
        with self.assertRaises(ValueError):
            parse_shortcut_tokens(["Ctrl", "NOSUCHKEY"], resolve=lambda n: None)


class FormatKeyComboTests(unittest.TestCase):
    def test_format_matches_parse(self):
        self.assertEqual(format_key_combo(KEY_MODIFIER_CTRL | KEY_MODIFIER_ALT, 531),
                         "Ctrl+Alt+T")
        self.assertEqual(format_key_combo(0, 776), "F9")
        self.assertEqual(format_key_combo(KEY_MODIFIER_SHIFT, 531), "Shift+T")
        self.assertEqual(format_key_combo(0, 261), "5")

    def test_modifier_only_prefix(self):
        self.assertEqual(format_key_combo(KEY_MODIFIER_CTRL | KEY_MODIFIER_ALT),
                         "Ctrl+Alt")
        self.assertEqual(format_key_combo(0), "")

    def test_unknown_code_falls_back_to_key_number(self):
        self.assertEqual(format_key_combo(KEY_MODIFIER_CTRL, 12345), "Ctrl+Key12345")

    def test_round_trip_over_the_whole_key_table(self):
        for name, code in KEY_CODES.items():
            text = format_key_combo(KEY_MODIFIER_CTRL | KEY_MODIFIER_ALT, code)
            self.assertEqual(text, "Ctrl+Alt+" + name)
            self.assertEqual(parse_shortcut_tokens(["Ctrl", "Alt", name]),
                             (KEY_MODIFIER_CTRL | KEY_MODIFIER_ALT, code))

    def test_key_name_lookup(self):
        self.assertEqual(key_name_for_code(531), "T")
        self.assertEqual(key_name_for_code(776), "F9")
        self.assertEqual(key_name_for_code(99999), "")


if __name__ == "__main__":
    unittest.main()

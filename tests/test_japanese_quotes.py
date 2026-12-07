# -*- coding: utf-8 -*-
"""Japanese corner-bracket conversion at the translate() entry (0.5.30).

When the source language is explicitly ``ja``, every 「 」 (and half-width
｢ ｣) becomes a plain ASCII ``"`` before the request reaches the engine —
Google has mishandled corner brackets since 0.5.4 documented the GTX
failure (stray '"' segments, truncated responses), and the instability also
destabilized the 0.5.29 cell batches. Every provider converts at its
translate() entry, so the tests pin the helper down and then verify, per
provider, what actually goes out on the wire.
"""
import json
import unittest
import unittest.mock as mock
from urllib.parse import unquote_plus

from translator.deepl import DeepLTranslator
from translator.gemini import GeminiTranslator
from translator.google import GoogleTranslator
from translator.google_web import GoogleWebTranslator
from translator.googletrans import GoogleTransTranslator
from translator.google_browser_advanced import GoogleBrowserAdvancedTranslator
from translator.openai import OpenAITranslator
from translator.text_utils import (convert_japanese_corner_brackets,
                                   join_numbered_batch,
                                   translate_batch_group)

JA_TEXT = "「おはよう」……今日も「がんばる」。"


class HelperTests(unittest.TestCase):
    def test_ja_corner_brackets_become_plain_quotes(self):
        self.assertEqual(convert_japanese_corner_brackets(JA_TEXT, "ja"),
                         '"おはよう"……今日も"がんばる"。')

    def test_half_width_corner_brackets_convert_too(self):
        self.assertEqual(convert_japanese_corner_brackets("｢テスト｣だ", "ja"),
                         '"テスト"だ')

    def test_double_corner_brackets_keep_their_level(self):
        self.assertEqual(
            convert_japanese_corner_brackets("『外』の中の「内」", "ja"),
            '『外』の中の"内"')

    def test_case_and_region_variants_of_ja_also_convert(self):
        self.assertEqual(convert_japanese_corner_brackets("「あ」", "JA"),
                         '"あ"')
        self.assertEqual(convert_japanese_corner_brackets("「あ」", "ja-JP"),
                         '"あ"')

    def test_auto_and_other_sources_are_left_untouched(self):
        for source in ("auto", "", None, "ko", "en", "KO"):
            self.assertEqual(convert_japanese_corner_brackets(JA_TEXT, source),
                             JA_TEXT)

    def test_text_without_brackets_is_untouched(self):
        self.assertEqual(convert_japanese_corner_brackets("ただの文章。", "ja"),
                         "ただの文章。")


class _TransportStub:
    """Captures the outgoing text from one provider request."""

    def __init__(self):
        self.sent = None


class _FakeHTTPResponse:
    def __init__(self, payload):
        self.payload = payload

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self):
        return json.dumps(self.payload, ensure_ascii=False).encode("utf-8")


JA_REPLY = '"좋은 아침"……오늘도"힘내"。'


class ProviderWiringTests(unittest.TestCase):
    """Each provider must convert before its request leaves the process."""

    JA = "ja"

    def _deepl(self, stub):
        def fake_post(endpoint, payload, headers=None):
            stub.sent = payload["text"][0]
            return {"translations": [{"text": JA_REPLY}]}
        with mock.patch("translator.deepl.post_json", side_effect=fake_post):
            DeepLTranslator("k", self.JA, "KO").translate(JA_TEXT)

    def _google(self, stub):
        def fake_post(endpoint, payload, headers=None):
            stub.sent = payload["q"][0]
            return {"data": {"translations": [{"translatedText": JA_REPLY}]}}
        with mock.patch("translator.google.post_json", side_effect=fake_post):
            GoogleTranslator("k", self.JA, "KO").translate(JA_TEXT)

    def _openai(self, stub):
        def fake_post(endpoint, payload, headers=None):
            stub.sent = payload["input"]
            return {"output": [{"type": "message", "content": [
                {"type": "output_text", "text": JA_REPLY}]}]}
        with mock.patch("translator.openai.post_json", side_effect=fake_post):
            OpenAITranslator("k", self.JA, "KO").translate(JA_TEXT)

    def _gemini(self, stub):
        def fake_urlopen(request, timeout=None):
            stub.sent = json.loads(request.data.decode("utf-8"))[
                "contents"][0]["parts"][0]["text"]
            return _FakeHTTPResponse({"candidates": [{"content": {"parts": [
                {"text": JA_REPLY}]}}]})
        with mock.patch("translator.gemini.urlopen", side_effect=fake_urlopen):
            GeminiTranslator("k", self.JA, "KO").translate(JA_TEXT)

    def _gtx_web(self, stub):
        def fake_urlopen(request, timeout=None):
            stub.sent = unquote_plus(
                request.data.decode("utf-8").split("q=", 1)[1])
            return _FakeHTTPResponse([[[JA_REPLY, "", None, None, 1]]])
        with mock.patch("translator.google_web.urlopen",
                        side_effect=fake_urlopen):
            GoogleWebTranslator("k", self.JA, "KO").translate(JA_TEXT)

    def _gtx_endpoint(self, stub):
        def fake_urlopen(request, timeout=None):
            stub.sent = unquote_plus(
                request.data.decode("utf-8").split("q=", 1)[1])
            return _FakeHTTPResponse([[[JA_REPLY, "", None, None, 1]]])
        with mock.patch("translator.googletrans.urlopen",
                        side_effect=fake_urlopen):
            GoogleTransTranslator("k", self.JA, "KO").translate(JA_TEXT)

    def _browser(self, stub):
        def fake_serve(request, timeout=None):
            stub.sent = request["text"]
            return {"ok": True, "text": JA_REPLY}
        with mock.patch("translator.google_browser_advanced._serve_one",
                        side_effect=fake_serve):
            GoogleBrowserAdvancedTranslator("", self.JA, "KO").translate(JA_TEXT)

    def test_every_provider_converts_ja_brackets_before_sending(self):
        converted = '"おはよう"……今日も"がんばる"。'
        for name, sender, exact in (
                ("deepl", self._deepl, True), ("google", self._google, True),
                ("openai", self._openai, True), ("gemini", self._gemini, False),
                ("google_web", self._gtx_web, True),
                ("googletrans", self._gtx_endpoint, True),
                ("browser", self._browser, True)):
            stub = _TransportStub()
            sender(stub)
            if exact:
                self.assertEqual(stub.sent, converted,
                                 "%s sent unconverted text" % name)
            else:
                # Gemini embeds the text inside a larger prompt.
                self.assertIn(converted, stub.sent, name)
                self.assertNotIn("「", stub.sent, name)
                self.assertNotIn("」", stub.sent, name)

    def test_non_ja_source_reaches_the_wire_unchanged(self):
        def fake_post(endpoint, payload, headers=None):
            stub.sent = payload["text"][0]
            return {"translations": [{"text": "x"}]}
        stub = _TransportStub()
        with mock.patch("translator.deepl.post_json", side_effect=fake_post):
            DeepLTranslator("k", "ko", "JA").translate(JA_TEXT)
        self.assertEqual(stub.sent, JA_TEXT)


class BatchInterplayTests(unittest.TestCase):
    """Conversion covers every cell of a joined batch and keeps the markers."""

    def test_ja_batch_is_converted_in_one_pass_and_splits_back(self):
        requests = []

        def fake_urlopen(request, timeout=None):
            requests.append(unquote_plus(
                request.data.decode("utf-8").split("q=", 1)[1]))
            return _FakeHTTPResponse([[
                ['<@001> "고양이"는 귀엽다 <@002> "개"다', "", None, None, 1]]])

        provider = GoogleWebTranslator("", "ja", "KO")
        source = join_numbered_batch(["「ねこ」はかわいい", "「いぬ」だ"])
        with mock.patch("translator.google_web.urlopen",
                        side_effect=fake_urlopen):
            results = translate_batch_group(
                ["「ねこ」はかわいい", "「いぬ」だ"], provider.translate)
        self.assertEqual(requests,
                         ['<@001> "ねこ"はかわいい\n<@002> "いぬ"だ'])
        self.assertEqual([result for result, _error in results],
                         ['"고양이"는 귀엽다', '"개"다'])

    def test_ja_conversion_keeps_the_recovery_machinery_operational(self):
        # …… survives the conversion, so the 0.5.26 gate stays open and the
        # terminal-run recovery still runs — now on quote-wrapped text.
        source = "「第一文。第二文。第三文……」"
        instance = GoogleWebTranslator("", "ja", "ko")
        with mock.patch.object(instance, "_translate_chunk",
                               side_effect=["첫째.", "둘째.셋째."]) as request:
            result = instance.translate(source)
        self.assertEqual(result, '"첫째.둘째.셋째."')
        self.assertEqual(request.call_count, 2)
        self.assertEqual(request.call_args_list[1].args[0], "第二文。第三文……")


if __name__ == "__main__":
    unittest.main()

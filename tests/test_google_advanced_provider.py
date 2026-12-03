import json
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlparse, parse_qs as parse_url_qs
from translator import create_translator
from translator.google_advanced import GoogleAdvancedTranslator
from translator.base import TranslationError


def _batchexecute_response(translated, source, model=1, segments=None):
    """A batchexecute body shaped like the real MkEWBc reply (captured 0.5.6).

    `segments` overrides the [5] list with several (translation, original)
    pieces, as long answers may be split into.
    """
    args = [source, "ja", "ko", True, None, model]
    if segments is None:
        segments = [(translated, source)]
    inner = json.dumps(
        [[None, None, None,
          [[[0, [[[None, 14]], [True]]]], 14], None, None, args],
         [[[None, None, None, None, None,
            [[t, None, None, None, None, None, o, 1] for t, o in segments],
            None, None, []]], "ko", 1, "ja", args],
         "ja", None, None, None, None, [[[0], [[6, 1]]]]],
        ensure_ascii=False)
    payload = json.dumps([["wrb.fr", "MkEWBc", inner, None, None, None,
                           "generic"]], ensure_ascii=False)
    return ")]}'\n430\n%s\n25\n[[\"e\",4,null,null,582]]\n" % payload


class _FakeResponse:
    def __init__(self, raw, headers=None):
        self.raw = raw
        self.headers = headers or {}
    def __enter__(self):
        return self
    def __exit__(self, *args):
        return False
    def read(self):
        return self.raw.encode("utf-8")


class GoogleAdvancedProviderTests(unittest.TestCase):
    def setUp(self):
        # Isolate RPC tests from the preliminary live-page session request.
        self.session_patch = patch.object(
            GoogleAdvancedTranslator, "_get_web_session",
            return_value={"f.sid": "test-fsid", "bl": "test-bl", "at": "test-at"})
        self.session_patch.start()

    def tearDown(self):
        self.session_patch.stop()

    def test_factory_returns_google_advanced_without_api_key(self):
        instance = create_translator({
            "provider": "google_advanced", "api_key": "",
            "source_language": "", "target_language": "KO",
        })
        self.assertIsInstance(instance, GoogleAdvancedTranslator)

    @patch("translator.google_advanced.urlopen")
    def test_sends_mkewbc_rpc_with_advanced_model_flag(self, mock_urlopen):
        source = "猫の手も借りたいほど忙しい。"
        translated = "고양이의 손도 빌리고 싶을 정도로 바빠서 잘 부탁드립니다."
        mock_urlopen.return_value = _FakeResponse(
            _batchexecute_response(translated, source))
        instance = GoogleAdvancedTranslator("", "JA", "KO")
        result = instance._translate_chunk(source)
        self.assertEqual(result, translated)
        request = mock_urlopen.call_args.args[0]
        self.assertEqual(request.get_method(), "POST")
        self.assertTrue(request.full_url.startswith(instance.ENDPOINT + "?"))
        query = parse_url_qs(urlparse(request.full_url).query)
        self.assertEqual(query["rpcids"], ["MkEWBc"])
        self.assertEqual(query["f.sid"], ["test-fsid"])
        self.assertEqual(query["bl"], ["test-bl"])
        self.assertIn("_reqid", query)
        post = parse_qs(request.data.decode("ascii"), encoding="utf-8")
        self.assertEqual(post["at"], ["test-at"])
        # The captured web-UI request shape: 6th argument selects the model.
        freq = parse_qs(request.data.decode("ascii"), encoding="utf-8")["f.req"][0]
        self.assertIn("MkEWBc", freq)
        self.assertIn(source, freq)
        self.assertIn(', 1, null, 1]', freq)

    @patch("translator.google_advanced.urlopen")
    def test_classic_model_flag_can_be_selected(self, mock_urlopen):
        source = "猫の手も借りたいほど忙しい。"
        translated = "고양이의 손도 빌리고 싶을 정도로 바빠서 잘 부탁드립니다."
        mock_urlopen.return_value = _FakeResponse(
            _batchexecute_response(translated, source, model=2))
        instance = GoogleAdvancedTranslator("", "JA", "KO")

        class Classic(GoogleAdvancedTranslator):
            MODEL = 2

        instance = Classic("", "JA", "KO")
        self.assertEqual(instance._translate_chunk(source), translated)
        freq = parse_qs(mock_urlopen.call_args.args[0].data.decode("ascii"),
                        encoding="utf-8")["f.req"][0]
        self.assertIn(', 1, null, 2]', freq)

    @patch("translator.google_advanced.urlopen")
    def test_echoed_source_raises(self, mock_urlopen):
        source = "猫の手も借りたいほど忙しい。"
        # Degradation signature observed on flagged clients (0.5.6): the
        # source comes back untranslated.
        mock_urlopen.return_value = _FakeResponse(
            _batchexecute_response(source, source))
        instance = GoogleAdvancedTranslator("", "JA", "KO")
        with self.assertRaises(TranslationError):
            instance._translate_chunk(source)

    @patch("translator.google_advanced.urlopen")
    def test_short_or_non_cjk_echo_passes(self, mock_urlopen):
        mock_urlopen.return_value = _FakeResponse(
            _batchexecute_response("BANANA", "BANANA"))
        instance = GoogleAdvancedTranslator("", "EN", "KO")
        # A short latin echo (proper nouns, codes) is not a degradation.
        self.assertEqual(instance._translate_chunk("BANANA"), "BANANA")

    @patch("translator.google_advanced.urlopen")
    def test_translates_whole_text_in_one_request(self, mock_urlopen):
        source = "正義は勝つ。それから…終わる。"
        translated = "정의는 이긴다. 그리고… 끝난다."
        mock_urlopen.return_value = _FakeResponse(
            _batchexecute_response(translated, source))
        instance = GoogleAdvancedTranslator("", "JA", "KO")
        result = instance.translate(source)
        # 0.5.11: no sentence units — the full text (ellipsis included)
        # reaches the endpoint in a single request.
        self.assertEqual(mock_urlopen.call_count, 1)
        freq = parse_qs(
            mock_urlopen.call_args.args[0].data.decode("ascii"),
            encoding="utf-8")["f.req"][0]
        self.assertIn(source, freq)
        self.assertEqual(result, translated)

    @patch("translator.google_advanced.urlopen")
    def test_text_above_web_chunk_limit_stays_one_request(self, mock_urlopen):
        # A 1600-char source is above the web provider's 1200-char chunking
        # but below the 5000-char endpoint cap: still a single request.
        source = "これは例文です。" * 200
        translated = "이것은 예문입니다." * 200
        mock_urlopen.return_value = _FakeResponse(
            _batchexecute_response(translated, source))
        instance = GoogleAdvancedTranslator("", "JA", "KO")
        result = instance.translate(source)
        self.assertEqual(mock_urlopen.call_count, 1)
        self.assertEqual(result, translated)

    @patch("translator.google_advanced.urlopen")
    def test_text_above_endpoint_cap_is_chunked(self, mock_urlopen):
        source = "あ" * 5100
        responses = [
            _FakeResponse(_batchexecute_response("가" * 5000, "あ" * 5000)),
            _FakeResponse(_batchexecute_response("가" * 100, "あ" * 100)),
        ]
        mock_urlopen.side_effect = responses
        instance = GoogleAdvancedTranslator("", "JA", "KO")
        result = instance.translate(source)
        # Above the 5000-char endpoint cap the transport has to chunk; the
        # pieces are still full-text requests, not sentence units.
        self.assertEqual(mock_urlopen.call_count, 2)
        self.assertEqual(result, "가" * 5100)

    @patch("translator.google_advanced.urlopen")
    def test_truncated_response_recovers_remainder(self, mock_urlopen):
        # Reported with a real cell (0.5.11): a three-sentence request came
        # back with only the first sentence translated.
        s1 = "男たちが言うには、高司祭ソダリスが神殿に司祭を集めているそうよ。"
        s2 = "私たちへの復讐を企んでいるの。"
        s3 = "どうかあなたの力で止めて。"
        source = "「" + s1 + s2 + s3 + "」"
        t1 = "남자들이 말하자면, 고사제 소달리스가 성전에 사제를 모으고 있다고 하더라."
        t23 = "우리에 대한 복수를 노리고 있는 거야. 부디 당신의 힘으로 막아 줘."
        responses = [
            _FakeResponse(_batchexecute_response(t1, s1 + s2 + s3)),
            _FakeResponse(_batchexecute_response(t23, s2 + s3)),
        ]
        mock_urlopen.side_effect = responses
        instance = GoogleAdvancedTranslator("", "JA", "KO")
        result = instance.translate(source)
        self.assertEqual(mock_urlopen.call_count, 2)
        first = parse_qs(
            mock_urlopen.call_args_list[0].args[0].data.decode("ascii"),
            encoding="utf-8")["f.req"][0]
        second = parse_qs(
            mock_urlopen.call_args_list[1].args[0].data.decode("ascii"),
            encoding="utf-8")["f.req"][0]
        # Request 1 carried the whole body without the edge quotes; request 2
        # carried only the uncovered remainder.
        self.assertIn(s1 + s2 + s3, first)
        self.assertNotIn("「", first)
        self.assertIn(s2 + s3, second)
        self.assertNotIn(s1, second)
        self.assertEqual(result, "「" + t1 + t23 + "」")

    @patch("translator.google_advanced.urlopen")
    def test_truncated_response_without_progress_raises(self, mock_urlopen):
        s1 = "正義は勝つ。"
        s2 = "それから終わる。"
        responses = [
            _FakeResponse(_batchexecute_response("정의는 이긴다.", s1 + s2)),
            _FakeResponse(_batchexecute_response("그리고", s2)),
        ]
        mock_urlopen.side_effect = responses
        instance = GoogleAdvancedTranslator("", "JA", "KO")
        # The resume request also comes back without a sentence end: the
        # incomplete output is refused instead of being written.
        with self.assertRaises(TranslationError):
            instance.translate(s1 + s2)
        self.assertEqual(mock_urlopen.call_count, 2)

    @patch("translator.google_advanced.urlopen")
    def test_edge_quotes_stay_out_of_request_and_reattach(self, mock_urlopen):
        source = "「こんにちは。」"
        translated = "안녕하세요."
        mock_urlopen.return_value = _FakeResponse(
            _batchexecute_response(translated, source))
        instance = GoogleAdvancedTranslator("", "JA", "KO")
        result = instance.translate(source)
        self.assertEqual(mock_urlopen.call_count, 1)
        freq = parse_qs(
            mock_urlopen.call_args.args[0].data.decode("ascii"),
            encoding="utf-8")["f.req"][0]
        # The edge brackets stay out of the request and come back verbatim
        # (on the whole-text path Google turned the leading 「 into '"').
        self.assertIn("こんにちは。", freq)
        self.assertNotIn("「", freq)
        self.assertEqual(result, "「안녕하세요.」")

    @patch("translator.google_advanced.urlopen")
    def test_session_fetch_reads_wiz_values_and_cookies(self, mock_urlopen):
        page = ('<script>window.WIZ_global_data = '
                '{"FdrFJe":"-42","cfb2h":"build-current",'
                '"SNlM0e":"at-current"};</script>')

        class Headers:
            def get_all(self, name):
                if name.lower() == "set-cookie":
                    return ["NID=test-cookie; Path=/; Secure"]
                return []

        mock_urlopen.return_value = _FakeResponse(page, Headers())
        self.session_patch.stop()
        instance = GoogleAdvancedTranslator("", "JA", "KO")
        self.assertEqual(instance._get_web_session(),
                         {"f.sid": "-42", "bl": "build-current",
                          "at": "at-current"})
        self.assertEqual(instance._cookies, {"NID": "test-cookie"})
        request = mock_urlopen.call_args.args[0]
        self.assertEqual(request.full_url, instance.PAGE_URL)

    def test_parse_dynamic_wiz_session_values(self):
        html = ("<script>window.WIZ_global_data = "
                '{"FdrFJe":"-123456789","cfb2h":"boq_test_20261203.01_p0",'
                '"SNlM0e":"test-token:123456789"};</script>')
        self.assertEqual(
            GoogleAdvancedTranslator._parse_web_session(html),
            {"f.sid": "-123456789", "bl": "boq_test_20261203.01_p0",
             "at": "test-token:123456789"})


    def test_parse_wiz_session_without_optional_at_token(self):
        html = ('<script>window.WIZ_global_data = '
                '{"FdrFJe":"-77","cfb2h":"build-without-token"};</script>')
        self.assertEqual(
            GoogleAdvancedTranslator._parse_web_session(html),
            {"f.sid": "-77", "bl": "build-without-token", "at": None})

    @patch("translator.google_advanced.urlopen")
    def test_request_omits_at_when_page_does_not_expose_it(self, mock_urlopen):
        source = "こんにちは。"
        mock_urlopen.return_value = _FakeResponse(
            _batchexecute_response("안녕하세요.", source))
        instance = GoogleAdvancedTranslator("", "JA", "KO")
        instance._get_web_session = lambda: {
            "f.sid": "test-fsid", "bl": "test-bl", "at": None}
        self.assertEqual(instance._translate_chunk(source), "안녕하세요.")
        post = parse_qs(mock_urlopen.call_args.args[0].data.decode("ascii"),
                        encoding="utf-8")
        self.assertNotIn("at", post)
        query = parse_url_qs(urlparse(mock_urlopen.call_args.args[0].full_url).query)
        self.assertEqual(query["f.sid"], ["test-fsid"])

    def test_parse_wiz_session_fallback(self):
        html = ('"FdrFJe":"-9", "cfb2h":"build-x", '
                '"SNlM0e":"token-x"')
        self.assertEqual(
            GoogleAdvancedTranslator._parse_web_session(html),
            {"f.sid": "-9", "bl": "build-x", "at": "token-x"})

    def test_extract_translation_from_supplied_har_response_shape(self):
        # Same response nesting and [5] segment layout as the user's
        # 2026-12-03 MkEWBc HAR capture (shortened to the relevant payload).
        translated = ("남자들의 말에 따르면, 고위 사제 소달리스가 신전에 "
                      "사제들을 모으고 있다고 해. 우리에게 복수할 계획을 "
                      "꾸미고 있는 거야. 부디 당신의 힘으로 막아 줘.")
        data = [None, [[[None, None, None, None, None,
                         [[translated, None, None, None, None, None,
                           "日本語原文", 1]], None, None, None, []]],
                       "ko", 1, "ja", []]]
        inner = json.dumps(data, ensure_ascii=False)
        payload = json.dumps([["wrb.fr", "MkEWBc", inner, None, None,
                               None, "generic"]], ensure_ascii=False)
        raw = ")]}'\n" + str(len(payload)) + "\n" + payload + "\n"
        self.assertEqual(GoogleAdvancedTranslator._extract_translation(raw),
                         translated)

    def test_extract_translation_ignores_garbage(self):
        self.assertEqual(GoogleAdvancedTranslator._extract_translation(")]}'\njunk"), "")
        self.assertEqual(GoogleAdvancedTranslator._extract_translation(""), "")
        self.assertEqual(GoogleAdvancedTranslator._extract_translation("[[\"e\",4]]"), "")

    def test_extract_translation_joins_all_segments(self):
        raw = _batchexecute_response("", "", segments=[
            ("첫 문장.", "first。"), ("둘째 문장.", "second。")])
        self.assertEqual(
            GoogleAdvancedTranslator._extract_translation(raw),
            "첫 문장.둘째 문장.")


if __name__ == "__main__":
    unittest.main()

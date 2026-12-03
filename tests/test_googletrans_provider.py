import json
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit
from translator.googletrans import GoogleTransTranslator

class FakeResponse:
    def __init__(self, payload): self.payload = payload
    def __enter__(self): return self
    def __exit__(self, *args): return False
    def read(self): return json.dumps(self.payload, ensure_ascii=False).encode("utf-8")

class GoogleTransTests(unittest.TestCase):
    @patch("translator.googletrans.urlopen")
    def test_gtx_translates_one_sentence_per_request_and_rejoins(self, mock_urlopen):
        source = "「そうかもしれません……でも、ナッシャー卿……恐怖です。」"
        # The fake endpoint echoes the request body; the sentence pieces end
        # with terminal punctuation, so the ending validation passes and the
        # rejoined result equals the source.
        def echo(request, timeout=None):
            q = parse_qs(urlsplit(request.full_url).query)["q"][0]
            return FakeResponse([[[q, "src", None, None, 1]]])

        mock_urlopen.side_effect = echo
        result = GoogleTransTranslator("", "", "KO").translate(source)
        sent = [parse_qs(urlsplit(call.args[0].full_url).query)["q"][0]
                for call in mock_urlopen.call_args_list]
        # The double ellipsis is a split point, so this text becomes three
        # requests. Since 0.5.4 the edge brackets (「 leading, 」 trailing)
        # never enter a request: they are stripped before it and re-attached
        # verbatim afterwards, so the echoed result still equals the source.
        self.assertEqual(sent, ["そうかもしれません……", "でも、ナッシャー卿……",
                                "恐怖です。"])
        self.assertEqual(sum(q.count("……") for q in sent), 2)
        self.assertEqual(result, source)
        self.assertFalse(any("「" in q or "」" in q for q in sent))
        request = mock_urlopen.call_args.args[0]
        self.assertEqual(request.get_method(), "GET")

    def test_split_keeps_double_ellipsis_pair_intact(self):
        source = "A" * 1199 + "……" + "B" * 100
        chunks = GoogleTransTranslator._split_text(source)
        self.assertEqual("".join(chunks), source)
        for left, right in zip(chunks, chunks[1:]):
            self.assertFalse(left.endswith("…") and right.startswith("…"))

if __name__ == "__main__":
    unittest.main()

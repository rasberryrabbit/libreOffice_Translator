"""Google Translate public web endpoint adapter (unofficial, no API key).

The provider sends each text as one request to preserve cross-sentence context.
Only inputs above the endpoint's conservative 5000-character request budget
are divided at paragraph/sentence/space boundaries.
"""
import json
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError

from .base import Translator, TranslationError
from .text_utils import convert_japanese_corner_brackets, translate_whole_with_recovery


class GoogleWebTranslator(Translator):
    """Uses Google's public web translation endpoint, not Cloud Translation API."""

    ENDPOINT = "https://translate.googleapis.com/translate_a/single"
    MAX_CHUNK_CHARS = 5000

    @staticmethod
    def _extract_translation(payload):
        if not isinstance(payload, list) or not payload:
            return ""
        sentences = payload[0]
        if not isinstance(sentences, list):
            return ""
        pieces = []
        for sentence in sentences:
            if not (isinstance(sentence, list) and sentence):
                continue
            if isinstance(sentence[0], str):
                pieces.append(sentence[0])
            elif len(sentence) > 1 and isinstance(sentence[1], str):
                pieces.append(sentence[1])
        return "".join(pieces)

    @classmethod
    def _split_text(cls, text):
        """Transport-size splitting only; never split merely at sentence ends."""
        chunks, remaining = [], text
        while len(remaining) > cls.MAX_CHUNK_CHARS:
            limit = cls.MAX_CHUNK_CHARS
            candidates = [remaining.rfind("\n", 0, limit),
                          remaining.rfind("。", 0, limit),
                          remaining.rfind("！", 0, limit),
                          remaining.rfind("？", 0, limit),
                          remaining.rfind(".", 0, limit),
                          remaining.rfind("!", 0, limit),
                          remaining.rfind("?", 0, limit),
                          remaining.rfind(" ", 0, limit)]
            boundary = max(candidates)
            if boundary < int(limit * 0.55):
                boundary = limit
            else:
                boundary += 1
            if (0 < boundary < len(remaining)
                    and remaining[boundary - 1] == "…"
                    and remaining[boundary] == "…"):
                boundary -= 1
            chunks.append(remaining[:boundary])
            remaining = remaining[boundary:]
        if remaining:
            chunks.append(remaining)
        return chunks or [""]

    def _translate_chunk(self, text):
        query_params = {"client": "gtx",
                        "sl": self.source_language.lower() if self.source_language else "auto",
                        "tl": self.target_language.lower(), "dt": "t"}
        url = self.ENDPOINT + "?" + urlencode(query_params, encoding="utf-8", errors="strict")
        body = urlencode({"q": text}, encoding="utf-8", errors="strict").encode("ascii")
        request = Request(url, data=body, headers={
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/120.0 Safari/537.36",
            "Accept": "application/json,text/plain,*/*",
            "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
        }, method="POST")
        try:
            with urlopen(request, timeout=60) as response:
                payload = json.loads(response.read().decode("utf-8-sig"))
        except HTTPError as exc:
            detail = exc.read().decode("utf-8", "replace")[:500]
            raise TranslationError("Google web HTTP %s: %s" % (exc.code, detail))
        except URLError as exc:
            raise TranslationError("Google web network error: %s" % exc)
        except (ValueError, UnicodeError) as exc:
            raise TranslationError("Google web returned an invalid response: %s" % exc)
        translated = self._extract_translation(payload)
        if not translated:
            raise TranslationError("Google web returned no translation text.")
        return translated

    def _request_whole(self, text):
        """Translate the passage as a whole, splitting only at transport limits."""
        return "".join(self._translate_chunk(chunk)
                       for chunk in self._split_text(text))

    def translate(self, text):
        """Translate full context and retry a tail if Google truncates its reply.

        Since 0.5.26 the retry runs only for Korean targets whose source text
        contains one of … 「 」 〜 ― 『 』; every other request trusts the
        first response (relaxed truncation check). Since 0.5.30 a Japanese
        source has its corner brackets converted to plain '"' first (see
        convert_japanese_corner_brackets).
        """
        text = convert_japanese_corner_brackets(text, self.source_language)
        return translate_whole_with_recovery(
            text, self._request_whole, "Google web", self.target_language)

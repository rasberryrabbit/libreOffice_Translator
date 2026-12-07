"""Google Translate GTX adapter using one request per complete text.

No sentence-unit splitting is performed. Inputs over 5000 characters are
transport-chunked only, at paragraph/sentence/space boundaries. POST keeps
large text out of the URL and avoids URL-length limits.
"""
import json
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError

from .base import Translator, TranslationError
from .text_utils import convert_japanese_corner_brackets, translate_whole_with_recovery


class GoogleTransTranslator(Translator):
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
        for part in sentences:
            if not (isinstance(part, list) and part):
                continue
            if isinstance(part[0], str):
                pieces.append(part[0])
            elif len(part) > 1 and isinstance(part[1], str):
                pieces.append(part[1])
        return "".join(pieces)

    @classmethod
    def _split_text(cls, text):
        chunks, remaining = [], text
        while len(remaining) > cls.MAX_CHUNK_CHARS:
            limit = cls.MAX_CHUNK_CHARS
            candidates = [remaining.rfind("\n", 0, limit),
                          remaining.rfind("。", 0, limit),
                          remaining.rfind("！", 0, limit),
                          remaining.rfind("？", 0, limit),
                          remaining.rfind("……", 0, limit) + 1,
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
        query = {"client": "gtx",
                 "sl": self.source_language.lower() if self.source_language else "auto",
                 "tl": self.target_language.lower(), "dt": "t"}
        url = self.ENDPOINT + "?" + urlencode(query, encoding="utf-8", errors="strict")
        body = urlencode({"q": text}, encoding="utf-8", errors="strict").encode("ascii")
        request = Request(url, data=body, headers={
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/120.0 Safari/537.36",
            "Accept": "application/json,text/plain,*/*",
            "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
        }, method="POST")
        try:
            with urlopen(request, timeout=60) as response:
                raw = response.read().decode("utf-8-sig")
            if raw.startswith(")]}'"):
                raw = raw.split("\n", 1)[-1]
            payload = json.loads(raw)
        except HTTPError as exc:
            detail = exc.read().decode("utf-8", "replace")[:500]
            raise TranslationError("Googletrans HTTP %s: %s" % (exc.code, detail))
        except URLError as exc:
            raise TranslationError("Googletrans network error: %s" % exc)
        except (ValueError, UnicodeError) as exc:
            raise TranslationError("Googletrans returned an invalid response: %s" % exc)
        translated = self._extract_translation(payload)
        if not translated:
            raise TranslationError("Googletrans returned no translation text.")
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
            text, self._request_whole, "Googletrans", self.target_language)

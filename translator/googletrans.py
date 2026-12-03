"""Google Translate Ajax/GTX adapter compatible with py-googletrans request style.

This is a small synchronous adapter, not a vendored copy of py-googletrans.
It uses the same translate.googleapis.com GTX endpoint and parameter layout,
without requiring third-party httpx/asyncio dependencies in LibreOffice.

Since 0.5.0 this provider translates sentence by sentence: the text is split
at ellipsis and paragraph-end characters (translator.text_utils), each
sentence is sent as its own request, every translated sentence must keep its
ending punctuation, and the results are rejoined with the original
whitespace. This is the workaround for Google truncating responses after an
ellipsis; the API-key providers do not need or use this behavior.

Since 0.5.5, complete markup tokens ([bracketed], <tags>) are their own
units; tags and code-like brackets pass through verbatim (see
translator.text_utils for the degradation behavior this works around).
"""
import json
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError

from .base import Translator, TranslationError
from .text_utils import translate_by_units


class GoogleTransTranslator(Translator):
    ENDPOINT = "https://translate.googleapis.com/translate_a/single"
    MAX_CHUNK_CHARS = 1200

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
                # Google occasionally answers a segment with no translation
                # (None); keep the original text instead of dropping it.
                pieces.append(part[1])
        return "".join(pieces)

    @classmethod
    def _split_text(cls, text):
        chunks, remaining = [], text
        while len(remaining) > cls.MAX_CHUNK_CHARS:
            limit = cls.MAX_CHUNK_CHARS
            # Prefer semantic boundaries. Keep the Japanese double-ellipsis
            # sequence (U+2026 U+2026) together when a chunk boundary is near.
            candidates = [
                remaining.rfind("\n", 0, limit),
                remaining.rfind("。", 0, limit),
                remaining.rfind("！", 0, limit),
                remaining.rfind("？", 0, limit),
                remaining.rfind("……", 0, limit) + 1,
                remaining.rfind(".", 0, limit),
                remaining.rfind("!", 0, limit),
                remaining.rfind("?", 0, limit),
                remaining.rfind(" ", 0, limit),
            ]
            boundary = max(candidates)
            if boundary < int(limit * 0.55):
                boundary = limit
            else:
                boundary += 1
            if (0 < boundary < len(remaining)
                    and remaining[boundary - 1] == "…"
                    and remaining[boundary] == "…"):
                boundary += 1
            chunks.append(remaining[:boundary])
            remaining = remaining[boundary:]
        if remaining:
            chunks.append(remaining)
        return chunks or [""]

    def _translate_chunk(self, text):
        params = {
            "client": "gtx",
            "sl": self.source_language.lower() if self.source_language else "auto",
            "tl": self.target_language.lower(),
            "dt": "t",
            "q": text,
        }
        url = self.ENDPOINT + "?" + urlencode(params, encoding="utf-8", errors="strict")
        request = Request(url, headers={
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/120.0 Safari/537.36",
            "Accept": "application/json,text/plain,*/*",
        }, method="GET")
        try:
            with urlopen(request, timeout=45) as response:
                raw = response.read()
            # py-googletrans also normalizes JSON responses before parsing.
            decoded = raw.decode("utf-8-sig")
            if decoded.startswith(")]}'"):
                decoded = decoded.split("\n", 1)[-1]
            payload = json.loads(decoded)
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

    def _translate_unit(self, unit):
        """Translate one sentence unit (a single request for normal lengths)."""
        return "".join(
            self._translate_chunk(chunk) for chunk in self._split_text(unit))

    def translate(self, text):
        """Translate text sentence by sentence, then rejoin the results.

        The source text is split at ellipsis and paragraph-end characters.
        Each sentence is sent as its own request, so a response that Google
        truncates cannot swallow the rest of the text, and a translated
        sentence that lost its ending punctuation raises TranslationError
        instead of silently producing incomplete output. The per-sentence
        results are rejoined with the original whitespace.
        """
        if not isinstance(text, str):
            text = str(text)
        if not text:
            return ""
        return translate_by_units(text, self._translate_unit)

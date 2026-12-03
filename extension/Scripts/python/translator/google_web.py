"""Google Translate web endpoint adapter (unofficial, no API key).

Requests are sent as UTF-8 form-encoded POST bodies so source text is not
placed in the URL. Long source strings remain bounded as an extra safeguard.
Unicode text is passed unchanged; no NFKC/NFKD normalization is applied.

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


class GoogleWebTranslator(Translator):
    """Uses Google's public web translation endpoint, not Cloud Translation API.

    This endpoint is undocumented and may change or rate-limit automated clients.
    Do not use it for high-volume or business-critical workloads.
    """

    ENDPOINT = "https://translate.googleapis.com/translate_a/single"
    MAX_CHUNK_CHARS = 1200

    @staticmethod
    def _extract_translation(payload):
        # Standard response: [ [[translated, original, ...], ...], ... ]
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
                # Google occasionally answers a segment with no translation
                # (None); keep the original text instead of dropping it.
                pieces.append(sentence[1])
        return "".join(pieces)

    @classmethod
    def _split_text(cls, text):
        """Split only at boundaries where possible; preserve every source char."""
        chunks = []
        remaining = text
        while len(remaining) > cls.MAX_CHUNK_CHARS:
            limit = cls.MAX_CHUNK_CHARS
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
        query_params = {
            "client": "gtx",
            "sl": self.source_language.lower() if self.source_language else "auto",
            "tl": self.target_language.lower(),
            "dt": "t",
        }
        # Keep only short protocol options in the URL. The potentially long
        # source text is UTF-8 form-encoded in the POST body.
        url = self.ENDPOINT + "?" + urlencode(
            query_params, encoding="utf-8", errors="strict")
        body = urlencode({"q": text}, encoding="utf-8", errors="strict").encode("ascii")
        request = Request(url, data=body, headers={
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                          "AppleWebKit/537.36 Chrome/120.0 Safari/537.36",
            "Accept": "application/json,text/plain,*/*",
            "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
        }, method="POST")
        try:
            with urlopen(request, timeout=45) as response:
                raw = response.read()
            payload = json.loads(raw.decode("utf-8"))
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

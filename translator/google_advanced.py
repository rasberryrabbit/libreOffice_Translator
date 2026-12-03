"""Google Translate web UI route with the Gemini-based 'Advanced' model.

translate.google.com sends text translation through the batchexecute RPC
MkEWBc (/DataService.GetTranslation). Captured from the web UI (0.5.6): the
request's sixth argument selects the text translation model, 1 = Advanced
(the Gemini-based model behind the UI's '고급 — 정확도가 개선된 Gemini 기반
번역' option) and 2 = Classic:

    f.req=[[["MkEWBc","[[\\"text\\",\\"sl\\",\\"tl\\",1,null,1],[]]",null,"generic"]]]&

No cookies, f.sid, or API key are required to send the request (verified
browser-free). Whether Google actually serves the Gemini model for it is
decided server-side (session, experiment flags, client reputation): from
some environments both model flags answer with identical classic-model
output. This provider therefore sends the flag, raises on the observed
echo degradation, and inherits the sentence-unit, markup, and
ending-validation logic from GoogleWebTranslator unchanged.
"""
import json
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError

from .base import TranslationError
from .google_web import GoogleWebTranslator
from .text_utils import _CJKISH

_RPC = "MkEWBc"


class GoogleAdvancedTranslator(GoogleWebTranslator):
    """Uses Google's web UI RPC with the Advanced (Gemini-based) model flag.

    MODEL 1 = Advanced (Gemini-based), 2 = Classic. The class exists so the
    model choice can be sent without a browser session; Google may still
    answer with the classic model depending on server-side gating.
    """

    ENDPOINT = ("https://translate.google.com/_/TranslateWebserverUi"
                "/data/batchexecute")
    MODEL = 1

    _QUERY = {
        "rpcids": _RPC,
        "source-path": "/",
        "bl": "boq_translate-webserver_20261201.03_p0",
        "hl": "ko",
        "soc-app": "1",
        "soc-platform": "1",
        "soc-device": "1",
        "rt": "c",
    }

    @staticmethod
    def _extract_translation(raw):
        """Parse a batchexecute response; translation sits at [1][0][0][5][0][0].

        The response body starts with )]}' followed by length-prefixed lines;
        the payload line is a JSON array whose [0][2] is an inner JSON string.
        """
        for line in raw.splitlines():
            if not line.startswith("["):
                continue
            try:
                arr = json.loads(line)
                inner = arr[0][2] if arr and arr[0] and len(arr[0]) > 2 else None
                if not isinstance(inner, str):
                    return ""
                data = json.loads(inner)
                try:
                    return data[1][0][0][5][0][0]
                except (TypeError, IndexError, KeyError):
                    return ""
            except (ValueError, UnicodeError):
                return ""
        return ""

    def _translate_chunk(self, text):
        args = [[text,
                 self.source_language.lower() if self.source_language else "auto",
                 self.target_language.lower(),
                 1, None, self.MODEL], []]
        freq = [[[_RPC, json.dumps(args, ensure_ascii=False), None, "generic"]]]
        body = urlencode({"f.req": json.dumps(freq, ensure_ascii=False)},
                         encoding="utf-8", errors="strict").encode("ascii")
        url = self.ENDPOINT + "?" + urlencode(self._QUERY, encoding="utf-8",
                                              errors="strict")
        request = Request(url, data=body, headers={
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                          "AppleWebKit/537.36 Chrome/120.0 Safari/537.36",
            "Accept": "application/json,text/plain,*/*",
            "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
            "Origin": "https://translate.google.com",
            "Referer": "https://translate.google.com/",
        }, method="POST")
        try:
            with urlopen(request, timeout=60) as response:
                raw = response.read()
            translated = self._extract_translation(raw.decode("utf-8"))
        except HTTPError as exc:
            detail = exc.read().decode("utf-8", "replace")[:500]
            raise TranslationError(
                "Google advanced HTTP %s: %s" % (exc.code, detail))
        except URLError as exc:
            raise TranslationError("Google advanced network error: %s" % exc)
        except (ValueError, UnicodeError) as exc:
            raise TranslationError(
                "Google advanced returned an invalid response: %s" % exc)

        if not translated:
            raise TranslationError(
                "Google advanced returned no translation text.")
        if (translated.strip() == text.strip() and len(text) >= 8
                and _CJKISH.search(text)):
            # The known degradation signature (observed on flagged clients,
            # 0.5.6): the source is echoed back untranslated. A genuine
            # ja/zh->ko translation of an 8+ character sentence practically
            # never matches the source.
            raise TranslationError(
                "Google advanced returned the source text unchanged "
                "(degraded response).")
        return translated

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
output. This provider therefore sends the flag and raises on the observed
echo degradation. Since 0.5.11 it no longer inherits the sentence-unit
pipeline from GoogleWebTranslator: the Gemini-based model translates with
full context, so the whole text goes to the endpoint as-is in one request
(only texts above the endpoint's 5000-character input cap are still split,
at paragraph/sentence/space boundaries, because Google cannot accept more).
Since 0.5.12 a response that stops mid-text is detected by comparing the
source's terminal-punctuation runs against the response's; the uncovered
remainder is translated as one more request and appended, and output that
still lacks sentence endings raises instead of being written truncated.
"""
import json
import random
import re
from http.cookies import SimpleCookie
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError

from .base import TranslationError
from .google_web import GoogleWebTranslator
from .text_utils import (_CJKISH, _UNIT_TERMINALS, _split_leading_openers,
                         _split_trailing_closers)

_RPC = "MkEWBc"

# Terminal punctuation that marks a sentence end (the same class the
# sentence splitter uses, so both sides of the recovery comparison count
# the same thing).
_TERMINAL_RUN = re.compile(
    "[" + "".join(re.escape(c) for c in _UNIT_TERMINALS) + "]+")

# Recovery attempts before an incomplete response is refused.
_MAX_RECOVERY_PASSES = 4


def _count_terminal_runs(text):
    """Number of maximal terminal-punctuation runs ("다.", "そうよ。…") in text."""
    return len(_TERMINAL_RUN.findall(text))


def _source_after_terminal_runs(text, covered):
    """Split (remaining_source, joiner) after the `covered`-th terminal run.

    The remaining source starts at the first character after that run; the
    whitespace that separated it from the next sentence is returned as the
    joiner, so the appended resume translation keeps the source's spacing.
    """
    matches = list(_TERMINAL_RUN.finditer(text))
    if covered <= 0 or covered > len(matches):
        return text, ""
    end = matches[covered - 1].end()
    joiner_end = end
    while joiner_end < len(text) and text[joiner_end].isspace():
        joiner_end += 1
    return text[joiner_end:], text[end:joiner_end]


class GoogleAdvancedTranslator(GoogleWebTranslator):
    """Uses Google's web UI RPC with the Advanced (Gemini-based) model flag.

    MODEL 1 = Advanced (Gemini-based), 2 = Classic. The class exists so the
    model choice can be sent without a browser session; Google may still
    answer with the classic model depending on server-side gating.
    """

    ENDPOINT = ("https://translate.google.com/_/TranslateWebserverUi"
                "/data/batchexecute")
    MODEL = 1
    # The translate.google.com input cap: everything up to it is sent as one
    # request; only longer sources are split by _split_text as a last resort.
    MAX_CHUNK_CHARS = 5000

    PAGE_URL = "https://translate.google.com/"
    SESSION_TIMEOUT = 30

    # The web UI publishes these values in WIZ_global_data. They are
    # intentionally fetched at runtime: f.sid, bl and at are short-lived and
    # must not be copied from a HAR or hard-coded in the extension.
    _WIZ_KEYS = {
        "f.sid": "FdrFJe",
        "bl": "cfb2h",
        "at": "SNlM0e",
    }

    def __init__(self, api_key, source_language="", target_language="KO"):
        super().__init__(api_key, source_language, target_language)
        self._web_session = None
        self._cookies = {}
        self._reqid = random.randint(1000, 9999)

    @staticmethod
    def _header_values(headers, name):
        """Return all values for a response header across urllib variants."""
        if headers is None:
            return []
        getter = getattr(headers, "get_all", None)
        if getter:
            return getter(name) or []
        value = headers.get(name) if hasattr(headers, "get") else None
        return [value] if value else []

    def _remember_cookies(self, headers):
        for value in self._header_values(headers, "Set-Cookie"):
            cookie = SimpleCookie()
            try:
                cookie.load(value)
            except Exception:
                continue
            for name, morsel in cookie.items():
                self._cookies[name] = morsel.value

    @classmethod
    def _parse_web_session(cls, html):
        """Extract current WIZ_global_data values from the Translate page."""
        match = re.search(
            r"WIZ_global_data\s*=\s*(\{.*?\})\s*;", html, re.S)
        values = {}
        if match:
            try:
                wiz = json.loads(match.group(1))
                values = {name: wiz.get(key)
                          for name, key in cls._WIZ_KEYS.items()}
            except (TypeError, ValueError):
                values = {}
        # Fallback for page variants where the object is not directly JSON
        # parseable, while still extracting only the three known properties.
        for name, key in cls._WIZ_KEYS.items():
            if not values.get(name):
                found = re.search(
                    r'"' + re.escape(key) + r'"\s*:\s*"([^"]+)"', html)
                if found:
                    values[name] = found.group(1)
        # f.sid and bl identify the current batchexecute session.  The
        # anti-CSRF form token (at / SNlM0e) is not exposed by every page
        # variant, even when the page contains valid session identifiers.
        # Keep looking in escaped script payloads before falling back to a
        # token-less request; do not reject the entire page solely because
        # this optional value is absent.
        if not values.get("at"):
            token_patterns = (
                r'"SNlM0e"\s*:\s*"([^"\\]+)"',
                r'\\x22SNlM0e\\x22\s*:\s*\\x22([^\\]+)',
                r'\\"SNlM0e\\"\s*:\s*\\"([^\\]+)',
            )
            for pattern in token_patterns:
                found = re.search(pattern, html)
                if found:
                    values["at"] = found.group(1)
                    break
        missing = [name for name in ("f.sid", "bl") if not values.get(name)]
        if missing:
            raise TranslationError(
                "Google Translate page did not expose required session data: "
                + ", ".join(missing)
                + ". The page may have changed or returned a consent page.")
        values.setdefault("at", None)
        return values

    def _get_web_session(self):
        if self._web_session is not None:
            return self._web_session
        page_request = Request(self.PAGE_URL, headers={
            "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                           "AppleWebKit/537.36 Chrome/120.0 Safari/537.36"),
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        })
        try:
            with urlopen(page_request, timeout=self.SESSION_TIMEOUT) as response:
                html = response.read().decode("utf-8", "replace")
                self._remember_cookies(getattr(response, "headers", None))
            self._web_session = self._parse_web_session(html)
        except HTTPError as exc:
            raise TranslationError(
                "Google Translate session HTTP %s while loading the web page." % exc.code)
        except URLError as exc:
            raise TranslationError(
                "Google Translate session network error: %s" % exc)
        except (ValueError, UnicodeError) as exc:
            raise TranslationError(
                "Could not read Google Translate session page: %s" % exc)
        return self._web_session

    def _next_reqid(self):
        self._reqid += 100000
        return str(self._reqid)

    def _build_request_url(self, session):
        query = {
            "rpcids": _RPC,
            "source-path": "/",
            "f.sid": session["f.sid"],
            "bl": session["bl"],
            "hl": "ko",
            "soc-app": "1",
            "soc-platform": "1",
            "soc-device": "1",
            "_reqid": self._next_reqid(),
            "rt": "c",
        }
        return self.ENDPOINT + "?" + urlencode(query, encoding="utf-8")

    @staticmethod
    def _extract_translation(raw):
        """Parse a batchexecute response; the pieces sit at [1][0][0][5][i][0].

        The response body starts with )]}' followed by length-prefixed lines;
        the payload line is a JSON array whose [0][2] is an inner JSON string.
        Every segment of [5] is joined (long requests may be answered in
        several pieces), and a piece that carries no translation keeps the
        original text, mirroring the web provider's multi-piece handling.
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
                segments = data[1][0][0][5]
            except (TypeError, IndexError, KeyError, ValueError, UnicodeError):
                return ""
            if not isinstance(segments, list):
                return ""
            pieces = []
            for seg in segments:
                if isinstance(seg, list) and seg:
                    if isinstance(seg[0], str):
                        pieces.append(seg[0])
                    elif len(seg) > 1 and isinstance(seg[1], str):
                        pieces.append(seg[1])
            return "".join(pieces)
        return ""

    def _translate_chunk(self, text):
        args = [[text,
                 self.source_language.lower() if self.source_language else "auto",
                 self.target_language.lower(),
                 1, None, self.MODEL], []]
        freq = [[[_RPC, json.dumps(args, ensure_ascii=False), None, "generic"]]]
        session = self._get_web_session()
        body_fields = {
            "f.req": json.dumps(freq, ensure_ascii=False),
        }
        # The current web UI usually supplies `at`, but some valid page
        # variants expose f.sid/bl without SNlM0e. In that case try the RPC
        # without the optional token instead of failing before the request.
        if session.get("at"):
            body_fields["at"] = session["at"]
        body = urlencode(body_fields, encoding="utf-8", errors="strict").encode("ascii")
        headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                          "AppleWebKit/537.36 Chrome/120.0 Safari/537.36",
            "Accept": "application/json,text/plain,*/*",
            "Content-Type": "application/x-www-form-urlencoded;charset=UTF-8",
            "Origin": "https://translate.google.com",
            "Referer": "https://translate.google.com/",
        }
        if self._cookies:
            headers["Cookie"] = "; ".join(
                "%s=%s" % item for item in sorted(self._cookies.items()))
        request = Request(self._build_request_url(session), data=body,
                          headers=headers, method="POST")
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

    def _request_whole(self, text):
        """Translate a whole text (any length) with the fewest requests.

        Everything up to MAX_CHUNK_CHARS (the translate.google.com input
        cap) goes as one request; only longer sources are split by
        _split_text at paragraph/sentence/space boundaries, because the
        endpoint itself cannot accept more than that.
        """
        return "".join(
            self._translate_chunk(chunk) for chunk in self._split_text(text))

    def translate(self, text):
        """Translate the whole text with full context, recovering truncation.

        The sentence-by-sentence splitting in GoogleWebTranslator (0.5.0)
        works around the classic model truncating responses after an
        ellipsis and validates every sentence ending. The Gemini-based
        Advanced model translates best when the full text arrives with its
        context intact, so the entire source goes to the endpoint as-is:
        no unit splitting, no markup pass-through, no ending validation.

        Quote/bracket runs at the text edges still stay out of the request
        and are re-attached verbatim (0.5.4): on the whole-text path Google
        turned the leading 「 into a stray '"' (observed 0.5.12 with a real
        cell), while the source brackets must survive unchanged.

        0.5.12: the Advanced endpoint can still stop its response after the
        first sentence. The terminal-punctuation runs of the response are
        counted against the source's; on a shortfall, the original text
        after the last covered sentence end is translated as one more
        whole-text request and appended — with the source's own separator
        whitespace — repeating up to _MAX_RECOVERY_PASSES times. Output
        that still lacks sentence endings raises TranslationError instead
        of silently writing truncated text. The converse (the server
        translates everything but drops one mark) cannot be distinguished
        and would duplicate the tail; Google keeps terminal punctuation
        reliably, so a shortfall is treated as truncation.
        """
        if not isinstance(text, str):
            text = str(text)
        if not text:
            return ""
        body, trailing_closers = _split_trailing_closers(text)
        leading_openers, body = _split_leading_openers(body)
        if not body.strip():
            # Nothing but quote/bracket remnants: keep the text verbatim.
            return text
        result = self._request_whole(body)
        if isinstance(result, str):
            result = result.strip()
        source_runs = _count_terminal_runs(body)
        for _ in range(_MAX_RECOVERY_PASSES):
            covered = _count_terminal_runs(result)
            if covered >= source_runs:
                break
            resume, joiner = _source_after_terminal_runs(body, covered)
            if not resume.strip():
                break
            extra = self._request_whole(resume)
            if isinstance(extra, str):
                extra = extra.strip()
            before = covered
            result = result + joiner + extra
            if _count_terminal_runs(result) <= before:
                # The server truncated again without any sentence end:
                # retrying cannot make progress.
                break
        if _count_terminal_runs(result) < source_runs:
            raise TranslationError(
                "Google advanced response is missing %d of %d sentence "
                "endings (truncated, unrecoverable)."
                % (source_runs - _count_terminal_runs(result), source_runs))
        return leading_openers + result + trailing_closers

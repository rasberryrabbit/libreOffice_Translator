"""Direct Gemini Developer API translation provider (REST, stdlib only)."""
import json
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError

from .base import Translator, TranslationError
from .text_utils import convert_japanese_corner_brackets


class GeminiTranslator(Translator):
    API_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"

    def __init__(self, api_key, source_language="", target_language="KO", model="gemini-3.8-flash"):
        super().__init__(api_key, source_language, target_language)
        self.model = (model or "gemini-3.8-flash").strip()

    def translate(self, text):
        if not isinstance(text, str):
            text = str(text)
        text = convert_japanese_corner_brackets(text, self.source_language)
        if not text:
            return ""
        source = self.source_language or "automatically detected language"
        prompt = (
            "Translate the following text into " + self.target_language + ".\n"
            "Source language: " + source + ".\n"
            "This is dialogue from a story or video game. Translate naturally and faithfully, "
            "preserving the full context across all sentences. Keep character names consistent; "
            "translate titles and roles by meaning rather than transliteration where appropriate. "
            "Preserve speaker intent, tone, dialogue style, punctuation, paragraph breaks, and "
            "all information. Do not summarize, omit, explain, or add content. Return only the translation.\n\n"
            "TEXT TO TRANSLATE:\n" + text
        )
        payload = {
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
        }
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        request = Request(self.API_URL.format(model=self.model), data=body, headers={
            "Content-Type": "application/json; charset=utf-8",
            "x-goog-api-key": self.api_key,
        }, method="POST")
        try:
            with urlopen(request, timeout=90) as response:
                data = json.loads(response.read().decode("utf-8"))
        except HTTPError as exc:
            detail = exc.read().decode("utf-8", "replace")[:1000]
            raise TranslationError("Gemini API HTTP %s: %s" % (exc.code, detail))
        except URLError as exc:
            raise TranslationError("Gemini API network error: %s" % exc)
        except (ValueError, UnicodeError) as exc:
            raise TranslationError("Gemini API returned an invalid response: %s" % exc)
        candidates = data.get("candidates") or []
        parts = []
        if candidates:
            content = candidates[0].get("content") or {}
            for part in content.get("parts") or []:
                value = part.get("text")
                if isinstance(value, str):
                    parts.append(value)
        result = "".join(parts).strip()
        if not result:
            reason = (candidates[0].get("finishReason") if candidates else None)
            raise TranslationError("Gemini API returned no translation text (finishReason=%s)." % reason)
        return result

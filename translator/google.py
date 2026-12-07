from .base import Translator, TranslationError
from .http_util import post_json
from .text_utils import convert_japanese_corner_brackets


class GoogleTranslator(Translator):
    def translate(self, text):
        text = convert_japanese_corner_brackets(text, self.source_language)
        payload = {"q": [text], "target": self.target_language.lower(), "format": "text"}
        if self.source_language:
            payload["source"] = self.source_language.lower()
        data = post_json(
            "https://translation.googleapis.com/language/translate/v2?key=" + self.api_key,
            payload
        )
        translations = (data.get("data") or {}).get("translations") or []
        if not translations or not translations[0].get("translatedText"):
            raise TranslationError("Google returned no translation.")
        return translations[0]["translatedText"]

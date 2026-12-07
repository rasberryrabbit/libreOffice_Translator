from .base import Translator, TranslationError
from .http_util import post_json
from .text_utils import convert_japanese_corner_brackets


class DeepLTranslator(Translator):
    def translate(self, text):
        text = convert_japanese_corner_brackets(text, self.source_language)
        endpoint = ("https://api-free.deepl.com/v2/translate"
                    if self.api_key.endswith(":fx")
                    else "https://api.deepl.com/v2/translate")
        payload = {"text": [text], "target_lang": self.target_language.upper()}
        if self.source_language:
            payload["source_lang"] = self.source_language.upper()
        data = post_json(endpoint, payload, {"Authorization": "DeepL-Auth-Key " + self.api_key})
        translations = data.get("translations") or []
        if not translations or not translations[0].get("text"):
            raise TranslationError("DeepL returned no translation.")
        return translations[0]["text"]

from .base import Translator, TranslationError
from .http_util import post_json
from .text_utils import convert_japanese_corner_brackets


class OpenAITranslator(Translator):
    def __init__(self, api_key, source_language="", target_language="KO", model="gpt-6.2-astra"):
        super().__init__(api_key, source_language, target_language)
        self.model = model

    def translate(self, text):
        text = convert_japanese_corner_brackets(text, self.source_language)
        source = self.source_language or "automatically detected language"
        instructions = (
            "You are a professional translator. Translate the user's text into "
            + self.target_language
            + ". Source language: " + source + ". Preserve meaning, tone, names, "
              "numbers, punctuation, and line breaks. Return only the translation; "
              "do not explain it or add quotation marks."
        )
        data = post_json(
            "https://api.openai.com/v1/responses",
            {"model": self.model, "instructions": instructions, "input": text},
            {"Authorization": "Bearer " + self.api_key}
        )
        # Responses API may contain multiple output items; collect text blocks.
        chunks = []
        for item in data.get("output", []):
            if item.get("type") == "message":
                for part in item.get("content", []):
                    if part.get("type") == "output_text" and part.get("text"):
                        chunks.append(part["text"])
        result = "".join(chunks).strip()
        if not result:
            raise TranslationError("OpenAI returned no output_text.")
        return result

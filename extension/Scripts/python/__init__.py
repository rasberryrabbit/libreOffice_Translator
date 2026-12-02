from .base import TranslationError
from .deepl import DeepLTranslator
from .google import GoogleTranslator
from .openai import OpenAITranslator


def create_translator(settings):
    provider = settings.get("provider", "deepl").lower()
    key = settings.get("api_key", "").strip()
    source = settings.get("source_language", "").strip()
    target = settings.get("target_language", "KO").strip()
    if not key:
        raise TranslationError("API key is not configured.")
    if provider == "deepl":
        return DeepLTranslator(key, source, target)
    if provider == "google":
        return GoogleTranslator(key, source, target)
    if provider == "openai":
        return OpenAITranslator(key, source, target, settings.get("openai_model", "gpt-6.2-astra"))
    raise TranslationError("Unknown provider: " + provider)

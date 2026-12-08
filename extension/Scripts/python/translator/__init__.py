from .base import TranslationError
from .deepl import DeepLTranslator
from .google import GoogleTranslator
from .google_web import GoogleWebTranslator
from .googletrans import GoogleTransTranslator
from .gemini import GeminiTranslator
from .openai import OpenAITranslator
from .google_browser_advanced import GoogleBrowserAdvancedTranslator
from .google_advanced import GoogleAdvancedTranslator


def create_translator(settings):
    provider = settings.get("provider", "deepl").lower()
    key = settings.get("api_key", "").strip()
    source = settings.get("source_language", "").strip()
    target = settings.get("target_language", "KO").strip()
    if provider == "google_web":
        return GoogleWebTranslator("", source, target)
    if provider == "googletrans":
        return GoogleTransTranslator("", source, target)
    if provider == "google_browser_advanced":
        return GoogleBrowserAdvancedTranslator("", source, target)
    if provider == "google_advanced":
        return GoogleAdvancedTranslator("", source, target)
    if provider == "gemini":
        if not key:
            raise TranslationError("Gemini API key is not configured.")
        return GeminiTranslator(key, source, target, settings.get("gemini_model", "gemini-3.8-flash"))
    if not key:
        raise TranslationError("API key is not configured for provider: " + provider)
    if provider == "deepl":
        return DeepLTranslator(key, source, target)
    if provider == "google":
        return GoogleTranslator(key, source, target)
    if provider == "openai":
        return OpenAITranslator(key, source, target, settings.get("openai_model", "gpt-6.2-astra"))
    raise TranslationError("Unknown provider: " + provider)

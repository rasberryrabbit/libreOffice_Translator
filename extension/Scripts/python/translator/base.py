class TranslationError(Exception):
    pass


class Translator:
    def __init__(self, api_key, source_language="", target_language="KO"):
        self.api_key = api_key
        self.source_language = source_language
        self.target_language = target_language

    def translate(self, text):
        raise NotImplementedError

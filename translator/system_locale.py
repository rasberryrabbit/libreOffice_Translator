"""System-language detection for the default target language.

The user's system language decides the pre-filled default target language
in the settings dialog (0.5.9). Only the pure parsing lives here (unit
tested); the LibreOffice configuration probe is in calc_translator.py
because it needs the UNO runtime.
"""
import os


def parse_language(value):
    """Extract an upper-case 2-3 letter language code from a locale value.

    "ko-KR" -> "KO"; "ko_KR.UTF-8" -> "KO"; "en_US@euro" -> "EN";
    "zh-Hans-CN" -> "ZH"; "fil-PH" -> "FIL"; "C", "POSIX", "", None -> "".
    A com.sun.star.lang.Locale struct (attribute `Language`) is accepted
    too. Returns "" when nothing usable is found.
    """
    if value is None:
        return ""
    if hasattr(value, "Language"):  # com.sun.star.lang.Locale struct
        language = str(getattr(value, "Language", "") or "").strip()
        return language.upper() if language.isalpha() and 2 <= len(language) <= 3 else ""
    text = str(value).strip()
    if not text or text.lower() in ("c", "posix"):
        return ""
    code = text.replace("-", "_").split("_", 1)[0]
    code = code.split(".", 1)[0].split("@", 1)[0].strip()
    if code.isalpha() and 2 <= len(code) <= 3:
        return code.upper()
    return ""


def preferred_language(candidates=(), environ=None, fallback="KO"):
    """Pick the default target language from detection candidates.

    candidates: locale strings or Locale structs, most specific first
        (LibreOffice's locale setting, then its UI language).
    environ: mapping to consult via LC_ALL / LC_MESSAGES / LANG after the
        candidates (os.environ when omitted; parameterized for tests).
    fallback: returned when nothing detectable (the historical default).
    """
    if environ is None:
        environ = os.environ
    for candidate in candidates:
        code = parse_language(candidate)
        if code:
            return code
    for name in ("LC_ALL", "LC_MESSAGES", "LANG"):
        code = parse_language(environ.get(name))
        if code:
            return code
    return fallback

# -*- coding: utf-8 -*-
"""Request-text helpers for the translation providers.

`prepare_japanese_ellipsis` keeps Japanese U+2026 ellipses unchanged (0.3.9).

`split_translation_units` / `translate_by_units` (0.4.0, moved into the two
Google web providers in 0.5.0) implement sentence-by-sentence translation:
the Google web endpoints occasionally stop their response at an ellipsis or
paragraph-end character, silently dropping everything that follows. Splitting
the text at exactly those characters, translating each sentence as its own
request, and rejoining the results bounds any such loss to a single sentence.

`validate_unit_ending` (0.5.0) refuses a translated sentence whose final
punctuation disappeared — the visible symptom of a truncated response.
"""

import re

from .base import TranslationError

# Closing quotes/brackets that stay attached to the sentence they close so
# they do not end up at the start of the next unit.
_CLOSERS_CLASS = '["\')\\]}〉》」』】〕›»”’）］｝]'
_CLOSERS = _CLOSERS_CLASS + "*"

# Soft ASCII sentence ends must be followed by whitespace, otherwise
# decimals, URLs, and file names ("3.14", "example.com/a.b") would split.
_SOFT_END = r"[.!?]+" + _CLOSERS + r"\s+"
# Fullwidth/CJK sentence ends and ellipsis characters end a unit even when
# no whitespace follows: Japanese and Korean sentences usually run together
# ("こんにちは。元気ですか") and the ellipsis truncation is exactly what
# this splitting works around.
_HARD_END = r"[。！？…‥⋯]+" + _CLOSERS + r"\s*"
# Three or more ASCII dots act as an ellipsis with or without whitespace.
_ASCII_ELLIPSIS = r"\.{3,}" + _CLOSERS + r"\s*"
# A newline is a paragraph boundary even without terminal punctuation.
_NEWLINE = r"\r?\n"

_BOUNDARY = re.compile("|".join((_SOFT_END, _HARD_END, _ASCII_ELLIPSIS, _NEWLINE)))


def prepare_japanese_ellipsis(text):
    """Keep each Japanese U+2026 character as U+2026, without touching ASCII dots.

    This intentionally does not collapse repeated ellipses and does not convert
    ASCII three-dot sequences ("...") into Unicode ellipsis characters.
    """
    return text


def split_translation_units(text):
    """Split cell text into (leading_whitespace, sentence_core, separator) units.

    A unit boundary is placed after paragraph-end punctuation (``. ! ? 。 ！ ？``),
    ellipsis runs (``… ‥ ⋯`` and ASCII ``...``), closing quotes/brackets that
    follow them, and bare newlines. The separator holds the whitespace that
    followed the boundary, so translating only the cores and rejoining as
    ``lead + translated_core + sep`` preserves the cell's spacing and line
    structure exactly:

    ``"".join(lead + core + sep for lead, core, sep in units) == text``
    """
    pieces = []
    pos = 0
    for match in _BOUNDARY.finditer(text):
        end = match.end()
        if end <= pos:  # zero-width safety guard; cannot normally happen
            continue
        pieces.append(text[pos:end])
        pos = end
    if pos < len(text):
        pieces.append(text[pos:])

    units = []
    for piece in pieces:
        core_end = len(piece.rstrip())
        separator = piece[core_end:]
        body = piece[:core_end]
        lead = body[:len(body) - len(body.lstrip())]
        units.append((lead, body[len(lead):], separator))
    return units


def translate_by_units(text, translate_func, validate=True):
    """Translate each sentence unit separately and reassemble the cell text.

    ``translate_func`` receives one sentence core (never empty, never
    surrounded by whitespace) per call. Each returned string is stripped and
    the unit's original leading/trailing whitespace is re-attached, so the
    joined output keeps the original spacing, punctuation positions, and
    line breaks of the cell.

    With ``validate`` enabled, every translated sentence must keep its
    terminal punctuation when the source sentence had one; a truncated
    response raises TranslationError instead of silently writing an
    incomplete sentence.
    """
    parts = []
    for lead, core, separator in split_translation_units(text):
        if not core:
            parts.append(lead + separator)
            continue
        translated = translate_func(core)
        if isinstance(translated, str):
            translated = translated.strip()
        if validate:
            validate_unit_ending(core, translated)
        parts.append(lead + translated + separator)
    return "".join(parts)


# Terminal punctuation that must survive translation, and the closing
# quotes/brackets that may follow it without hiding it.
_UNIT_TERMINALS = set(".!?。！？…‥⋯")
_UNIT_CLOSERS = set('"\')]}〉》」』】〕›»”’）］｝')


def terminal_punctuation(text):
    """Return the run of terminal punctuation at the very end of text.

    Returns '' when the text does not end with paragraph-end punctuation or
    an ellipsis. Closing quotes/brackets directly after the punctuation do
    not hide it: terminal_punctuation('말했다."') == '.'.
    """
    end = len(text)
    while end > 0 and text[end - 1] in _UNIT_CLOSERS:
        end -= 1
    start = end
    while start > 0 and text[start - 1] in _UNIT_TERMINALS:
        start -= 1
    return text[start:end]


def validate_unit_ending(source_core, translated, max_preview=60):
    """Raise TranslationError when a translated sentence lost its ending.

    A truncated Google response almost always swallows the sentence's final
    punctuation together with the missing tail, so a source sentence that
    ends with paragraph-end punctuation or an ellipsis must produce a
    translation that still ends with some terminal punctuation (the kind may
    change, e.g. '。' -> '.'). Source sentences without terminal punctuation
    cannot be checked and always pass.
    """
    if not terminal_punctuation(source_core):
        return
    if terminal_punctuation(translated):
        return
    source_preview = (source_core if len(source_core) <= max_preview
                      else source_core[:max_preview] + "...")
    target_preview = (translated if len(translated) <= max_preview
                      else translated[:max_preview] + "...")
    raise TranslationError(
        "translated sentence looks truncated (no ending punctuation): "
        "%r -> %r" % (source_preview, target_preview))

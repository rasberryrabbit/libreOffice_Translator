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

Since 0.5.4, quote/bracket runs at the edges of a unit never enter the
provider request. Google renders unmatched brackets unreliably: a trailing
」 comes back as a separate segment holding a stray '"', and a leading 「 is
sometimes turned into '"' or truncates the response. The extension strips a
trailing closer run (attached to a sentence end) and a leading opener run
(only while its matching closer is not inside the same request), translates
the clean body, and re-attaches the source brackets verbatim, so the cell's
quotation structure survives and the truncation judgment never sees brackets.

Since 0.5.5, complete markup tokens are their own units. When a request
mixes several ``[bracketed]`` tokens and ``<tags>`` with running text,
Google degrades the response: it returns a single segment whose translation
covers only the first bracket section while the ``orig`` field still holds
the whole request — the rest is silently lost and no error surfaces. Each
complete ``<tag>`` and ``[bracketed]`` token is therefore split out as its
own unit, where Google answers completely. Tags and code-like brackets
(pure ASCII, no spaces: ``[SE-01]``, ``[1]``, ``[color=#ff0000]``) are
structural, not language: they pass through verbatim without a request.
Language brackets (CJK content or spaces) are translated with their
brackets, which Google keeps when the token is sent on its own.

Since 0.5.26, the whole-text truncation recovery is gated: it only runs
when the source text contains one of the fragile characters (``…``,
``「``/``」``, ``〜``, ``―``, ``『``/``』``) and the target language is
Korean. Google's ordinary punctuation normalization in every other pair
made the terminal-run count look truncated and duplicated tails.

Since 0.5.27, every whole-text request also compares the final sentence
endings (source vs translation, kind-insensitive): a mid-sentence cut
loses the ending, gets one whole re-request, and fails while still
incomplete. Tail-drop truncation stays with the gated count recovery.

Since 0.5.28, `plan_text_batches` / `join_numbered_batch` /
`split_numbered_batch` / `translate_batch_group` collect several Calc cell
texts into one numbered-list request and split the reply back by its
markers. The split is validated strictly and any group whose markers did
not survive falls back to per-cell requests, so batching can only reduce
the request count, never change what a correct result is.

Since 0.5.29, the batch markers are fixed-length tokens (``<@0nn>``)
instead of plain ``1.`` list numbering — a line merge dissolves list
numbers, but placeholder tokens survive inline — and joined batches bypass
the whole-text punctuation machinery (final-ending check, gated
terminal-run recovery): those checks judge one passage's sentences and
cannot tell a merged batch line from a truncation, which turned slow
batches into per-cell fallbacks. Structure loss is caught by the strict
split validation instead, and a marker-less reply is re-asked once before
the per-cell fallback.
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
# Complete XML/HTML-style tags and [bracketed] tokens become their own
# units (0.5.5): Google degrades a request that mixes several of them with
# running text into just the first bracket section.
_TAG = r"</?[A-Za-z][^<>]{0,200}>"
_BRACKETED = r"\[[^\[\]]{0,200}\]"

_BOUNDARY = re.compile("|".join(
    (_SOFT_END, _HARD_END, _ASCII_ELLIPSIS, _NEWLINE, _TAG, _BRACKETED)))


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
    follow them, and bare newlines. Complete ``<tag>`` and ``[bracketed]``
    markup tokens are extracted as their own units (0.5.5). The separator
    holds the whitespace that followed the boundary, so translating only the
    cores and rejoining as ``lead + translated_core + sep`` preserves the
    cell's spacing and line structure exactly:

    ``"".join(lead + core + sep for lead, core, sep in units) == text``
    """
    pieces = []
    pos = 0
    for match in _BOUNDARY.finditer(text):
        if match.start() > pos and text[match.start()] in "<[":
            # A complete markup token starts its own unit.
            pieces.append(text[pos:match.start()])
            pos = match.start()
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

    Quote/bracket runs at the unit edges never enter the request (0.5.4): a
    trailing closing run attached to the sentence end and a leading opening
    run that stays unmatched inside the request are stripped, translated
    without them, and re-attached verbatim. Google renders unmatched brackets
    unreliably — a trailing 」 came back as a stray '"' segment and a leading
    「 was turned into '"' or truncated the response — while the cell's own
    quotation structure must survive unchanged. Brackets therefore also stay
    out of the truncation judgment, which sees only the clean body.

    With ``validate`` enabled, every translated sentence must keep its
    terminal punctuation when the source sentence had one; a truncated
    response raises TranslationError instead of silently writing an
    incomplete sentence.

    Complete ``<tag>`` tokens and code-like ``[brackets]`` (0.5.5) are
    structure, not language: they pass through verbatim and never reach
    ``translate_func``.
    """
    parts = []
    for lead, core, separator in split_translation_units(text):
        if not core:
            parts.append(lead + separator)
            continue
        if _is_verbatim_core(core):
            parts.append(lead + core + separator)
            continue
        body, trailing_closers = _split_trailing_closers(core)
        leading_openers, body = _split_leading_openers(body)
        if not body:
            # A unit made only of quote/bracket remnants: keep it verbatim.
            parts.append(lead + core + separator)
            continue
        translated = translate_func(body)
        if isinstance(translated, str):
            translated = translated.strip()
        if validate:
            validate_unit_ending(body, translated)
        if trailing_closers:
            # The provider never saw the source closers: drop whatever it put
            # after the sentence's terminal punctuation (0.5.3 observed a
            # stray '"' after a space) and keep the source's own brackets.
            ending = terminal_punctuation(translated)
            if ending:
                translated = translated[:translated.rfind(ending)
                                        + len(ending)].rstrip()
        parts.append(lead + leading_openers + translated
                     + trailing_closers + separator)
    return "".join(parts)


# Terminal punctuation that must survive translation, and the closing
# quotes/brackets that may follow it without hiding it.
_UNIT_TERMINALS = set(".!?。！？…‥⋯")
_UNIT_CLOSERS = set('"\')]}〉》」』】〕›»”’）］｝')

# CJK kana/ideographs/hangul/fullwidth characters mark bracket content as
# natural language worth translating (0.5.5).
_CJKISH = re.compile(r"[\u2e80-\u9fff\uac00-\ud7af\uf900-\ufaff\uff00-\uffef]")
_TAG_RE = re.compile(_TAG)


def _is_verbatim_core(core):
    """True for markup cores that are structure and must not be translated.

    Complete ``<tag>`` tokens always pass through. ``[bracketed]`` tokens
    pass through when their content looks like a code or identifier (pure
    ASCII-ish, no spaces, no CJK: ``[SE-01]``, ``[1]``, ``[color=#ff0000]``);
    bracketed natural language (CJK or spaces) is translated normally.
    """
    if _TAG_RE.fullmatch(core):
        return True
    if core.startswith("[") and core.endswith("]") and len(core) >= 2:
        content = core[1:-1]
        return not (_CJKISH.search(content) or " " in content)
    return False

# Mirror table of opening quotes/brackets, used to decide whether a leading
# opener run is still matched inside its own request. ASCII and typographic
# quotes map onto themselves so pairs like "Hello," keep their opener.
_OPENER_TO_CLOSER = {
    "(": ")", "[": "]", "{": "}",
    "〈": "〉", "《": "》", "「": "」", "『": "』", "【": "】", "〔": "〕",
    "‹": "›", "«": "»", "“": "”", "‘": "’",
    "（": "）", "［": "］", "｛": "｝",
    '"': '"', "'": "'",
}


def _split_trailing_closers(core):
    """Split (body, closers) for a closing run at the very end of a core.

    The run is taken only when it is attached to a sentence end (terminal
    punctuation directly before it) — the trailing apostrophe in "don't" is
    not a bracket. A core made purely of closers yields an empty body.
    """
    end = len(core)
    while end > 0 and core[end - 1] in _UNIT_CLOSERS:
        end -= 1
    if end == 0:
        return "", core
    if core[end - 1] in _UNIT_TERMINALS:
        return core[:end], core[end:]
    return core, ""


def _split_leading_openers(body):
    """Split (openers, body) for an opening run at the very start of a body.

    The run travels outside the request only when its matching closer is not
    inside the same request (the opener would arrive unmatched and Google
    mangles unmatched brackets). '"Hello," he said.' keeps its opener because
    the matching closer is still inside.
    """
    start = 0
    while start < len(body) and body[start] in _OPENER_TO_CLOSER:
        start += 1
    if start == 0:
        return "", body
    run = body[:start]
    rest = body[start:]
    if any(_OPENER_TO_CLOSER[ch] in rest for ch in run):
        return "", body
    return run, rest


def terminal_punctuation(text):
    """Return the run of terminal punctuation at the very end of text.

    Returns '' when the text does not end with paragraph-end punctuation or
    an ellipsis. Closing quotes/brackets directly after the punctuation do
    not hide it: terminal_punctuation('말했다."') == '.'. Whitespace between
    them is skipped too, so Google's stray-quote response ('...이다. "')
    still counts as having an ending (0.5.4).
    """
    end = len(text)
    while end > 0 and (text[end - 1] in _UNIT_CLOSERS or text[end - 1].isspace()):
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


def convert_japanese_corner_brackets(text, source_language):
    """Replace Japanese single corner brackets with plain ``"`` (0.5.30).

    When the source language is explicitly ``ja`` (``JA``, ``ja-JP`` … also
    count; ``auto`` is left untouched because the language is not known
    yet), every 「 and 」 — and the half-width ｢ ｣ variant — becomes a plain
    ASCII double quote before the request. Google's engines have handled
    corner brackets badly ever since 0.5.4 documented the failure on the
    GTX endpoint: a trailing 」 came back as a separate segment holding a
    stray ``"``, a leading 「 was turned into ``"`` or truncated the
    response, and the Google Translate page shows the same instability —
    merged lines and dropped brackets that also destabilized the 0.5.29
    cell batches. Dialogue quoted in plain ``"`` translates cleanly and the
    quotes survive the response, so the conversion is applied at every
    provider's translate() entry, before batching and before the
    sentence-edge machinery. Double corner brackets (『』) are not touched,
    so nested quotations keep their level distinction.
    """
    if str(source_language or "").strip().lower().split("-")[0] != "ja":
        return text
    text = str(text)
    if not any(ch in text for ch in "「」｢｣"):
        return text
    return text.replace("「", '"').replace("」", '"') \
               .replace("｢", '"').replace("｣", '"')


# Whole-text truncation recovery shared by the classic Google web providers.
# This intentionally uses the same punctuation-run heuristic as Advanced.
_TERMINAL_RUN_RE = re.compile(r"[" + re.escape("".join(_UNIT_TERMINALS)) + r"]+")
_MAX_WHOLE_TEXT_RECOVERY_PASSES = 4

# 0.5.26: the terminal-run count below mistakes Google's ordinary punctuation
# normalization for truncation, so the recovery only runs for the observed
# failure mode — source text containing an ellipsis, CJK corner bracket,
# wave dash, or horizontal bar, translated into Korean.
_TRUNCATION_CHECK_CHARS = "…「」〜―『』"


def truncation_check_enabled(text, target_language):
    """True when the whole-text truncation check may run for this request.

    Relaxed in 0.5.26: the check applies only when the original text contains
    one of ``… 「 」 〜 ― 『 』`` and the target language is ``ko``
    (case-insensitive). Every other combination returns False, and the
    whole-text result is trusted as it came back.
    """
    if str(target_language or "").strip().lower() != "ko":
        return False
    return any(ch in text for ch in _TRUNCATION_CHECK_CHARS)


def _count_terminal_runs(text):
    return len(_TERMINAL_RUN_RE.findall(text))


def _source_after_terminal_runs(text, covered):
    matches = list(_TERMINAL_RUN_RE.finditer(text))
    if covered <= 0 or covered > len(matches):
        return text, ""
    end = matches[covered - 1].end()
    join_end = end
    while join_end < len(text) and text[join_end].isspace():
        join_end += 1
    return text[join_end:], text[end:join_end]


def translate_whole_with_recovery(text, request_whole, provider_name,
                                  target_language=None):
    """Translate a complete passage and retry any source tail omitted by Google.

    `request_whole` may perform transport-size chunking, but must not split
    ordinary sentences. Since 0.5.27, every request first compares the final
    sentence endings: a source whose last sentence ends with terminal
    punctuation must produce a translation that still ends with one (the
    kind may change, e.g. '。' -> '.'). A response that stopped mid-sentence
    lost its ending; it is re-requested whole once, and if the ending is
    still missing the request fails instead of silently writing an
    incomplete sentence. This ending check cannot see a response that ends
    cleanly after an earlier sentence (tail-drop), so the terminal-run count
    comparison and tail re-translation remain — behind the 0.5.26 gate
    (`truncation_check_enabled`: fragile characters in the source and a
    Korean target). Inside the gate the count heuristic can still mistake
    punctuation normalization for truncation; the bounded retry count limits
    duplicate-tail risk, and an unrecoverable short result is rejected.
    """
    if not isinstance(text, str):
        text = str(text)
    if not text:
        return ""
    if is_batch_source(text):
        # 0.5.29: a joined cell batch travels without the punctuation
        # machinery. The final-ending comparison and the terminal-run
        # recovery judge ONE passage's sentence structure; on a numbered
        # batch they cannot tell a merged line from a truncation, so a
        # perfectly complete reply gets re-requested and finally rejected —
        # and the whole batch fell back to per-cell requests. Structure
        # loss is instead caught by split_numbered_batch's strict
        # validation, which falls back to per-cell requests: the same
        # safety, without the false kills.
        return request_whole(text)
    trailing_closers = ""
    body, trailing_closers = _split_trailing_closers(text)
    leading_openers, body = _split_leading_openers(body)
    if not body.strip():
        return text

    result = request_whole(body)
    result = result.strip() if isinstance(result, str) else result

    # 0.5.27: final-ending comparison for every request, gate open or closed.
    # A mid-sentence cut loses the source's last sentence ending; one whole
    # re-request recovers a transient cut before anything else runs.
    if terminal_punctuation(body) and not terminal_punctuation(result):
        extra = request_whole(body)
        extra = extra.strip() if isinstance(extra, str) else extra
        if terminal_punctuation(extra):
            result = extra

    if not truncation_check_enabled(text, target_language):
        if terminal_punctuation(body) and not terminal_punctuation(result):
            raise TranslationError(
                "%s response lost the final sentence ending (truncated)."
                % provider_name)
        return leading_openers + result + trailing_closers
    expected = _count_terminal_runs(body)
    for _ in range(_MAX_WHOLE_TEXT_RECOVERY_PASSES):
        covered = _count_terminal_runs(result)
        if covered >= expected:
            break
        if covered == 0:
            # No completed sentence was returned. Re-request the whole source
            # and replace the incomplete attempt instead of appending a second
            # copy of the same passage.
            extra = request_whole(body)
            extra = extra.strip() if isinstance(extra, str) else extra
            if _count_terminal_runs(extra) == 0:
                result = extra
                break
            result = extra
            continue
        resume, joiner = _source_after_terminal_runs(body, covered)
        if not resume.strip():
            break
        extra = request_whole(resume)
        extra = extra.strip() if isinstance(extra, str) else extra
        before = covered
        result = result + joiner + extra
        if _count_terminal_runs(result) <= before:
            break

    actual = _count_terminal_runs(result)
    if actual < expected:
        raise TranslationError(
            "%s response is missing %d of %d sentence endings "
            "(truncated, unrecoverable)." %
            (provider_name, expected - actual, expected))
    if terminal_punctuation(body) and not terminal_punctuation(result):
        raise TranslationError(
            "%s response lost the final sentence ending (truncated)."
            % provider_name)
    return leading_openers + result + trailing_closers


# ---------------------------------------------------------------------------
# Cell-range batching (0.5.28, token markers in 0.5.29). Translating a Calc
# column cell by cell costs one provider request per cell. The cells are
# instead joined into one numbered list, translated in a single request
# through the provider's ordinary translate() path, and split back apart by
# their markers. The split is validated strictly, and any group whose
# markers did not survive (merged or renumbered lines, empty pieces) falls
# back to per-cell requests, so batching can only reduce the request count
# — never change what a correct result looks like.
# ---------------------------------------------------------------------------

_BATCH_MAX_CELLS = 50
_BATCH_MAX_CHARS = 4000

# Batch markers (0.5.29): a fixed-length token "<@0nn>" prefixes every cell
# line ("<@001> …\n<@002> …"). Unlike plain list numbering ("1.", "2."), the
# token is not sentence punctuation: Google does not treat it as list
# structure that a line merge can dissolve, it survives inline on one line,
# and it does not inflate the terminal-punctuation counts of the whole-text
# machinery. Full-width ＠ ＜ ＞ are normalized before scanning, while the
# pieces themselves are cut from the original string so their content keeps
# its original characters.
_BATCH_MARKER_RE = re.compile(r"<@0(\d{2})>")
_BATCH_WIDTH_MAP = {0xFF10 + index: str(index) for index in range(10)}
_BATCH_WIDTH_MAP[0xFF0E] = "."  # full-width full stop ．
_BATCH_WIDTH_MAP[0xFF1C] = "<"  # full-width less-than sign ＜
_BATCH_WIDTH_MAP[0xFF1E] = ">"  # full-width greater-than sign ＞
_BATCH_WIDTH_MAP[0xFF20] = "@"  # full-width commercial at ＠
_BATCH_WIDTH_MAP[0xFF25] = "E"  # full-width Latin capital letter E Ｅ
_BATCH_WIDTH_MAP[0xFF45] = "e"  # full-width Latin small letter e ｅ
for _hex_idx, _hex_ch in enumerate("ABCDEF"):
    _BATCH_WIDTH_MAP[0xFF21 + _hex_idx] = _hex_ch
    _BATCH_WIDTH_MAP[0xFF41 + _hex_idx] = _hex_ch.lower()

_BATCH_ESCAPE_RE = re.compile(r"<@E([0-9A-Fa-f]{3})>")
_LINEBREAK_RE = re.compile("\r\n|[\r\u2028\u2029\x0b\x0c\x85]")


def _to_hex3(num):
    if num < 0 or num > 0xFFF:
        raise ValueError("Escape sequence index out of 3-hex range: %d" % num)
    return "%03X" % num


def protect_backslash_escapes(text):
    """Convert literal ``\\n`` escapes to real linebreaks and other escapes to tokens.

    Using real linebreaks for ``\\n`` lets translation engines keep line/paragraph
    context naturally, while other backslash escapes use ``<@E001>``..``<@EFFF>``
    placeholders so they are not translated or stripped.
    """
    source = str(text)
    if "\\" not in source:
        return source, []

    tokens = []
    parts = []
    i = 0
    seq = 0
    while i < len(source):
        if source[i] == "\\":
            offset = i
            has_next = i + 1 < len(source)
            raw = source[i:i + 2] if has_next else "\\"
            if has_next:
                i += 1
            if raw == "\\n":
                tokens.append({
                    "token": None,
                    "raw": raw,
                    "offset": offset,
                    "kind": "newline",
                })
                parts.append("\n")
            else:
                seq += 1
                token = "<@E%s>" % _to_hex3(seq)
                tokens.append({
                    "token": token,
                    "raw": raw,
                    "offset": offset,
                    "kind": "token",
                })
                parts.append(token)
        else:
            parts.append(source[i])
        i += 1

    return "".join(parts), tokens


def restore_backslash_escapes(translated, tokens):
    """Restore ``<@E...`` tokens and convert every linebreak to literal ``\\n``.

    Linebreaks are converted from the translation alone: whatever linebreaks
    the engine returned (LF, CRLF, CR, U+2028/U+2029, ...) become the two
    characters ``\\n``, regardless of how many ``\\n`` the source had. Linebreak
    counts and positions are intentionally not synchronized with the source.
    Returns ``(restored_text, ok)``.
    """
    text = str(translated)
    token_entries = [t for t in (tokens or []) if t.get("kind") == "token"]

    normalized = text.translate(_BATCH_WIDTH_MAP)
    found = []
    for item in token_entries:
        token = item["token"]
        token_len = len(token)
        first = normalized.find(token)
        if first < 0:
            return text, False
        duplicate = normalized.find(token, first + token_len) >= 0
        if duplicate:
            return text, False
        found.append((first, token_len, item["raw"]))

    for i in range(1, len(found)):
        if found[i][0] <= found[i - 1][0]:
            return text, False

    output = text
    for start, length, raw in reversed(found):
        output = output[:start] + raw + output[start + length:]

    output = _LINEBREAK_RE.sub("\n", output).replace("\n", "\\n")
    return output, True


def plan_text_batches(texts, max_cells=_BATCH_MAX_CELLS,
                      max_chars=_BATCH_MAX_CHARS):
    """Group cell texts into as few translation requests as possible.

    Returns a list of index lists covering every text in order. A group
    holds at most `max_cells` texts and stays within `max_chars` characters
    of the joined numbered source, so a batch behaves like an ordinary
    whole-text request (below every provider's transport-size chunking). A
    single text longer than the budget forms its own group.
    """
    groups, current, current_chars = [], [], 0
    for index, text in enumerate(texts):
        raw_text = str(text)
        # Non-\n backslashes expand into 7-char "<@Ennn>" tokens; \n becomes '\n'.
        non_newline_escapes = raw_text.count("\\") - raw_text.count("\\n")
        cost = len(raw_text) + (max(0, non_newline_escapes) * 6) + 9
        if current and (len(current) >= max_cells
                        or current_chars + cost > max_chars):
            groups.append(current)
            current, current_chars = [], 0
        current.append(index)
        current_chars += cost
    if current:
        groups.append(current)
    return groups


def join_numbered_batch_with_escapes(texts):
    """Join cell texts as a ``<@0nn>`` numbered list with escape protection."""
    protected_lines = []
    per_cell_tokens = []
    for number, text in enumerate(texts, start=1):
        protected_text, tokens = protect_backslash_escapes(text)
        per_cell_tokens.append(tokens)
        protected_lines.append("<@%03d> %s" % (number, protected_text))
    return "\n".join(protected_lines), per_cell_tokens


def join_numbered_batch(texts):
    """Join cell texts as a numbered list, one cell per line.

    Every line starts with the fixed-length token ``<@0nn>`` (0.5.29).
    Google keeps such placeholder tokens verbatim — unlike plain ``1.``
    list numbering, which a line merge dissolves (the number simply
    disappears and the split can no longer be mapped back), and unlike
    sentence punctuation, which participates in the whole-text truncation
    heuristics.
    """
    joined, _ = join_numbered_batch_with_escapes(texts)
    return joined


def is_batch_source(text):
    """True when `text` looks like a joined cell batch (0.5.29).

    Two or more ``<@0nn>`` markers mean the text was assembled by
    `join_numbered_batch`; the whole-text request should then travel
    without the sentence-punctuation machinery (see
    `translate_whole_with_recovery`).
    """
    return len(_BATCH_MARKER_RE.findall(str(text))) >= 2


def split_numbered_batch_with_escapes(joined, count, per_cell_tokens=None):
    """Split a translated numbered list and restore protected escapes."""
    if count < 1:
        return []
    source = str(joined)
    normalized = source.translate(_BATCH_WIDTH_MAP)
    # start/end span the whole "<@0nn>" token (the captured group holds only
    # the two digits), so the preamble check and the piece boundaries see
    # the marker from its leading "<".
    markers = [(int(match.group(1)), match.start(), match.end())
               for match in _BATCH_MARKER_RE.finditer(normalized)]
    bounds = []
    position = 0
    for expected in range(1, count + 1):
        found = None
        for candidate in markers:
            if candidate[0] == expected and candidate[1] >= position:
                found = candidate
                break
        if found is None:
            return None
        if expected == 1 and normalized[:found[1]].strip():
            return None  # the provider added its own preamble before <@001>
        bounds.append(found)
        position = found[2]
    for marker in markers:
        if marker[1] >= position and marker[0] <= count + 1:
            # A repeated marker, or one section more than requested, sitting
            # after the last piece: the structure grew or duplicated a line,
            # so the reply cannot be trusted.
            return None
    pieces = []
    for index, (_number, start, end) in enumerate(bounds):
        piece_end = bounds[index + 1][1] if index + 1 < len(bounds) else len(source)
        piece = source[end:piece_end].strip()
        if not piece:
            return None
        if per_cell_tokens and index < len(per_cell_tokens):
            piece, ok = restore_backslash_escapes(piece, per_cell_tokens[index])
            if not ok:
                return None
        pieces.append(piece)
    return pieces


def split_numbered_batch(joined, count):
    """Split a translated numbered list back into `count` cell texts.

    The ``<@0nn>`` markers define the split, so each piece keeps its
    internal newlines, its own numbers, and every punctuation Google
    normalized. The scan is not line-anchored: merged output lines
    ("<@001> A <@002> B") still split correctly. Returns None when the
    structure does not spell 1..count — leading preamble, a missing marker,
    an empty piece, or a repeated/extra marker after the last piece — and
    the caller then retranslates the group cell by cell. Markers found
    inside a piece (start before the next consumed marker) are content and
    stay in the piece.
    """
    return split_numbered_batch_with_escapes(joined, count, per_cell_tokens=None)


def translate_batch_group(texts, translate):
    """Translate one planned group of cell texts with as few requests as possible.

    Returns one (result, error) tuple per input text: (translation, None) on
    success or (None, exception) on failure. A single text is sent as-is.
    Several texts travel as one ``<@0nn>``-marked list through `translate`;
    a reply whose markers did not survive is re-asked once, and if the
    structure still does not hold — or the joined request fails — the group
    falls back to ordinary per-cell translate() calls, so a broken batch
    costs extra requests but never produces wrong cell contents. Blank
    texts never trigger a request.
    """
    texts = [str(text) for text in texts]
    blank = ("", None)
    nonempty = [index for index, text in enumerate(texts) if text.strip()]
    if not nonempty:
        return [blank] * len(texts)

    def per_cell():
        results = [blank] * len(texts)
        for index in nonempty:
            try:
                protected, tokens = protect_backslash_escapes(texts[index])
                translated_cell = translate(protected)
                restored, ok = restore_backslash_escapes(translated_cell, tokens)
                if not ok:
                    raise TranslationError(
                        "translated cell lost backslash escape placeholders."
                    )
                results[index] = (restored, None)
            except Exception as exc:
                results[index] = (None, exc)
        return results

    if len(nonempty) == 1:
        return per_cell()
    joined, per_cell_tokens = join_numbered_batch_with_escapes(
        [texts[index] for index in nonempty]
    )
    pieces = None
    for _attempt in range(2):
        # One retry (0.5.29): a reply whose markers did not survive is
        # usually a transient page/endpoint hiccup or a single line merge,
        # and re-asking once is far cheaper than falling back to per-cell
        # requests for the whole group.
        try:
            translated = translate(joined)
        except Exception:
            continue
        pieces = split_numbered_batch_with_escapes(
            translated, len(nonempty), per_cell_tokens=per_cell_tokens
        )
        if pieces is not None:
            break
    if pieces is None:
        return per_cell()
    results = [blank] * len(texts)
    for position, index in enumerate(nonempty):
        results[index] = (pieces[position], None)
    return results
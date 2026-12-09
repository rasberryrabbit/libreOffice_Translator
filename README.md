# CalcTranslator / Text Translator (prototype 0.5.33)

LibreOffice extension prototype. Translates the selected text of any of the
four main LibreOffice modules:

- **Calc** — translates a selected **single column** and writes the
  translations to the adjacent column on the right. Source cells are never
  modified. While a **cell is being edited**, the text selected inside the
  cell editor is instead replaced with its translation (like Writer); the
  adjacent column is not checked or touched in that state.
- **Writer, Impress, Draw** — replaces the selected text (or the text of the
  selected shapes) with its translation, in place. Undo (Ctrl+Z) restores the
  original. Replacing rich text loses the formatting inside the selection.

Sentence-edge brackets (「…」, （…）, quotes) are preserved verbatim in the
translation output; the truncation judgment ignores them (0.5.4). Markup
tokens ([bracketed], <tags>) are translated as their own units; tags and
code-like brackets ([SE-01], [1]) pass through verbatim (0.5.5).

The menu name is **Text Translator** (ko: 텍스트 번역기); the package and
settings folder keep the historical `CalcTranslator` names. A user-defined
keyboard shortcut (Settings) works in every module.

## Requirements
- LibreOffice with its bundled Python scripting support.
- An API key only for the key-based providers: DeepL, Google Cloud Translation
  Basic (v2), or OpenAI API. `google_web` and `googletrans` need no key.
- Internet access from LibreOffice.

## Build
Run `python build_oxt.py` from this directory. It creates `CalcTranslator.oxt`.
The OXT is a ZIP-based LibreOffice extension package.

## Install
In LibreOffice: Tools > Extensions > Add, select `CalcTranslator.oxt`, then restart
LibreOffice. The menu entry is under Tools > Add-ons > Text Translator (menu placement
can vary by LibreOffice version).

IMPORTANT: The Addons.xcu script URLs refer to the exact package name
`CalcTranslator.oxt`. Install the extension using this exact filename. Do not rename
it to a versioned filename such as `CalcTranslator-0.5.0.oxt`, or LibreOffice may
raise `KeyError: CalcTranslator.oxt` when invoking the menu macros. The distributed
OXT is therefore intentionally named `CalcTranslator.oxt`.

## First use
1. Select the text to translate:
   - Calc: one or more cells in a single column (multiple rows are supported).
     While editing a cell, select part of the cell text instead — it is then
     translated and replaced in place.
   - Writer: any text selection. Impress / Draw: shapes or text selections.
2. Choose Tools > Add-ons > Text Translator > Translate selected text — or
   press the shortcut configured in Settings (default suggestion `Ctrl+Alt+T`).
3. The first run asks for provider, target language, API key, and shortcut.
4. Calc writes translations to the column immediately to the right (cell-range
   selection) or replaces the selected text inside the edited cell; the other
   modules replace the selection in place.

Use Tools > Add-ons > Text Translator > Settings to change provider, target
language, model, API key, or shortcut.

## Keyboard shortcut
Settings lets you **press the key combination directly**: the capture dialog
shows a live preview (`Ctrl+Alt+...` while modifiers are held) and records the
combination as soon as a non-modifier key is pressed — no typing required.
Press another combination to overwrite, **Clear** disables the shortcut, OK
saves it, Cancel keeps the old setting. If the capture dialog cannot be
created in an older LibreOffice build, Settings falls back to a plain text
prompt (`Ctrl+Alt+T`, `F9`, ...; blank disables).

The combination is registered both in the **global** accelerator
configuration and in the per-module accelerator tables of Calc, Writer,
Impress, and Draw (module tables take precedence in LibreOffice and are
dispatched more reliably). Plain typing keys are rejected: at least one
Ctrl/Alt modifier is required unless the key is a function key. Changing the
shortcut removes the previous binding from every table. Notes:
- Shortcuts can conflict with LibreOffice's own shortcuts; the
  extension binding wins for the registered combination.
- If the shortcut does not react immediately, restart LibreOffice once.
- The binding dispatches the same script URL as the menu entry
  (`vnd.sun.star.script:CalcTranslator.oxt|...$translate_selected?...`).

## Providers
- DeepL: API key; use the Free endpoint automatically when the key ends in `:fx`.
- Google Cloud (`google`): Google Cloud Translation Basic v2 API key.
- Google web (`google_web`): no API key; uses the undocumented public web endpoint with UTF-8 POST.
- Googletrans-compatible (`googletrans`): no API key; uses the GTX Ajax GET request style documented by ssut/py-googletrans (the source text is URL-encoded in the GET query). Implemented with Python standard library only, so LibreOffice does not need httpx or an external pip install.
  It can change, throttle, or block automated requests and is not suitable for
  high-volume or business-critical use. For dependable use, choose Google Cloud instead.
- OpenAI: API key and a model name (default `gpt-6.2-astra`); uses the Responses API.

Provider endpoints and payloads are implemented directly with Python's standard
`urllib` library; no third-party Python package is required.

### Sentence splitting and ending validation (Google web providers only)
Only the two no-key Google web providers (`google_web` and `googletrans`)
translate **sentence by sentence**: the text is split at ellipsis and
paragraph-end characters, each sentence is sent as its own request, and the
translated sentences are rejoined with the original whitespace. Every
translated sentence must still end with terminal punctuation (`. ! ? 。 ！ ？ …
‥ ⋯`, optionally followed by closing quotes/brackets); when the ending is
missing — the visible symptom of Google truncating the response — the
sentence raises a `TranslationError`, the row/item is reported as failed, and
nothing is written for it. The punctuation kind may change (`。` -> `.`);
only a completely missing ending is an error. Sentences without terminal
punctuation cannot be checked and always pass.

The key-based API providers (DeepL, Google Cloud, OpenAI) are unaffected:
they receive the full text as exactly one request, without splitting or
ending validation. This scope is verified by `tests/test_sentence_units.py`
and `tests/test_translator.py`.

## Safety and limitations in this prototype
- Calc: only a single-column selection is accepted. This avoids ambiguous
  output placement. Only text cells are translated; empty, numeric, formula,
  and date cells are skipped. An occupied destination cell is never
  overwritten (the row is skipped). While a cell is being edited, the
  selected text inside the cell editor is replaced in place (Ctrl+Z, while
  still editing, restores it).
- Writer / Impress / Draw: the selection is replaced in place, so the source
  text is modified (Ctrl+Z restores it). Per-portion formatting inside a
  replaced selection or shape is lost.
- Translation calls are sequential. For the Google web providers one request
  is made per sentence (by design, see above); for the API providers one
  request per non-empty cell / selection.
- API keys are stored in a user-profile JSON file. On POSIX systems the file is chmod 600.
  On Windows, protection relies on the current user's profile ACL. For stronger secret
  storage, integrate Windows Credential Manager / OS keychain in a later version.
- No live LibreOffice integration test has been run in this build environment;
  the Writer/Impress/Draw selection handling, the Calc cell-edit branch, and
  the accelerator registration follow standard UNO APIs but have not been
  exercised here. Test with a copy of a document first.

## Google Browser Advanced (Chrome)

Requires the companion Chrome extension. No Native Messaging Host, separate EXE, PyInstaller build, or registry registration is needed. CalcTranslator itself opens a WebSocket listener on `127.0.0.1:43127`; the extension reconnects and relays requests to the Google Translate page. The server accepts any syntactically valid `chrome-extension://` Origin rather than pinning one extension ID, while still requiring the shared bridge token after the WebSocket handshake. Missing Origins and ordinary website Origins are rejected. This avoids breaking the bridge when the extension is repackaged with a new ID; it does not make the shared token a substitute for OS-level isolation. See `browser-extension/README.md` for installation. Chrome must be running while translating. This provider automates the Google Translate website and does not guarantee that Google uses a particular internal model.

## Configuration file
The extension creates `CalcTranslator/settings.json` under LibreOffice's user profile.
Example:
```json
{
  "provider": "google_web",
  "target_language": "KO",
  "source_language": "",
  "api_key": "",
  "openai_model": "gpt-6.2-astra",
  "shortcut": "Ctrl+Alt+T"
}
```

## Project layout
- `extension/`: OXT contents and UNO macro entry points
- `translator/`: provider abstraction and HTTP implementations
- `tests/`: provider-independent unit tests
- `build_oxt.py`: reproducible OXT packager

The provider modules are also copied into the extension's `Scripts/python` folder
at build time so the installed macro can import them.


## LibreOffice compatibility metadata (0.2.1)
The package does not declare an artificial minimum LibreOffice version. Actual compatibility still depends on the UNO/Python APIs available in the installed LibreOffice build.


## Menu registration fix (0.2.3)
The menu is registered as a top-level **Calc Translator** menu in the Calc menu bar.
It contains "Translate selected cells" and "Settings". The Addons.xcu uses the
standard `Submenu` container, and the manifest registers the Python script directory
as `application/vnd.sun.star.framework-script`. The installed package filename must
remain exactly `CalcTranslator.oxt`, because the script URI refers to that name.


## Runtime fix (0.2.5)
The macro no longer assumes `__file__` exists. It locates its bundled `Scripts/python`
directory from Python's import path, which is compatible with LibreOffice's exec-based
script provider.


## Sheet-selection fix (0.2.6)

The macro now resolves the target sheet from the selected range's `Sheet`
index (`addr.Sheet`) rather than relying on the currently active sheet. The
destination collision message reports the absolute cell address for diagnosis.


## 0.3.1 diagnostic build

If a visually blank destination cell is reported as non-empty, this build shows the selected source range, destination cell address, UNO cell type, formula, string, numeric value, and error code. No destination cells are modified when this check fails.


## 0.3.2 Google Web request transport

- Google Web now sends `client`, `sl`, `tl`, `dt`, and `q` as a UTF-8 form-encoded HTTP POST body. The source text is no longer placed in the URL.
- Existing chunking and translation-response parsing are retained. The splitter is tested to preserve every source character.
- This changes only the `google_web` provider; Google Cloud, DeepL, and OpenAI request implementations are unchanged.
- Automated tests use a mocked HTTP response. A live Google endpoint request and LibreOffice 26.2.7.3 integration test have not been run in this build environment. The unofficial endpoint may reject or change its POST behavior.


## 0.3.3 Googletrans-compatible provider and Japanese ellipsis handling

- Added a separate `googletrans` provider based on the GTX Ajax request style used by ssut/py-googletrans. It is a small synchronous compatibility adapter, not the upstream package itself; no third-party dependency is required.
- `google_web` remains the POST-based provider from 0.3.2. The new `googletrans` provider uses GET with the same GTX endpoint and query parameter layout as py-googletrans.
- Long-text chunking now treats the Japanese double ellipsis `……` as a preferred boundary and avoids splitting between its two U+2026 characters.
- The original text is never normalized or stripped.


## 0.3.4 package URI fix

- The extension script URI refers to `CalcTranslator.oxt`; the distributable package filename is now exactly `CalcTranslator.oxt`.
- Do not rename the OXT to a versioned filename. This avoids a package-name mismatch in LibreOffice's Python script provider (`KeyError: CalcTranslator.oxt`).
- No translation provider behavior was changed in this release.


## 0.3.5 provider drop-down
- Replaced free-text provider entry with a native UNO drop-down list.
- Preserves the previously selected provider and existing provider identifiers in settings.json.
- Provider-specific API-key and model prompts remain unchanged.



## 0.3.9 Japanese ellipsis-only handling

- Japanese ellipsis U+2026 characters are preserved one-for-one; consecutive characters are never collapsed.
- ASCII periods, including `...`, are not converted or otherwise modified.
- Removed the ellipsis conversion setting because the request text is now passed through unchanged for these characters.


## 0.4.0 sentence-by-sentence translation (ellipsis / paragraph-end fix)

- Cell text is now split into sentence units before translation, each unit is
  translated as its own request, and the translated sentences are rejoined and
  written into the destination cell as one string. A unit boundary is placed at:
  - paragraph-end punctuation `.` `!` `?` `。` `！` `？` (ASCII ends require
    following whitespace, so `3.14`, `example.com/a.b`, and similar stay whole),
  - ellipsis runs `…` `‥` `⋯` and ASCII `...`, with or without following
    whitespace — this is the point where Google's response used to be cut off,
  - closing quotes/brackets immediately after those characters
    (`」` `』` `）` `"` `'` `)` … stay attached to their sentence),
  - bare newlines, which are paragraph boundaries inside a cell.
- Why: when a whole multi-sentence cell was sent as one request, the Google
  endpoints occasionally stopped the response at an ellipsis or paragraph-end
  character and silently dropped the rest of the cell. The 0.3.9 attempt to
  preserve U+2026 unchanged had no effect because the request itself did not
  change. Translating each sentence separately bounds any such loss to a single
  sentence, and the rejoin keeps the cell's original spacing and line breaks.
- The separators (spaces, line breaks) are kept exactly as in the source cell;
  only the sentence bodies are sent for translation.
- Applies to every provider (DeepL, Google Cloud, Google web, googletrans,
  OpenAI). One request is now made per sentence, so request counts per cell
  increase accordingly.
- Known limitation: abbreviations whose period is followed by whitespace
  (for example `Mr. Kim`) are split into two requests and translated
  separately.
- Removed the no-op `_prepare_translation_text` helper from the macro; the
  0.3.9 U+2026 pass-through behavior is unchanged and is covered by
  `tests/test_ellipsis.py`.
- New unit tests: `tests/test_sentence_units.py` (splitting invariant
  `"".join(lead + core + sep) == text`, no-space Japanese/Korean splitting,
  decimal/URL protection, rejoin layout preservation).


## 0.5.0 Google-only scope, ending validation, all modules, shortcut

- **Sentence splitting scope corrected (0.4.0 regression):** in 0.4.0 the
  split-per-sentence flow sat in the macro and therefore wrapped every
  provider, including DeepL, Google Cloud, and OpenAI. Since 0.5.0 the
  splitting, rejoining, and ending validation live inside the two Google web
  providers (`google_web`, `googletrans`) only. The key-based API providers
  receive the full text as exactly one request again. Verified by
  `tests/test_translator.py::ApiProvidersStaySingleRequestTests` (DeepL,
  Google Cloud, and OpenAI are asserted to send the full text in a single
  request) and the per-sentence request tests for both Google providers.
- **Ending punctuation validation:** every translated sentence of the Google
  web providers must keep its terminal punctuation. A sentence whose ending
  disappeared — the symptom of Google truncating the response — raises
  `TranslationError`; the row/item is reported as failed in the summary and
  nothing is written for it. Punctuation kind may change (`。` -> `.`); only
  a missing ending is an error. Implemented in
  `translator.text_utils.validate_unit_ending` / `terminal_punctuation`.
- **All LibreOffice modules:** the menu (now **Text Translator**) is
  registered without a module context and appears in Calc, Writer, Impress,
  and Draw. The `translate_selected` macro dispatches on the document type:
  Calc keeps the single-column flow (translation written to the adjacent
  column); Writer, Impress, and Draw replace the selected text or shape text
  in place (Undo restores it). Unsupported document types show an error.
- **Configurable shortcut:** Settings asks for a key combination
  (`Ctrl+Alt+T`, `F9`, ...; blank disables). It is registered via
  `com.sun.star.ui.GlobalAcceleratorConfiguration` and dispatches the same
  script URL as the menu entry, so it works in every module. Plain typing
  keys are rejected (a Ctrl/Alt modifier is required unless the key is a
  function key); changing the shortcut removes the previous binding; the
  binding is stored in settings.json as `"shortcut"`.
- `config/settings.example.json` updated (adds `"shortcut"`, adds
  `googletrans` to the example provider list).


## 0.5.1 Writer in-place fix, press-to-capture shortcut

- **Writer "no reaction" fix (in-place translation):** the Writer /
  Impress / Draw handler now tries selection sources in order —
  controller selection, document selection, view cursor — and reports a
  diagnostic message (document type and a hint) instead of failing silently
  when nothing translatable is found. Replacement uses `setString` and falls
  back to `insertString(..., absorb=True)` for objects that reject
  `setString`. Every run now ends with a summary dialog (Translated / Skipped
  / Failed), so a silent no-op is no longer possible.
- **Message boxes cannot fail silently anymore:** the parent window is
  resolved through a fallback chain (current frame -> active frame ->
  component window -> no parent), so an unusual dispatch context no longer
  suppresses all feedback.
- **Press-to-capture shortcut dialog:** Settings no longer asks you to type
  the combination. The capture dialog records the pressed keys (modifier-only
  presses show a live `Ctrl+Alt+...` preview), **Clear** disables the
  shortcut, OK saves, Cancel keeps the old one. A plain text prompt remains
  as fallback for older builds.
- **Shortcut registration hardened:** the combination is now registered in
  the global accelerator configuration AND in the per-module accelerator
  tables of Calc, Writer, Impress, and Draw (module tables take precedence
  and are dispatched more reliably than the global table alone). Changing or
  clearing the shortcut removes the old binding from every table.
- New `translator/shortcut_keys.py` module (pure Python, no UNO dependency)
  holds the shortcut grammar — parsing, formatting, and the key table — and
  is covered by `tests/test_shortcut_keys.py` (round-trip over the whole
  key table, modifier rules, resolver fallback).


## 0.5.2 Calc: translate selected text inside an edited cell

- **Cell-edit mode detection:** the Calc entry point now distinguishes the
  two selection kinds. A selection with a range address (one or more cells,
  not editing) keeps the 0.5.0 behavior — translations into the adjacent
  column on the right. A selection *without* a range address means the cell
  editor is active and the selection is the marked text inside it (or a
  non-cell object such as a shape); that selection is translated and
  replaced **in place** via the same handler used for Writer, Impress, and
  Draw, including the setString → insertString fallback and the summary
  dialog.
- The "no translatable selection" diagnostic now mentions the Calc cell-edit
  case explicitly.
- Note on the shortcut while editing a cell: in some LibreOffice versions the
  key dispatch during in-cell editing is handled by the edit engine, so the
  configured shortcut may not fire there; if so, use the menu entry
  (Tools > Add-ons > Text Translator > Translate selected text), which works
  during cell editing.


## 0.5.3 Calc cell-edit routing fixed (adjacent column no longer checked)

- **Why 0.5.2 failed:** 0.5.2 guessed the edit state from the selection
  object (text range without a range address). Verified against the
  LibreOffice core sources, `ScTabViewObj::getSelection()` has **no cell-edit
  branch at all** — during in-cell editing it still reports the edited cell
  (a SheetCell object with a range address), so 0.5.2 ran the adjacent-column
  flow and reported the occupied right cell. The UNO selection can never
  deliver the text marked inside the cell editor.
- **Correct mechanism (source-verified):** the view controller implements
  `XTransferableSupplier`. `getTransferable()` during cell editing returns
  the edit view's transferable, whose text is **exactly the selected portion
  of the live cell text**; a normal cell copy always carries an
  `embed-source` flavor (ScTransferObj adds it unconditionally) while the
  editor's transferable is text-only. The extension uses that flavor as the
  decisive edit-state signal, reads the selected text, translates it, and
  calls `insertTransferable()` with a minimal text transferable — which
  during cell editing **replaces the editor's selection** (EditView deletes
  the selection first, inside an undo group, so Ctrl+Z restores the
  original). The adjacent column is never checked in this state.
- In normal selection mode the behavior is unchanged (translations into the
  adjacent column on the right, occupied destinations skipped). Selected
  shapes are still translated in place.
- If the cell editor is active but no text is selected inside it, a message
  says so instead of touching any cell.
- New `translator/selection_kind.py` (pure Python, unit-tested in
  `tests/test_selection_kind.py`) holds the routing rules: the
  embed-source/text-only probe decision and the shape-selection test.


## 0.5.4 Japanese closing bracket (」) no longer lost in translation

- **Reported case:** translating 「私は黒が似合う、…力を失うだろう。」 lost the
  final 」. Live probing of the Google web endpoint showed why: with a
  trailing unmatched 」 in the request, Google returns the bracket as a
  separate segment "translated" into a stray ASCII '"' (e.g. `…이다. "`), so
  the 」 disappeared — and because `terminal_punctuation` stopped at the
  space before the stray quote, the 0.5.0 truncation judgment could also
  flag the (complete) sentence as truncated. A leading unmatched 「 behaves
  just as badly: it is sometimes turned into '"' and sometimes truncates the
  whole response.
- **Fix (sentence-unit level, both Google web providers):** quote/bracket
  runs at the edges of a sentence unit never enter the request. A trailing
  closing run is stripped when it is attached to a sentence end; a leading
  opening run is stripped only while its matching closer is not inside the
  same request (so `"Hello," he said.` keeps its paired quote and nothing is
  duplicated). After translation the source's own brackets are re-attached
  verbatim and anything the provider invented after the terminal punctuation
  is dropped. Brackets therefore stay outside the truncation judgment, as
  requested.
- `terminal_punctuation` now skips whitespace and closers while walking
  backwards, so a `...이다. "` style response is correctly recognized as
  having an ending.
- Verified live end to end: the reported sentence is sent as four clean
  bracket-free requests, and the reassembled result starts with 「 and ends
  with 」. New regression tests in `tests/test_sentence_units.py`
  (`BracketEdgePreservationTests`); request-shape assertions updated in the
  googletrans provider tests.



## 0.5.5 Markup-heavy text no longer loses everything after the first [bracket]

- **Reported case:** translating
  `[プレイヤーは真の名を知っている]<StartAction>[アリベスに真の名で命令する]</Start>「双子の魂のヴァールダリア……」`
  produced only `[플레이어는 진정한 이름을 알고 있습니다.` — the tail vanished
  and no error appeared. Live probing showed the cause: when one request
  mixes several ``[bracketed]`` tokens and ``<tags>`` with running text,
  Google degrades the response — a single segment whose translation covers
  only the first bracket section while the segment's ``orig`` field still
  holds the whole request. Nothing after the first ``]`` survives, and the
  0.5.0 ending judgment cannot see the loss (the degraded translation still
  ends with a period).
- **Fix (both Google web providers):** complete markup tokens are extracted
  as their own units in `translator.text_utils.split_translation_units`.
  Sent on their own, each token is answered completely (verified live).
  - ``<tag>`` tokens (``<StartAction>``, ``</Start>``, …) and code-like
    ``[brackets]`` (pure ASCII, no spaces, no CJK: ``[SE-01]``, ``[1]``,
    ``[color=#ff0000]``) are structure, not language: they pass through
    verbatim without any request.
  - Bracketed natural language (CJK content or spaces) is translated with
    its brackets; Google keeps the brackets for a token sent on its own.
  - ``_extract_translation`` keeps a segment's original text when Google
    answers it with no translation (``None``) instead of dropping it.
- Note: the response marker seen in the degraded probe response is present
  in normal responses too, so it is not usable as a truncation signal.
- Live end-to-end: the reported text is sent as three requests (two bracket
  tokens, one quoted sentence; tags and 」 pass through) and reassembles to
  ``[플레이어는 진정한 이름을 알고 있음]<StartAction>[알리베스에게 진정한
  이름으로 명령한다]</Start>「쌍둥이의 영혼의 발달리아…」``. New tests in
  `tests/test_sentence_units.py` (`MarkupTokenTests`,
  `ExtractTranslationFallbackTests`).


## 0.5.6 Optional provider: Google Web Advanced (Gemini) model

- **Question:** the translate.google.com UI offers a text translation model
  selector — "고급 — 정확도가 개선된 Gemini 기반 번역" (Advanced, Gemini-based)
  vs "기본" (Classic) — for some language pairs. Can the extension use it?
- **Investigation (all verified live in 0.5.6):** the web UI sends text
  translation through the batchexecute RPC `MkEWBc`
  (`/DataService.GetTranslation`) with the sixth argument selecting the
  model: `1` = Advanced, `2` = Classic
  (`[["text","sl","tl",1,null,<model>],[]]`; captured from the browser — the
  UI defaults to Advanced where offered). The initial implementation sent
  requests without browser session values; version 0.5.13 now fetches current
  `f.sid`, `bl`, and `at` values dynamically to better match the UI request.
  No API key is required, and `sl=auto` is accepted.
- **Caveat:** whether Google actually serves the Gemini model for a bare,
  session-less request is decided server-side. In our test environment both
  model flags returned byte-identical classic-model output (and flagged
  clients may get the source echoed back), so the flag is sent but the
  model is not guaranteed — on the user's own connection it may well work;
  if Google serves the classic model the output is simply unchanged.
- **New provider:** `Google Web Advanced (Gemini)` in the settings drop-down
  (`translator.google_advanced.GoogleAdvancedTranslator`), reusing the gtx
  provider's sentence-unit, markup-token, and ending-validation logic
  unchanged, parsing the batchexecute response, and raising a
  TranslationError on the observed echo degradation (source returned
  unchanged). New tests in `tests/test_google_advanced_provider.py`; live
  E2E passed (sentences, auto-detect, and the 0.5.5 markup sentence).

## 0.5.7 Fix: Google Web Advanced (Gemini) was rejected at runtime

- 0.5.6 wired the new provider into the settings dialog but missed the
  runtime whitelist in `_ensure_translator()`: `google_advanced` was not in
  `supported_providers` nor in the keyless-provider tuples, so selecting it
  triggered "Translator settings are incomplete" and re-opened Settings.
  All three enumerations now include `google_advanced`; verified offline
  (gate passes, factory returns GoogleAdvancedTranslator) and the full test
  suite still passes.

## 0.5.8 Cancellable progress dialog and a responsive main thread

- The progress dialog gained a Cancel button and the window can now be
  closed: pressing Cancel or closing the dialog stops the run at the next
  cell/item boundary, already-completed results are still written, and the
  summary reports "Cancelled: k of n ...".
- The application no longer freezes during bulk translation: the network
  requests run in a worker thread (`translator/job_runner.py`, pure Python)
  while the main thread pumps the AWT event queue
  (`XToolkitExperimental.processEvents()`, LibreOffice 25.2-verified, with a
  `reschedule()` fallback) and applies results to the document. All UNO
  access stays on the main thread; the worker reads only plain text.
- Both bulk paths use the runner: Calc range translation (pre-scans skips
  on the main thread first, then translates) and Writer/Impress/Draw
  in-place translation. The single in-cell-edit translation keeps its
  synchronous flow.
- New tests in `tests/test_job_runner.py` (order, per-item failures,
  mid-run cancellation keeps completed results, pump responsiveness);
  the full suite passes.

## 0.5.9 Default target language follows the user's system language

- The target-language field in Settings is no longer pre-filled with a hard
  coded "KO". `_default_target_language()` detects the user's language:
  LibreOffice's locale setting first, then its UI language
  (org.openoffice.Setup/L10N), then the process environment
  (LC_ALL / LC_MESSAGES / LANG), and falls back to "KO" only when nothing
  is detectable. Parsing lives in the new pure module
  `translator/system_locale.py` (parse_language / preferred_language).
- Saved settings always win over the detected default; at runtime an empty
  target_language is also filled with the detected default before building
  the provider (`_ensure_translator`).
- New tests in `tests/test_system_locale.py`; the full suite passes.

## 0.5.10 Menu labels follow the LibreOffice UI language reliably

- The Addons.xcu menu labels (Text Translator / Translate selected text /
  Settings) carry explicit `xml:lang` variants for en-US, ko-KR and ko.
  LibreOffice resolves localized Addons values against the office UI
  language (verified on LibreOffice 25.2: the locale setting does not
  influence resolution, exact tag matching does); the previous file only
  had a country-less `ko` variant, which a ko-KR UI has to reach through
  language-level fallback. With the explicit ko-KR entries a Korean UI
  shows the Korean labels ("텍스트 번역기") through the primary exact-match
  path, and every other UI language falls back to the English labels.
- Verified by registering the configuration into a fresh profile and
  dumping the resolved menu titles via the configuration API (en-US ->
  English; the same exact-match mechanism covers ko-KR).

## 0.5.11 Google Advanced (Gemini) translates the whole text at once

- GoogleAdvancedTranslator no longer inherits the sentence-unit pipeline
  from GoogleWebTranslator. The sentence-by-sentence splitting with
  ending-punctuation validation (0.5.0) protects against the classic model
  truncating responses after an ellipsis; the Gemini-based Advanced model
  translates with full context, so the entire source text is now sent
  as-is in a single request instead of being cut into sentence units.
- MAX_CHUNK_CHARS is raised to 5000 (the translate.google.com input cap):
  everything up to the cap is one request. Only longer sources are still
  split at paragraph/sentence/space boundaries, because the endpoint
  itself cannot accept more — that is transport chunking, not sentence
  units, and the pieces are joined back verbatim.
- The echo-degradation guard (CJK source echoed back untranslated) is
  unchanged and still raises per request.
- google_web and googletrans were also changed to send full text (0.5.15).
- Tests updated: whole-text single request, a 1600-char source above the
  web provider's 1200-char limit still one request, and above-cap
  chunking into two requests.

## 0.5.12 Advanced (Gemini): truncated whole-text responses are recovered

- Reported with a real cell: a three-sentence Japanese request came back
  with only the first sentence ("남자들이...하더라."). Live diagnosis found
  two failure modes on the batchexecute endpoint: whole-text requests are
  answered as per-sentence segments in [5] (the old parser read [5][0][0]
  only and silently dropped the rest), and some responses genuinely stop
  after the first sentence with a single segment.
- _extract_translation now joins every segment of [5] (a piece without a
  translation keeps the original text), mirroring the web provider.
- translate() counts terminal-punctuation runs in the source and the
  response; when the response has fewer, the original text after the last
  covered sentence end is translated as one more whole-text request and
  appended — with the source's own separator whitespace — up to four
  passes. Output that still lacks sentence endings raises
  TranslationError instead of silently writing truncated text.
- Edge quote/bracket runs (「 … 」) stay out of the request and are
  re-attached verbatim again (0.5.4 behavior, now at the text level):
  Google turned the leading 「 into a stray '"' on the whole-text path.
- Accepted trade-off: if the server translated everything but dropped one
  terminal mark, the recovery would re-translate the tail sentence and
  duplicate it. Google keeps terminal punctuation reliably and a truncated
  response is the far more common failure, so a shortfall is treated as
  truncation.
- Live verification with the reported sentence: one request, three [5]
  segments joined, result carries all three sentence endings and the
  original 「」.



## 0.5.13 Google Advanced: dynamic Translate web session

- Google Advanced now loads the Google Translate page before its first RPC and extracts the current `f.sid`, `bl`, and `at` values from `WIZ_global_data`. These values are not hard-coded or copied from a HAR.
- The `MkEWBc` request now includes the session query parameters, a per-request `_reqid`, and the `at` form field observed in the supplied browser HAR.
- Cookies set while loading the Translate page are retained for subsequent RPC requests. Session data is cached only for the lifetime of the translator instance.
- The Advanced model argument (`1`), full-text request behavior, response parser, and truncation recovery remain unchanged.
- This improves parity with the captured web UI request; it does not guarantee that Google will route the request to Gemini/Advanced on its servers.


## 0.5.14 Google Advanced: tolerate pages without the optional `at` token

- `f.sid` and `bl` remain required session values.
- `at` (`SNlM0e`) is extracted when present, including escaped script forms.
- Some Google Translate page variants expose the session identifiers without
  `SNlM0e`; in that case the provider now attempts the `MkEWBc` request without
  the optional `at` form field instead of failing before sending any request.
- If Google rejects a token-less request, the resulting HTTP/RPC error is shown.
  This fallback does not guarantee that Google will accept requests without `at`.


## 0.5.16 Google Web / Googletrans: recover truncated whole-text responses

- Both classic Google web providers now use the same bounded truncation-recovery
  strategy as Google Advanced while retaining whole-text requests.
- The source and translated output are compared by terminal-punctuation runs.
  If Google returns fewer sentence endings, the untranslated source tail is
  requested again as one passage and appended, preserving source whitespace.
- If no complete sentence ending is returned, the whole passage is retried
  and the incomplete first attempt is replaced rather than duplicated.
- Recovery is limited to four passes. If the result remains incomplete, a
  `TranslationError` is raised instead of writing a silently truncated result.
- Inputs above the 5000-character transport limit continue to be split only
  for transport; ordinary sentence boundaries do not cause separate requests.
- Edge quotation/bracket runs are kept out of the request and restored from
  the source, matching the Advanced provider behavior.
- This heuristic assumes sentence-ending punctuation is preserved. If a complete
  translation changes or omits punctuation, it can trigger a redundant retry;
  this is preferable to silently accepting a likely truncated result.


## Google Browser Advanced (Chrome) companion

Version 0.5.22 uses a Chrome Manifest V3 extension and a direct loopback WebSocket bridge with a quiet HTTP health probe. No Native Messaging host or separate executable is required; see `browser-extension/README.md`.


## 0.5.20 direct Chrome WebSocket bridge

- Removed the Chrome Native Messaging Host and its executable/registry installation steps.
- CalcTranslator now hosts a short-lived loopback WebSocket endpoint for each translation request.
- The Chrome 120+ Manifest V3 extension reconnects to `ws://127.0.0.1:43127/`, sends a 20-second keepalive, authenticates with the extension Origin and bridge token, and relays requests to Google Translate.
- Added a Chrome alarm to wake a dormant extension service worker while CalcTranslator waits for a connection.
- The listener binds only to loopback; no LAN listener or external server is opened.
- Automated tests cover WebSocket framing, handshake validation, and request/response behavior. Live Chrome/LibreOffice integration still requires testing on Windows.

## 0.5.20 변경 사항
- Google Browser Advanced 결과에 포함된 줄바꿈/문단 구분자를 공백으로 정규화하여 Calc 셀 하나에 한 줄로 저장합니다.
- 브라우저 DOM 추출 단계와 Python 수신 단계에서 이중으로 정규화합니다.
- Chrome Bridge 버전: 0.3.1.


## 0.5.22 Chrome bridge connection refinement

- The temporary loopback listener now answers `GET /health` for the exact companion extension Origin while continuing to wait for the WebSocket upgrade.
- Chrome Bridge 0.3.2 probes this endpoint before opening a WebSocket, avoiding expected `ERR_CONNECTION_REFUSED` errors while CalcTranslator is idle.
- Health checks do not consume the WebSocket request slot; the listener continues waiting until the original connection timeout.
- The WebSocket Origin and shared-token authentication remain in place.
- The translation request/response format, Google Translate tab automation, and one-line result normalization are unchanged.
- Automated tests cover health endpoint origin validation and the existing WebSocket round trip. Live Chrome/LibreOffice integration must still be tested on Windows.


## 0.5.24
- Removed the retired **Google Web Advanced (Gemini)** provider from the settings and runtime factory. The classic **Google Web (POST)** and **Google Browser Advanced (Chrome)** providers remain available.
- Fixed stale-result reuse in Google Browser Advanced: the content script now clears and waits for the previous translation output to disappear before submitting the next cell, then waits for a stable fresh result. Duplicate identical DOM output nodes are collapsed.


## 0.5.25
- Google Browser Advanced now keeps working when the Google Translate tab is an inactive background tab. The content script waits on DOM mutations (MutationObserver) instead of sleep-polling, which Chrome throttles to about once per second in hidden tabs and to once per minute after five minutes hidden. Timers remain only for debounce windows and deadlines.
- The Chrome bridge recovers a Google Translate tab discarded by Memory Saver by reloading it instead of timing out on every cell, and injects the content script into tabs that were opened before the extension was enabled (new `scripting` permission plus an idempotent script guard), closing the "receiving end does not exist" failure path.
- Google Browser Advanced splits cell text that exceeds the Google Translate web UI input limit (~5000 characters) at paragraph/sentence/space boundaries, translates each chunk through the bridge, and rejoins the results.
- Chrome Bridge extension bumped to 0.3.5 (manifest version).


## 0.5.26
- Relaxed the sentence-truncation check of the two Google web providers (Google Web POST and Googletrans GTX): the terminal-punctuation count comparison and the re-translation of the omitted tail now run only when the original cell text contains one of `…` `「` `」` `〜` `―` `『` `』` AND the target language is Korean. Every other combination trusts Google's first response, so ordinary punctuation normalization (。→ '.', merged sentences, dropped quotes) no longer triggers spurious tail retries, duplicate text, or "truncated, unrecoverable" errors. The Google Browser Advanced bridge has no such check and is unchanged.


## 0.5.27
- Added a final-ending comparison to the Google web providers' whole-text translation. It runs for every request, with or without the 0.5.26 gate: when the source's last sentence ends with terminal punctuation, the translation must still end with some terminal punctuation (the kind may change, e.g. '。' → '.'). A response that stopped mid-sentence lost its ending and is re-requested whole once; if the ending is still missing, the request fails with an error instead of silently writing incomplete text. This complements rather than replaces the gated terminal-run count recovery — only the count comparison can detect tail-drop truncation, where the response ends cleanly after an earlier sentence (the reported Japanese multi-sentence case), so that check stays behind the 0.5.26 fragile-character + Korean gate.
- Chrome Bridge extension bumped to 0.3.6: every translate message now raises the Google Translate page before the request runs — the tab becomes the active tab of its browser window and the window is focused, so the page is visible even when Chrome sits behind LibreOffice or is minimized.


## 0.5.28
- Multi-cell Calc selections are now collected and translated together. The rows of a single-column range are grouped into numbered-list batches ("1. …\n2. …", at most 50 cells and about 4000 characters per batch) and each batch travels as one request through the provider's ordinary translate() path, so a 100-row column costs a handful of requests instead of one per cell. The reply is split back by its numbers; the split is validated strictly (numbers must spell 1..N, no leading preamble, no empty pieces, no extra or repeated section numbers) and any batch whose numbering did not survive — merged or renumbered lines — falls back to per-cell requests automatically, so batching can only reduce the request count, never change a correct result. Per-row progress, cancellation, per-row failure reporting, and the skip/overwrite protections are unchanged; the summary dialog now also reports the request count. Applies to every provider (Google Web, Googletrans GTX, Google Browser Advanced, DeepL, Google Cloud, Gemini, OpenAI); single-cell translations are still sent as-is without numbering.


## 0.5.29
- Fixed intermittent per-cell fallback of the 0.5.28 cell batches — the case where individual translations were sent to the browser one after another:
  - The batch markers are now fixed-length placeholder tokens ("<@001> …\n<@002> …") instead of plain "1." list numbering. List numbering is sentence-adjacent structure: when Google merges two source lines, the second number simply dissolves and the strict split can no longer map the reply back, so the batch fell back to per-cell requests. A `<@0nn>` token is not punctuation or list structure — Google keeps it verbatim, even inline on a merged line — and the fixed shape makes the split unambiguous even when cell content itself contains numbers ("가격 3. 달러" stays inside its piece as content). Full-width ＠ ＜ ＞ variants are normalized before scanning.
  - The two whole-text punctuation checks no longer run on joined batches (`translate_whole_with_recovery` passes a batch straight to the transport-level request): the 0.5.27 final-ending comparison and the 0.5.26 gated terminal-run recovery judge ONE passage's sentence structure, and on a numbered batch they cannot tell a merged line from a real truncation — a perfectly complete reply was re-requested up to three times and finally rejected as "truncated", pushing the whole batch to per-cell requests (dialogue cells full of 「」 … into Korean opened that gate constantly). Structure loss is instead caught where it belongs, by the strict split validation and its per-cell fallback, so the safety is identical without the false kills.
  - A reply whose markers did not survive is re-asked once before falling back: a mangled batch reply is usually a transient page/endpoint hiccup or a single line merge, and one retry is far cheaper than per-cell requests for the whole group.


## 0.5.30
- When the source language is explicitly ``ja``, every Japanese single corner bracket (「 and 」, plus the half-width ｢ ｣ variant) is converted to a plain ASCII double quote before the request, at every provider's translate() entry (Google Web, Googletrans GTX, Google Browser Advanced, DeepL, Google Cloud, Gemini, OpenAI). Google's engines have mishandled corner brackets ever since 0.5.4 documented the failure on the GTX endpoint — a trailing 」 came back as a separate segment holding a stray '"', a leading 「 was turned into '"' or truncated the response — and the Google Translate page shows the same instability: merged lines and dropped brackets that also destabilized the 0.5.29 cell batches. Dialogue quoted in plain '"' translates cleanly and the quotes survive the response, so ja sources now stop feeding Google the character it chokes on. ``auto`` sources are left untouched (the language is not known yet), and double corner brackets (『』) are not converted, so nested quotations keep their level distinction. For ja sources the output now carries '"' (or the engine's Korean quotes) where it used to carry 「」.


## 0.5.31
- Selection translation no longer hangs in a permanent "Translating..." state. Three stacked defects made the bridge wait forever when the result never came back: (1) `_serve_one`'s result phase had no overall deadline — the extension's 20-second keepalives kept resetting the per-frame socket timeout, so a bridge that accepted the request but never answered (frozen Google Translate tab, wedged content script) was waited on indefinitely; a 240-second result-phase budget now ends such waits with a clean error while staying well above the extension's own worst legitimate cycle, and the per-frame socket timeout keeps a 30-second floor so the shrinking remaining budget cannot fire mid-traffic. (2) The translate-selected-text-inside-a-cell-editor path called translate() synchronously on the main dispatch thread — the only entry point outside run_jobs — freezing the whole UI (no repaint, dead cancel button) for the entire bridge wait; it now runs through run_jobs like every other path, with a responsive dialog, working cancel, and a failure summary that actually appears. (3) The Chrome extension's handleTranslation could await a never-settling sendMessage to a frozen tab renderer forever; the round trip is now bounded at 120 seconds, a timeout reloads the tab to revive the renderer, and the source-box guard compares whitespace-normalized text so clipboard line endings (CRLF) cannot stall the fresh-result check.
- The `google_advanced` provider (direct Google Translate Advanced-RPC route, no browser, no API key) is now actually registered: the factory returns it, the settings dialog lists it, and `_ensure_translator` accepts it. It had been added back with its own tests but never wired into create_translator, so its factory test failed.


## 0.5.32
- Long selection translations no longer time out while the page is still translating. The Advanced (Gemini) model streams its output, and a ~1600-character selection streams for roughly 80-160 seconds — past the content script's fixed 90-second result deadline, so the fetch was killed mid-stream and the finished translation (which did appear on the page moments later) was never collected; the bridge then reported a timeout. All three budgets now scale with the request length on one pacing rule — 90s + 30s per 500 source characters — and keep the order content deadline < background sendMessage bound < office result-phase budget (240s base + the same 30s-per-500-chars step): short texts keep the 0.5.31 budgets, a 1600-char request gets 186s/216s/360s, and the largest 4500-char transport chunk gets 360s/390s/510s. The fresh-result quiet window widens from 700ms to 2s for texts over 1000 characters so a mid-stream pause of the Gemini model cannot be accepted as a finished (partial) translation. Budget ordering is pinned by tests.

## 0.5.33
- Literal ``\\n`` escape sequences survive translation as real line breaks
  instead of being flattened to spaces. protect_backslash_escapes no longer
  wraps ``\\n`` in a ``<@Ennn>`` token: it converts it to an actual linebreak
  (token entry with kind "newline", no placeholder), so translation engines
  keep line/paragraph context naturally; every other backslash escape still
  becomes a ``<@E...>`` token. restore_backslash_escapes restores only the
  token entries and then turns whatever linebreaks the engine returned
  (LF, CRLF, CR, U+2028/U+2029, ...) back into the two characters ``\\n``;
  counts/positions are intentionally not synchronized with the source.
- The browser round trip preserves those line breaks end to end. The content
  script's outputText now reads each output node with a newline-preserving
  nodeText (whitespace collapsed inside lines only) and, because Google
  renders a source line break as <br> elements between the translated segment
  spans — invisible to textContent/innerText of a single span — counts the
  <br> between two consecutive output nodes via a DOM Range and joins the
  segments with that many newlines; identical text is still de-duplicated
  (duplicate DOM copies) unless a linebreak separates it, which is a real
  repeated line.
- The office side keeps the newlines it receives. google_browser_advanced
  used to flatten the bridge response with split()/join(), erasing every
  newline before the caller could convert it back to ``\\n``; it now
  normalizes linebreaks to LF and collapses spaces/tabs within each line
  only, so restore_backslash_escapes sees the breaks Google Translate
  actually returned.
- Packaging now ships a LICENSE (GPL-3.0).

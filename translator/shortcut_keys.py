# -*- coding: utf-8 -*-
"""Keyboard-shortcut grammar helpers (pure Python, no UNO dependency).

This module is kept free of `uno` imports so it can be unit-tested outside
LibreOffice. `calc_translator.py` adds the UNO side: building the
`com.sun.star.awt.KeyEvent` struct and resolving key names beyond the table
below through `uno.getConstantByName`.

Modifier bit values follow `com.sun.star.awt.KeyModifier`:
SHIFT=1, MOD1 (Ctrl on Windows/Linux)=2, MOD2 (Alt)=4. MOD3 (8) is not used
by this grammar. 0.5.1.
"""

KEY_MODIFIER_SHIFT = 1
KEY_MODIFIER_CTRL = 2
KEY_MODIFIER_ALT = 4

# com.sun.star.awt.Key values with fixed UNO numbering: A..Z = 512..537,
# 0..9 = 256..265, F1..F24 = 768..791.
KEY_CODES = {}
for _i in range(26):
    KEY_CODES[chr(ord("A") + _i)] = 512 + _i
for _i in range(10):
    KEY_CODES[str(_i)] = 256 + _i
for _i in range(1, 25):
    KEY_CODES["F%d" % _i] = 767 + _i

KEY_NAMES = {code: name for name, code in KEY_CODES.items()}


def key_name_for_code(key_code):
    """Return the display name for a UNO key code ('' when unknown)."""
    return KEY_NAMES.get(int(key_code), "")


def parse_shortcut_tokens(tokens, resolve=None):
    """Parse tokens of a shortcut expression into (modifiers, key_code).

    ``tokens`` is the list produced by splitting 'Ctrl+Alt+T' on '+'. An
    empty list means "no shortcut" and returns (0, 0). ``resolve`` is an
    optional callable used to look up key names outside the fixed table
    (SPACE, RETURN, ...); it should return the numeric com.sun.star.awt.Key
    value.

    Raises ValueError for unknown tokens. Plain typing keys are rejected:
    at least one Ctrl/Alt modifier is required unless the key is a function
    key, so the shortcut can never hijack normal text input.
    """
    if not tokens:
        return 0, 0
    key_name = str(tokens[-1]).strip().upper()
    modifiers = 0
    for token in tokens[:-1]:
        token_upper = str(token).strip().upper()
        if token_upper in ("CTRL", "CONTROL"):
            modifiers |= KEY_MODIFIER_CTRL
        elif token_upper == "ALT":
            modifiers |= KEY_MODIFIER_ALT
        elif token_upper == "SHIFT":
            modifiers |= KEY_MODIFIER_SHIFT
        else:
            raise ValueError("unknown modifier '%s' (use Ctrl, Alt, Shift)" % token)
    if key_name in KEY_CODES:
        key_code = KEY_CODES[key_name]
    else:
        if resolve is None:
            raise ValueError("unknown key '%s' (use A-Z, 0-9, F1-F24)" % tokens[-1])
        try:
            key_code = int(resolve(key_name))
        except Exception:
            raise ValueError("unknown key '%s' (use A-Z, 0-9, F1-F24)" % tokens[-1])
    is_function_key = key_name.startswith("F") and key_name[1:].isdigit()
    if not (modifiers & (KEY_MODIFIER_CTRL | KEY_MODIFIER_ALT)) and not is_function_key:
        raise ValueError("use at least one Ctrl/Alt modifier, e.g. Ctrl+Alt+T")
    return modifiers, key_code


def format_key_combo(modifiers, key_code=None, key_name=None):
    """Format modifier bits plus an optional key into 'Ctrl+Alt+T' style text.

    ``key_code``/``key_name`` may be omitted (None) to format a live
    modifier-only prefix such as 'Ctrl+Alt'. Unknown key codes fall back to
    'Key<code>'.
    """
    parts = []
    if int(modifiers) & KEY_MODIFIER_CTRL:
        parts.append("Ctrl")
    if int(modifiers) & KEY_MODIFIER_ALT:
        parts.append("Alt")
    if int(modifiers) & KEY_MODIFIER_SHIFT:
        parts.append("Shift")
    if key_name is None and key_code is not None:
        key_name = KEY_NAMES.get(int(key_code))
    if key_name:
        parts.append(str(key_name))
    elif key_code is not None:
        parts.append("Key%d" % int(key_code))
    return "+".join(parts)

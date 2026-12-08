# -*- coding: utf-8 -*-
import os
import sys
import json
import stat
import threading
import traceback

# LibreOffice executes Python macros with exec(), so __file__ is not reliable.
# The traceback/code object filename still points to the installed script file.
# Use it to add this extension's Scripts/python directory before importing the
# bundled translator package.
import inspect
import importlib

def _find_script_dir():
    candidates = []
    try:
        filename = inspect.currentframe().f_code.co_filename
        if filename and filename not in ("<string>", "<stdin>"):
            candidates.append(os.path.dirname(os.path.abspath(filename)))
    except Exception:
        pass
    candidates.extend(sys.path)
    for entry in candidates:
        if not entry:
            continue
        candidate = os.path.abspath(entry)
        if (os.path.isfile(os.path.join(candidate, "translator", "__init__.py"))
                and os.path.isfile(os.path.join(candidate, "calc_translator.py"))):
            return candidate
    return None

_SCRIPT_DIR = _find_script_dir()
if not _SCRIPT_DIR:
    raise ImportError("Text Translator: cannot locate bundled Scripts/python directory")
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)
importlib.invalidate_caches()

import uno

# UNO returns CellContentType enum objects, not integer constants.
_CELL_TYPE_EMPTY = uno.Enum("com.sun.star.table.CellContentType", "EMPTY")
_CELL_TYPE_TEXT = uno.Enum("com.sun.star.table.CellContentType", "TEXT")
from com.sun.star.awt import Rectangle, WindowDescriptor
from com.sun.star.awt.WindowClass import MODALTOP
from com.sun.star.awt.WindowAttribute import BORDER, MOVEABLE, CLOSEABLE
from com.sun.star.awt.MessageBoxType import ERRORBOX, INFOBOX

# unohelper implements UNO listener interfaces from Python classes; the
# import is guarded so the rest of the extension survives without it.
try:
    import unohelper
    from com.sun.star.awt import XActionListener, XWindowListener
except Exception:
    unohelper = None

if unohelper is not None:
    class _ProgressListener(unohelper.Base, XActionListener, XWindowListener):
        """Signals the progress loop: cancel button pressed or window closed."""

        def __init__(self, callback):
            self._callback = callback

        def actionPerformed(self, event):
            self._callback()

        def windowShown(self, event):
            pass

        def windowHidden(self, event):
            # The title-bar X of a modeless dialog hides the window.
            self._callback()

        def windowResized(self, event):
            pass

        def windowMoved(self, event):
            pass

        def disposing(self, source):
            self._callback()
else:
    _ProgressListener = None

from translator import create_translator
from translator.selection_kind import probe_kind, is_shape_selection
from translator.job_runner import run_jobs
from translator.text_utils import plan_text_batches, translate_batch_group
from translator.system_locale import preferred_language
from translator.shortcut_keys import (parse_shortcut_tokens, format_key_combo,
                                      key_name_for_code)

# Script URI of the translate action, exactly as registered in Addons.xcu.
# The user-configured keyboard shortcut dispatches this same URL.
_SCRIPT_URL_TRANSLATE = (
    "vnd.sun.star.script:CalcTranslator.oxt|Scripts|python|calc_translator.py"
    "$translate_selected?language=Python&location=user:uno_packages"
)

# LibreOffice module identifiers used for document dispatch and for the
# per-module accelerator registrations (0.5.1).
_ACCEL_MODULES = (
    "com.sun.star.text.TextDocument",
    "com.sun.star.sheet.SpreadsheetDocument",
    "com.sun.star.presentation.PresentationDocument",
    "com.sun.star.drawing.DrawingDocument",
)

# Key codes that are modifier keys themselves; a press of one of them only
# updates the live "Ctrl+Alt+..." preview in the capture dialog instead of
# finalizing the combination.
_MODIFIER_KEY_CODES = set()
for _name in ("SHIFT", "CONTROL", "ALT"):
    try:
        _MODIFIER_KEY_CODES.add(int(uno.getConstantByName("com.sun.star.awt.Key." + _name)))
    except Exception:
        pass

def _ctx():
    return XSCRIPTCONTEXT.getComponentContext()

def _parent_window():
    """Best-effort parent window for dialogs and message boxes.

    getCurrentFrame() can be None (or throw) depending on how the macro was
    dispatched; fall back to the active frame and its component window so a
    failure here can never silence the whole macro.
    """
    try:
        desktop = XSCRIPTCONTEXT.getDesktop()
    except Exception:
        return None
    frames = []
    for getter in ("getCurrentFrame", "getActiveFrame"):
        try:
            frame = getattr(desktop, getter)()
        except Exception:
            frame = None
        if frame is not None:
            frames.append(frame)
    for frame in frames:
        for getter in ("getContainerWindow", "getComponentWindow"):
            try:
                window = getattr(frame, getter)()
            except Exception:
                window = None
            if window is not None:
                return window
    return None

def _profile_config_path():
    ctx = _ctx()
    subst = ctx.getServiceManager().createInstanceWithContext(
        "com.sun.star.util.PathSubstitution", ctx)
    base = subst.substituteVariables("$(user)", True)
    folder = os.path.join(uno.fileUrlToSystemPath(base), "CalcTranslator")
    if not os.path.isdir(folder):
        os.makedirs(folder)
    return os.path.join(folder, "settings.json")

def _load_settings():
    path = _profile_config_path()
    if not os.path.exists(path):
        return {}
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)

def _save_settings(settings):
    path = _profile_config_path()
    temp = path + ".tmp"
    with open(temp, "w", encoding="utf-8") as f:
        json.dump(settings, f, ensure_ascii=False, indent=2)
    os.replace(temp, path)
    try:
        os.chmod(path, stat.S_IRUSR | stat.S_IWUSR)
    except Exception:
        pass

def _default_target_language():
    """Detect the user's system language as the default target language.

    Order: LibreOffice's locale setting, then its UI language
    (org.openoffice.Setup/L10N), then the process environment
    (LC_ALL / LC_MESSAGES / LANG), then the historical default "KO".
    """
    candidates = []
    try:
        ctx = _ctx()
        provider = ctx.getServiceManager().createInstanceWithContext(
            "com.sun.star.configuration.ConfigurationProvider", ctx)
        node = uno.createUnoStruct("com.sun.star.beans.PropertyValue")
        node.Name = "nodepath"
        node.Value = "/org.openoffice.Setup/L10N"
        access = provider.createInstanceWithArguments(
            "com.sun.star.configuration.ConfigurationAccess", (node,))
        for name in ("ooSetupSystemLocale", "ooLocale"):
            try:
                candidates.append(access.getByName(name))
            except Exception:
                pass
    except Exception:
        pass
    return preferred_language(candidates)

def _message(text, title="Text Translator", error=False):
    """Show a message box; never raises (a dialog failure must not silence
    translation feedback)."""
    try:
        ctx = _ctx()
        toolkit = ctx.getServiceManager().createInstanceWithContext(
            "com.sun.star.awt.Toolkit", ctx)
        parent = _parent_window()
        box_type = ERRORBOX if error else INFOBOX
        try:
            box = toolkit.createMessageBox(parent, box_type, 1, title, str(text))
        except Exception:
            box = toolkit.createMessageBox(None, box_type, 1, title, str(text))
        box.execute()
        box.dispose()
    except Exception:
        # Nothing left to fall back to; the traceback stays in the console log.
        pass

def _input(prompt, title, default=""):
    ctx = _ctx()
    toolkit = ctx.getServiceManager().createInstanceWithContext(
        "com.sun.star.awt.Toolkit", ctx)
    parent = _parent_window()
    rect = Rectangle()
    desc = WindowDescriptor()
    desc.Type = MODALTOP
    desc.WindowServiceName = "dialog"
    desc.Parent = parent
    desc.Bounds = rect
    desc.WindowAttributes = BORDER | MOVEABLE | CLOSEABLE
    dialog = toolkit.createWindow(desc)
    model = ctx.getServiceManager().createInstanceWithContext(
        "com.sun.star.awt.UnoControlDialogModel", ctx)
    model.PositionX, model.PositionY, model.Width, model.Height = 0, 0, 240, 80
    model.Title = title
    label = model.createInstance("com.sun.star.awt.UnoControlFixedTextModel")
    label.PositionX, label.PositionY, label.Width, label.Height = 6, 6, 225, 18
    label.Label = prompt
    model.insertByName("label", label)
    edit = model.createInstance("com.sun.star.awt.UnoControlEditModel")
    edit.PositionX, edit.PositionY, edit.Width, edit.Height = 6, 28, 225, 18
    edit.Text = default
    model.insertByName("edit", edit)
    ok = model.createInstance("com.sun.star.awt.UnoControlButtonModel")
    ok.PositionX, ok.PositionY, ok.Width, ok.Height = 126, 54, 50, 18
    ok.Label = "OK"
    ok.PushButtonType = 1
    model.insertByName("ok", ok)
    cancel = model.createInstance("com.sun.star.awt.UnoControlButtonModel")
    cancel.PositionX, cancel.PositionY, cancel.Width, cancel.Height = 181, 54, 50, 18
    cancel.Label = "Cancel"
    cancel.PushButtonType = 2
    model.insertByName("cancel", cancel)
    control = ctx.getServiceManager().createInstanceWithContext(
        "com.sun.star.awt.UnoControlDialog", ctx)
    control.setModel(model)
    control.createPeer(toolkit, parent)
    result = control.execute()
    value = control.getControl("edit").getText() if result == 1 else None
    control.dispose()
    return value

def _select_provider(prompt, title, default="deepl"):
    """Show a native UNO drop-down for selecting a translation provider."""
    providers = (
        ("DeepL", "deepl"),
        ("Google Cloud Translation", "google"),
        ("Google Web (POST)", "google_web"),
        ("Google Browser Advanced (Chrome)", "google_browser_advanced"),
        ("Google Advanced RPC (no browser)", "google_advanced"),
        ("Gemini API (direct)", "gemini"),
        ("Googletrans-compatible (GTX)", "googletrans"),
        ("OpenAI", "openai"),
    )
    labels = tuple(label for label, _value in providers)
    value_to_label = {value: label for label, value in providers}
    label_to_value = {label: value for label, value in providers}

    ctx = _ctx()
    toolkit = ctx.getServiceManager().createInstanceWithContext(
        "com.sun.star.awt.Toolkit", ctx)
    parent = _parent_window()
    rect = Rectangle()
    desc = WindowDescriptor()
    desc.Type = MODALTOP
    desc.WindowServiceName = "dialog"
    desc.Parent = parent
    desc.Bounds = rect
    desc.WindowAttributes = BORDER | MOVEABLE | CLOSEABLE
    window = toolkit.createWindow(desc)

    model = ctx.getServiceManager().createInstanceWithContext(
        "com.sun.star.awt.UnoControlDialogModel", ctx)
    model.PositionX, model.PositionY = 0, 0
    model.Width, model.Height = 250, 104
    model.Title = title

    label = model.createInstance("com.sun.star.awt.UnoControlFixedTextModel")
    label.PositionX, label.PositionY = 8, 8
    label.Width, label.Height = 232, 18
    label.Label = prompt
    model.insertByName("provider_label", label)

    combo = model.createInstance("com.sun.star.awt.UnoControlListBoxModel")
    combo.PositionX, combo.PositionY = 8, 30
    combo.Width, combo.Height = 232, 24
    combo.Dropdown = True
    combo.StringItemList = labels
    selected_label = value_to_label.get(str(default).strip().lower(), labels[0])
    combo.SelectedItems = (labels.index(selected_label),)
    model.insertByName("provider", combo)

    ok = model.createInstance("com.sun.star.awt.UnoControlButtonModel")
    ok.PositionX, ok.PositionY, ok.Width, ok.Height = 132, 70, 50, 20
    ok.Label = "OK"
    ok.PushButtonType = 1
    model.insertByName("ok", ok)
    cancel = model.createInstance("com.sun.star.awt.UnoControlButtonModel")
    cancel.PositionX, cancel.PositionY, cancel.Width, cancel.Height = 187, 70, 53, 20
    cancel.Label = "Cancel"
    cancel.PushButtonType = 2
    model.insertByName("cancel", cancel)

    control = ctx.getServiceManager().createInstanceWithContext(
        "com.sun.star.awt.UnoControlDialog", ctx)
    control.setModel(model)
    control.createPeer(toolkit, parent)
    result = control.execute()
    selected = None
    if result == 1:
        list_control = control.getControl("provider")
        pos = list_control.getSelectedItemPos()
        if 0 <= pos < len(labels):
            selected = label_to_value[labels[pos]]
    control.dispose()
    return selected

# ---------------------------------------------------------------------------
# Keyboard shortcut support. 0.5.0 registered the combination in the global
# accelerator configuration; 0.5.1 adds the press-to-capture dialog and
# registers the combination in the per-module accelerator tables as well,
# because module tables take precedence and are dispatched more reliably.
# ---------------------------------------------------------------------------

def _resolve_key_constant(name):
    return uno.getConstantByName("com.sun.star.awt.Key." + name)

def _parse_shortcut(text):
    """Parse 'Ctrl+Alt+T' or 'F9' into a com.sun.star.awt.KeyEvent struct.

    Returns None for a blank string and raises ValueError for anything that
    cannot be parsed. At least one Ctrl/Alt modifier is required unless the
    key is a function key, so plain typing keys are never hijacked.
    """
    tokens = [token.strip() for token in str(text).split("+") if token.strip()]
    modifiers, key_code = parse_shortcut_tokens(tokens, resolve=_resolve_key_constant)
    if not modifiers and not key_code:
        return None
    event = uno.createUnoStruct("com.sun.star.awt.KeyEvent")
    event.KeyCode = int(key_code)
    event.Modifiers = int(modifiers)
    return event

def _accelerator_configs():
    """The global accelerator configuration plus one per supported module.

    Module-specific tables take precedence over the global table inside
    LibreOffice, so the combination is registered in both: the global table
    alone was not dispatched reliably in 0.5.0.
    """
    configs = []
    ctx = _ctx()
    service_manager = ctx.getServiceManager()
    for name in ("com.sun.star.ui.theGlobalAcceleratorConfiguration",
                 "com.sun.star.ui.GlobalAcceleratorConfiguration"):
        try:
            config = service_manager.createInstanceWithContext(name, ctx)
        except Exception:
            config = None
        if config is not None:
            configs.append(config)
            break
    try:
        supplier = service_manager.createInstanceWithContext(
            "com.sun.star.ui.ModuleUIConfigurationManagerSupplier", ctx)
    except Exception:
        supplier = None
    if supplier is not None:
        for module in _ACCEL_MODULES:
            try:
                accelerator = supplier.getUIConfigurationManager(
                    module).getShortCutManager()
            except Exception:
                accelerator = None
            if accelerator is not None:
                configs.append(accelerator)
    return configs

def _apply_shortcut(previous, current):
    """Swap the shortcut bound to translate_selected in every accelerator table.

    Returns None on success or a warning string; the settings themselves are
    saved either way.
    """
    configs = _accelerator_configs()
    if not configs:
        return ("Keyboard shortcut not set: this LibreOffice build exposes "
                "no accelerator configuration.")
    old_event = None
    if previous and previous.strip():
        try:
            old_event = _parse_shortcut(previous)
        except ValueError:
            old_event = None
    warning = None
    new_event = None
    try:
        new_event = _parse_shortcut(current)
    except ValueError as exc:
        warning = "Keyboard shortcut not set: %s" % exc
    for config in configs:
        if old_event is not None:
            try:
                config.removeKeyEvent(old_event)
            except Exception:
                pass
        if new_event is not None:
            try:
                config.setKeyEvent(new_event, _SCRIPT_URL_TRANSLATE)
            except Exception as exc:
                if warning is None:
                    warning = "Keyboard shortcut could not be registered: %s" % exc
        try:
            config.store()
        except Exception:
            pass
    return warning

def _prompt_shortcut(previous):
    """Ask for a shortcut by letting the user press the key combination.

    Returns the captured combo string ('' = shortcut disabled) or None when
    the user cancels. Falls back to a plain text prompt when the capture
    dialog cannot be created in this LibreOffice build.
    """
    captured = [str(previous or "")]
    try:
        ctx = _ctx()
        service_manager = ctx.getServiceManager()
        toolkit = service_manager.createInstanceWithContext(
            "com.sun.star.awt.Toolkit", ctx)
        parent = _parent_window()
        model = service_manager.createInstanceWithContext(
            "com.sun.star.awt.UnoControlDialogModel", ctx)
        model.PositionX, model.PositionY, model.Width, model.Height = 0, 0, 270, 108
        model.Title = "Text Translator Settings"

        prompt = model.createInstance("com.sun.star.awt.UnoControlFixedTextModel")
        prompt.PositionX, prompt.PositionY, prompt.Width, prompt.Height = 8, 6, 250, 16
        prompt.Label = "Press the key combination to use for translating."
        model.insertByName("prompt", prompt)

        edit = model.createInstance("com.sun.star.awt.UnoControlEditModel")
        edit.PositionX, edit.PositionY, edit.Width, edit.Height = 8, 26, 250, 18
        edit.ReadOnly = True
        edit.Text = str(previous or "")
        model.insertByName("capture", edit)

        hint = model.createInstance("com.sun.star.awt.UnoControlFixedTextModel")
        hint.PositionX, hint.PositionY, hint.Width, hint.Height = 8, 48, 250, 28
        hint.Label = ("Press another combination to change it. "
                      "OK saves the shortcut, Clear disables it, "
                      "Cancel keeps the old setting.")
        model.insertByName("hint", hint)

        clear = model.createInstance("com.sun.star.awt.UnoControlButtonModel")
        clear.PositionX, clear.PositionY, clear.Width, clear.Height = 8, 80, 62, 20
        clear.Label = "Clear"
        model.insertByName("clear", clear)

        ok = model.createInstance("com.sun.star.awt.UnoControlButtonModel")
        ok.PositionX, ok.PositionY, ok.Width, ok.Height = 146, 80, 54, 20
        ok.Label = "OK"
        ok.PushButtonType = 1
        model.insertByName("ok", ok)

        cancel = model.createInstance("com.sun.star.awt.UnoControlButtonModel")
        cancel.PositionX, cancel.PositionY, cancel.Width, cancel.Height = 204, 80, 54, 20
        cancel.Label = "Cancel"
        cancel.PushButtonType = 2
        model.insertByName("cancel", cancel)

        import unohelper
        from com.sun.star.awt import XKeyListener, XActionListener

        class _CaptureKeyListener(unohelper.Base, XKeyListener):
            def __init__(self, handler):
                self._handler = handler
            def keyPressed(self, event):
                self._handler(event)
            def keyReleased(self, event):
                pass
            def disposing(self, source):
                pass

        class _ClearActionListener(unohelper.Base, XActionListener):
            def __init__(self, handler):
                self._handler = handler
            def actionPerformed(self, event):
                self._handler(event)
            def disposing(self, source):
                pass

        def on_key(event):
            try:
                code = int(event.KeyCode)
                mods = int(event.Modifiers)
                if code == 0 or code in _MODIFIER_KEY_CODES:
                    prefix = format_key_combo(mods)
                    if prefix:
                        capture_control.setText(prefix + "+...")
                    return
                name = key_name_for_code(code) or ("Key%d" % code)
                text = format_key_combo(mods, key_name=name)
                captured[0] = text
                capture_control.setText(text)
            except Exception:
                # A capture failure must not crash the settings dialog.
                pass

        def on_clear(*args):
            try:
                captured[0] = ""
                capture_control.setText("")
            except Exception:
                pass

        dialog = service_manager.createInstanceWithContext(
            "com.sun.star.awt.UnoControlDialog", ctx)
        dialog.setModel(model)
        dialog.createPeer(toolkit, parent)
        capture_control = dialog.getControl("capture")
        capture_control.addKeyListener(_CaptureKeyListener(on_key))
        dialog.getControl("clear").addActionListener(_ClearActionListener(on_clear))
        try:
            capture_control.setFocus()
        except Exception:
            pass
        result = dialog.execute()
        dialog.dispose()
        if result == 1:
            return captured[0]
        return None
    except Exception:
        # The press-to-capture dialog is best effort; a plain prompt always works.
        return _input("Keyboard shortcut (e.g. Ctrl+Alt+T or F9; blank = none)",
                      "Text Translator Settings", str(previous or ""))

def configure(*args):
    settings = _load_settings()
    provider = _select_provider("Translation engine", "Text Translator Settings",
                                settings.get("provider", "deepl"))
    if provider is None:
        return
    target = _input("Target language code (e.g. KO, EN, JA)", "Text Translator Settings",
                    settings.get("target_language") or _default_target_language())
    if target is None:
        return
    source = _input("Source language code (blank = auto detect)", "Text Translator Settings",
                    settings.get("source_language", ""))
    if source is None:
        return
    if provider in ("google_web", "googletrans", "google_browser_advanced",
                    "google_advanced"):
        key = ""
    else:
        key = _input("API key", "Text Translator Settings", settings.get("api_key", ""))
        if key is None:
            return
    settings.update({"provider": provider, "target_language": target.strip().upper(),
                     "source_language": source.strip(), "api_key": key.strip()})
    if provider == "openai":
        model = _input("OpenAI model", "Text Translator Settings",
                       settings.get("openai_model", "gpt-6.2-astra"))
        if model is None:
            return
        settings["openai_model"] = model.strip()
    elif provider == "gemini":
        model = _input("Gemini model", "Text Translator Settings",
                       settings.get("gemini_model", "gemini-3.8-flash"))
        if model is None:
            return
        settings["gemini_model"] = model.strip()
    previous_shortcut = settings.get("shortcut", "")
    shortcut = _prompt_shortcut(str(previous_shortcut))
    if shortcut is None:
        return
    shortcut = shortcut.strip()
    try:
        _parse_shortcut(shortcut)
    except ValueError as exc:
        _message("Settings were not saved. Invalid shortcut: %s" % exc, error=True)
        return
    settings["shortcut"] = shortcut
    _save_settings(settings)
    warning = _apply_shortcut(previous_shortcut, shortcut)
    message = "Settings saved."
    if shortcut:
        message += ("\nShortcut for translating: " + shortcut
                    + "\nIf the shortcut does not react, restart LibreOffice once.")
    if warning:
        message += "\n" + warning
    _message(message)

def _ensure_translator():
    """Load settings, prompt for missing configuration, and build the provider.

    Returns the translator instance or None after showing an error message.
    """
    settings = _load_settings()
    if not str(settings.get("target_language", "")).strip():
        settings["target_language"] = _default_target_language()
    provider = str(settings.get("provider", "")).strip().lower()
    supported_providers = ("deepl", "google", "google_web", "googletrans",
                           "google_browser_advanced", "google_advanced",
                           "gemini", "openai")
    needs_setup = (
        provider not in supported_providers
        or (provider not in ("google_web", "googletrans",
                             "google_browser_advanced", "google_advanced")
            and not str(settings.get("api_key", "")).strip())
    )
    if needs_setup:
        configure()
        settings = _load_settings()
        if not str(settings.get("target_language", "")).strip():
            settings["target_language"] = _default_target_language()
        provider = str(settings.get("provider", "")).strip().lower()
        if (provider not in supported_providers
                or (provider not in ("google_web", "googletrans",
                                     "google_browser_advanced", "google_advanced")
                    and not str(settings.get("api_key", "")).strip())):
            _message("Translator settings are incomplete. Open Text Translator > Settings and configure a provider.",
                     error=True)
            return None
    try:
        return create_translator(settings)
    except Exception as exc:
        _message(str(exc), error=True)
        return None

def _create_progress_dialog(total):
    """Create a small modeless progress dialog with a cancel button."""
    ctx = _ctx()
    toolkit = ctx.getServiceManager().createInstanceWithContext(
        "com.sun.star.awt.Toolkit", ctx)
    parent = _parent_window()

    dialog_model = ctx.getServiceManager().createInstanceWithContext(
        "com.sun.star.awt.UnoControlDialogModel", ctx)
    dialog_model.PositionX = 0
    dialog_model.PositionY = 0
    dialog_model.Width = 270
    dialog_model.Height = 88
    dialog_model.Title = "Text Translator"
    dialog_model.Closeable = True
    dialog_model.Moveable = True

    label = dialog_model.createInstance(
        "com.sun.star.awt.UnoControlFixedTextModel")
    label.PositionX = 8
    label.PositionY = 8
    label.Width = 250
    label.Height = 18
    label.Name = "status"
    label.Label = "Preparing translation..."
    dialog_model.insertByName("status", label)

    bar = dialog_model.createInstance(
        "com.sun.star.awt.UnoControlProgressBarModel")
    bar.PositionX = 8
    bar.PositionY = 34
    bar.Width = 250
    bar.Height = 14
    bar.Name = "progress"
    bar.ProgressValueMin = 0
    bar.ProgressValueMax = max(1, int(total))
    bar.ProgressValue = 0
    dialog_model.insertByName("progress", bar)

    button = dialog_model.createInstance(
        "com.sun.star.awt.UnoControlButtonModel")
    button.PositionX = 186
    button.PositionY = 58
    button.Width = 76
    button.Height = 22
    button.Name = "cancel"
    button.Label = "Cancel"
    dialog_model.insertByName("cancel", button)

    dialog = ctx.getServiceManager().createInstanceWithContext(
        "com.sun.star.awt.UnoControlDialog", ctx)
    dialog.setModel(dialog_model)
    dialog.createPeer(toolkit, parent)

    cancel_event = threading.Event()
    listener = None
    if _ProgressListener is not None:
        try:
            listener = _ProgressListener(cancel_event.set)
            dialog.getControl("cancel").addActionListener(listener)
            dialog.addWindowListener(listener)
        except Exception:
            listener = None

    dialog.setVisible(True)
    _pump_events(toolkit)
    return dialog, toolkit, max(1, int(total)), cancel_event, listener

def _pump_events(toolkit):
    """Process pending AWT events so dialogs and input stay responsive.

    LibreOffice runs extension scripts on the main thread; without pumping,
    every network wait freezes the window. processEvents comes from
    com.sun.star.awt.XToolkitExperimental (present in LibreOffice 25.2);
    reschedule is the fallback for builds that lack it.
    """
    try:
        toolkit.processEvents()
        return
    except Exception:
        pass
    try:
        toolkit.reschedule()
    except Exception:
        pass

def _update_progress(progress, current, total, message):
    if not progress:
        return
    dialog, toolkit, maximum = progress[0], progress[1], progress[2]
    try:
        dialog.getControl("status").setText(message)
        bar_model = dialog.getControl("progress").getModel()
        bar_model.ProgressValue = min(maximum, max(0, int(current)))
        _pump_events(toolkit)
    except Exception:
        # A progress UI failure must not abort translation itself.
        pass

def _close_progress(progress):
    if not progress:
        return
    dialog = progress[0]
    listener = progress[4] if len(progress) > 4 else None
    if listener is not None:
        try:
            dialog.getControl("cancel").removeActionListener(listener)
        except Exception:
            pass
        try:
            dialog.removeWindowListener(listener)
        except Exception:
            pass
    try:
        dialog.setVisible(False)
        dialog.dispose()
    except Exception:
        pass


def _document_kind(doc):
    """Return the supported module identifier of the document ('unknown' otherwise)."""
    for service in _ACCEL_MODULES:
        try:
            if doc.supportsService(service):
                return service
        except Exception:
            pass
    return "unknown"

def translate_selected(*args):
    """Translate the current selection in the active document.

    Calc: a cell-range selection writes the translations into the adjacent
    column on the right; while a cell is being edited, the text selected
    inside the cell editor is replaced with its translation.
    Writer, Impress, Draw: replaces the selected text in place (Undo with
    Ctrl+Z restores the original).
    """
    try:
        doc = XSCRIPTCONTEXT.getDocument()
        if doc is None or not hasattr(doc, "supportsService"):
            _message("Open a document and select text first.", error=True)
            return
        kind = _document_kind(doc)
        if kind == "com.sun.star.sheet.SpreadsheetDocument":
            _translate_selected_in_calc(doc)
        elif kind in _ACCEL_MODULES:
            _translate_selected_in_place(doc)
        else:
            _message("This document type (%s) is not supported; "
                     "use Calc, Writer, Impress, or Draw." % kind, error=True)
    except Exception:
        _message(traceback.format_exc(), error=True)


def _translate_selected_in_calc(doc):
    """Translate the selection in Calc.

    A multi-cell (or single-cell) range selection in normal editing mode
    writes the translations into the adjacent column on the right, as before.
    While a cell is being edited, the text selected inside the cell editor is
    replaced with its translation in place — the adjacent column is never
    checked or touched. A selected shape is handled like in Writer.

    The two single-cell cases (normal selection vs. in-cell editing) are told
    apart with the view's transferable: a copy of cells always carries an
    embed-source flavor, while the cell editor's transferable is text-only
    and contains exactly the selected portion of the live cell text
    (XTransferableSupplier.getTransferable/insertTransferable on the view
    controller, verified against the LibreOffice core sources).
    """
    controller = None
    try:
        controller = doc.getCurrentController()
    except Exception:
        controller = None
    selection = None
    if controller is not None:
        try:
            selection = controller.getSelection()
        except Exception:
            selection = None
    if selection is None:
        try:
            selection = doc.getCurrentSelection()
        except Exception:
            selection = None
    if selection is None or is_shape_selection(selection):
        # Shapes (or nothing usable): replace shape text in place.
        _translate_selected_in_place(doc)
        return
    kind, selected_text = _calc_edit_probe(controller)
    if kind == "edit-selection":
        _translate_cell_edit_selection(controller, selected_text)
    elif kind == "edit-empty":
        _message("The cell editor is active but no text is selected inside it.\n"
                 "Select the part of the cell text to translate, then run "
                 "Translate selected text again.", error=True)
    else:
        # Normal (non-editing) selection: translate into the adjacent column.
        _translate_cell_range(doc, selection)


def _calc_edit_probe(controller):
    """Read the view transferable and classify the Calc state.

    Returns (kind, text) with kind from translator.selection_kind.probe_kind:
    'cells' (normal cell selection), 'edit-selection' (the in-cell editor is
    active and text is its selected portion), or 'edit-empty'.
    """
    transferable = None
    if controller is not None:
        try:
            transferable = controller.getTransferable()
        except Exception:
            transferable = None
    if transferable is None:
        return ("edit-empty", "")
    mime_types = []
    flavors = []
    try:
        flavors = list(transferable.getTransferDataFlavors())
        mime_types = [str(flavor.MimeType) for flavor in flavors]
    except Exception:
        flavors = []
        mime_types = []
    text = ""
    for flavor in flavors:
        if not str(flavor.MimeType).lower().startswith("text/plain"):
            continue
        try:
            data = transferable.getTransferData(flavor)
            if isinstance(data, (bytes, bytearray)):
                text = bytes(data).decode("utf-16-le", errors="replace")
            else:
                text = str(data)
        except Exception:
            text = ""
        break
    return (probe_kind(mime_types, text), text)


def _make_text_transferable(text):
    """Build a minimal text-only XTransferable for the in-cell replacement.

    The edit engine's paste path reads the plain STRING flavor as a string
    Any (ImpEditEngine::PasteText), so getTransferData returns the text
    itself; the flavor only needs to match 'text/plain'.
    """
    import unohelper
    from com.sun.star.datatransfer import XTransferable

    class _TextTransferable(unohelper.Base, XTransferable):
        def __init__(self, value):
            self._text = str(value)
            flavor = uno.createUnoStruct("com.sun.star.datatransfer.DataFlavor")
            flavor.MimeType = "text/plain;charset=utf-16"
            flavor.HumanPresentableName = "Unicode text"
            try:
                flavor.DataType = uno.Type("[]byte")
            except Exception:
                pass  # the paste path reads the string Any, not the bytes
            self._flavors = (flavor,)

        def getTransferDataFlavors(self):
            return self._flavors

        def isDataFlavorSupported(self, flavor):
            try:
                return str(flavor.MimeType).lower().startswith("text/plain")
            except Exception:
                return False

        def getTransferData(self, flavor):
            if str(flavor.MimeType).lower().startswith("text/plain"):
                return self._text
            raise ValueError("unsupported data flavor: %s"
                             % getattr(flavor, "MimeType", flavor))

    return _TextTransferable(text)


def _translate_cell_edit_selection(controller, source_text):
    """Translate the text selected inside the active cell editor and replace it.

    controller.insertTransferable is only called from here — in this state the
    edit shell is active and it replaces the editor selection (EditView
    deletes the selection first, inside an undo group).

    0.5.31: the network call runs in run_jobs' worker thread like every other
    entry point. This path used to call translate() synchronously on the main
    dispatch thread, which froze the whole UI for the entire bridge wait —
    the progress dialog never repainted, the cancel button was dead, and a
    slow or stuck bridge answer looked like a permanently stuck
    "Translating..." state.
    """
    translator = _ensure_translator()
    if translator is None:
        return
    progress = None
    failures = []
    translated_text = ""
    try:
        progress = _create_progress_dialog(1)
    except Exception:
        progress = None
    if progress is not None:
        cancel_event, toolkit = progress[3], progress[1]

        def pump():
            _pump_events(toolkit)
    else:
        cancel_event, pump = threading.Event(), (lambda: None)

    def handle_event(kind, index, item, result, error):
        nonlocal translated_text
        if kind == "start":
            _update_progress(progress, 0, 1, "Translating the selected text...")
            return
        if error is not None:
            failures.append(str(error)[:300])
        elif str(result).strip():
            translated_text = str(result)

    try:
        _finished, cancelled = run_jobs(
            [(1, controller)],
            lambda item: translator.translate(source_text),
            handle_event, pump, cancel_event)
    except Exception as exc:
        failures.append(str(exc)[:300])
        cancelled = False
    if cancelled and not translated_text:
        failures.append("Cancelled before the translation finished.")
    if translated_text and not failures:
        try:
            controller.insertTransferable(_make_text_transferable(translated_text))
        except Exception as exc:
            failures.append("The edited cell could not be updated: %s"
                            % str(exc)[:300])
            translated_text = ""
    _update_progress(progress, 1, 1, "Translation complete.")
    _close_progress(progress)
    progress = None
    summary = ("Translated: %d\nFailed: %d"
               % (1 if translated_text else 0, len(failures)))
    if failures:
        summary += "\n\n" + "\n".join(failures[:10])
    summary += ("\n\nThe selected text inside the cell editor was replaced. "
                "Undo (Ctrl+Z) restores the original while editing.")
    _message(summary, error=bool(failures))


def _translate_cell_range(doc, selection):
    """Translate a single-column range into the adjacent column, in batches.

    Since 0.5.28 the rows are collected into numbered-list batches so a
    multi-cell selection costs a handful of provider requests instead of one
    per cell; a batch whose joined translation does not split cleanly falls
    back to per-row requests.
    """
    progress = None
    try:
        if selection is None or not hasattr(selection, "getRangeAddress"):
            _message("Select a contiguous range in one column first.", error=True)
            return
        addr = selection.getRangeAddress()
        if addr.EndColumn != addr.StartColumn:
            _message("Only a single-column selection is supported in this version.", error=True)
            return

        sheet = doc.getSheets().getByIndex(addr.Sheet)
        source_col = addr.StartColumn
        target_col = source_col + 1
        if target_col >= sheet.Columns.getCount():
            _message("There is no column available to the right.", error=True)
            return

        translator = _ensure_translator()
        if translator is None:
            return

        total_rows = addr.EndRow - addr.StartRow + 1

        # Pre-scan the range on the main thread: occupied destinations and
        # blank/non-text sources are decided here, so the background worker
        # receives only real jobs and never touches UNO.
        jobs = []
        skipped_existing = 0
        skipped_source = 0
        for row in range(addr.StartRow, addr.EndRow + 1):
            source_cell = sheet.getCellByPosition(source_col, row)
            target_cell = sheet.getCellByPosition(target_col, row)
            # Never overwrite an existing destination cell. Skip only this row.
            if target_cell.getType() != _CELL_TYPE_EMPTY:
                skipped_existing += 1
                continue
            if source_cell.getType() != _CELL_TYPE_TEXT:
                skipped_source += 1
                continue
            source_text = source_cell.getString()
            if not source_text.strip():
                skipped_source += 1
                continue
            # item = (display row, row index, target cell, source text); the
            # worker reads only the text and carries the rest back untouched.
            jobs.append((row + 1, row, target_cell, source_text))

        # 0.5.28: collect the rows into as few translation requests as
        # possible. Each worker item is one planned batch of rows; the worker
        # returns one (result, error) pair per row, and a batch whose joined
        # translation does not split cleanly falls back to per-row requests
        # inside the worker.
        groups = plan_text_batches([job[3] for job in jobs])
        batch_items = [tuple(jobs[index] for index in group) for group in groups]

        try:
            progress = _create_progress_dialog(total_rows)
        except Exception:
            # Keep translation functional even if this LibreOffice build cannot
            # create the optional progress dialog.
            progress = None

        if progress is not None:
            cancel_event, toolkit = progress[3], progress[1]
            dialog = progress[0]

            def pump():
                _pump_events(toolkit)
                if _ProgressListener is None:
                    # No listener support: detect a closed window by polling.
                    try:
                        if not dialog.isVisible():
                            cancel_event.set()
                    except Exception:
                        cancel_event.set()
        else:
            cancel_event, pump = threading.Event(), (lambda: None)

        translated_count = 0
        rows_done = 0
        failures = []

        def handle_event(kind, index, item, results, error):
            nonlocal translated_count, skipped_existing, rows_done
            first_display, last_display = item[0][0], item[-1][0]
            if kind == "start":
                if len(item) > 1:
                    message = ("Translating rows %d-%d/%d..."
                               % (first_display, last_display, total_rows))
                else:
                    message = ("Translating row %d/%d..."
                               % (first_display, total_rows))
                _update_progress(progress, item[0][1] - addr.StartRow,
                                 total_rows, message)
                return
            rows_done += len(item)
            if error is not None:
                # The whole batch crashed unexpectedly: every row failed.
                for job in item:
                    failures.append("Row %d: %s" % (job[0], str(error)[:300]))
            else:
                for job, (result, cell_error) in zip(item, results):
                    display_row, row, target_cell, _source_text = job
                    if cell_error is not None:
                        failures.append("Row %d: %s"
                                        % (display_row, str(cell_error)[:300]))
                        continue
                    try:
                        # Recheck immediately before writing in case the
                        # destination changed while the network request was
                        # in progress.
                        if target_cell.getType() == _CELL_TYPE_EMPTY:
                            target_cell.setString(result)
                            translated_count += 1
                        else:
                            skipped_existing += 1
                    except Exception as exc:
                        failures.append("Row %d: %s"
                                        % (display_row, str(exc)[:300]))
            _update_progress(
                progress, item[-1][1] - addr.StartRow + 1, total_rows,
                "Processed %d/%d rows..." % (last_display, total_rows))

        def translate_batch_item(item):
            # One planned batch: the row texts travel together as one
            # numbered list through the provider's ordinary translate() path
            # (0.5.28). Returns one (result, error) pair per row; a batch
            # that cannot be split falls back to per-row requests inside
            # this call.
            return translate_batch_group([job[3] for job in item],
                                         translator.translate)

        _, cancelled = run_jobs(batch_items, translate_batch_item,
                                handle_event, pump, cancel_event)

        _update_progress(progress, total_rows, total_rows, "Translation complete.")
        request_note = "Translation requests: %d" % len(batch_items)
        if len(batch_items) < len(jobs):
            request_note += " (%d cells collected into batches)" % len(jobs)
        summary = (
            "Translated: %d\n"
            "Skipped (destination already contains data): %d\n"
            "Skipped (empty/non-text source): %d\n"
            "Failed: %d\n"
            "%s"
            % (translated_count, skipped_existing, skipped_source,
               len(failures), request_note)
        )
        if cancelled:
            summary = ("Cancelled: %d of %d rows were completed; the remaining "
                       "rows were not translated.\n\n" % (rows_done, len(jobs))) + summary
        if failures:
            summary += "\n\n" + "\n".join(failures[:10])
        _close_progress(progress)
        progress = None
        _message(summary, error=bool(failures))
    except Exception:
        _close_progress(progress)
        _message(traceback.format_exc(), error=True)


def _collect_text_targets(selection):
    """Return the selected objects whose text can be read and replaced.

    Writer multi-selections expose an index access of text ranges; Impress and
    Draw expose shapes (single shape or an XShapes collection). Objects
    without text (images, empty cursors) are filtered out.
    """
    targets = []
    if selection is None:
        return targets

    def _usable(item):
        return (item is not None and hasattr(item, "getString")
                and (hasattr(item, "setString") or hasattr(item, "getText")))

    if hasattr(selection, "getCount") and hasattr(selection, "getByIndex"):
        try:
            count = selection.getCount()
        except Exception:
            count = 0
        for index in range(count):
            try:
                item = selection.getByIndex(index)
            except Exception:
                item = None
            if _usable(item):
                targets.append(item)
    elif _usable(selection):
        targets.append(selection)
    return targets


def _selection_candidates(doc):
    """Selection objects to try, most specific first.

    Writer normally exposes the selection through its controller; the document
    selection and the view cursor are fallbacks for text frames/tables and for
    builds where one of the earlier calls returns nothing usable.
    """
    candidates = []
    controller = None
    try:
        controller = doc.getCurrentController()
    except Exception:
        controller = None
    if controller is not None:
        try:
            selection = controller.getSelection()
        except Exception:
            selection = None
        if selection is not None:
            candidates.append(selection)
    try:
        selection = doc.getCurrentSelection()
    except Exception:
        selection = None
    if selection is not None and not candidates:
        candidates.append(selection)
    if controller is not None:
        try:
            cursor = controller.getViewCursor()
        except Exception:
            cursor = None
        if cursor is not None:
            candidates.append(cursor)
    return candidates


def _replace_target_text(target, translated_text):
    """Replace the text of a Writer range or a shape, with a fallback.

    setString is the direct path; insertString on the owning text with
    absorb=True covers objects that reject setString.
    """
    try:
        target.setString(translated_text)
        return True
    except Exception:
        pass
    try:
        target.getText().insertString(target, translated_text, True)
        return True
    except Exception:
        return False


def _translate_selected_in_place(doc):
    """Translate the selection of Writer / Impress / Draw documents in place."""
    progress = None
    try:
        targets = []
        for selection in _selection_candidates(doc):
            found = _collect_text_targets(selection)
            found = [target for target in found if str(target.getString()).strip()]
            if found:
                targets = found
                break
        if not targets:
            _message("No translatable selection found.\n"
                     "Document: %s\n"
                     "Select text in Writer, text inside a cell being edited "
                     "in Calc, or shapes/text in Impress and Draw, then run "
                     "Translate selected text again." % _document_kind(doc),
                     error=True)
            return

        translator = _ensure_translator()
        if translator is None:
            return

        total = len(targets)
        # items = (1-based display index, target, source text); the worker
        # thread reads only the text and carries the rest back untouched.
        jobs = [(index, target, str(target.getString()))
                for index, target in enumerate(targets, start=1)]

        try:
            progress = _create_progress_dialog(total)
        except Exception:
            progress = None

        if progress is not None:
            cancel_event, toolkit = progress[3], progress[1]
            dialog = progress[0]

            def pump():
                _pump_events(toolkit)
                if _ProgressListener is None:
                    # No listener support: detect a closed window by polling.
                    try:
                        if not dialog.isVisible():
                            cancel_event.set()
                    except Exception:
                        cancel_event.set()
        else:
            cancel_event, pump = threading.Event(), (lambda: None)

        translated_count = 0
        skipped = 0
        failures = []

        def handle_event(kind, index, item, result, error):
            nonlocal translated_count, skipped
            display_index, target, _source_text = item
            if kind == "start":
                _update_progress(
                    progress, display_index - 1, total,
                    "Translating %d/%d..." % (display_index, total))
                return
            if error is not None:
                failures.append("Item %d: %s" % (display_index, str(error)[:300]))
            elif str(result).strip():
                if _replace_target_text(target, result):
                    translated_count += 1
                else:
                    failures.append(
                        "Item %d: the selection could not be replaced in this document."
                        % display_index)
            else:
                skipped += 1
            _update_progress(
                progress, display_index, total,
                "Processed %d/%d..." % (display_index, total))

        def translate_item(item):
            return translator.translate(item[2])

        finished, cancelled = run_jobs(jobs, translate_item, handle_event,
                                      pump, cancel_event)

        _update_progress(progress, total, total, "Translation complete.")
        summary = (
            "Translated: %d\n"
            "Skipped (empty translation): %d\n"
            "Failed: %d"
            % (translated_count, skipped, len(failures))
        )
        if cancelled:
            summary = ("Cancelled: %d of %d items were completed; the remaining "
                       "items were not translated.\n\n" % (finished, total)) + summary
        if failures:
            summary += "\n\n" + "\n".join(failures[:10])
        summary += ("\n\nText was replaced in place. "
                    "Use Undo (Ctrl+Z) to restore the original.")
        _close_progress(progress)
        progress = None
        _message(summary, error=bool(failures))
    except Exception:
        _close_progress(progress)
        _message(traceback.format_exc(), error=True)

g_exportedScripts = (translate_selected, configure)

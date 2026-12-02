# -*- coding: utf-8 -*-
"""Classification helpers for the Calc selection routing (pure Python).

No UNO dependency, so the routing rules can be unit-tested outside
LibreOffice. `calc_translator.py` feeds these helpers with data taken from
the UNO objects at runtime.

Verified against the LibreOffice core sources (sc/source/ui/unoobj/viewuno.cxx,
sc/source/ui/app/transobj.cxx, editeng/source/editeng/impedit2.cxx and
editeng/source/editeng/editview.cxx):

- `ScTabViewObj::getSelection()` has no cell-edit branch: during in-cell
  editing it still reports the edited cell (a SheetCell object), so the
  selection object alone cannot distinguish the two single-cell cases.
- `ScTabViewObj::getTransferable()` returns the top shell's transferable:
  during cell editing the edit view's text-only transferable whose text is
  exactly the selected portion of the live cell text; otherwise a copy of
  the selected cells (ScTransferObj), which ALWAYS carries an
  `embed-source` flavor.
- `ScTabViewObj::insertTransferable()` during cell editing replaces the
  editor's current selection with the given transferable's text (EditView
  deletes the selection first and wraps the insert in an undo group).
"""


def probe_kind(mime_types, text):
    """Classify a Calc view transferable.

    Returns one of:
    - 'cells': a normal (non-editing) cell selection — the transferable is a
      copy of the cells, which always carries an embed-source flavor.
    - 'edit-selection': the cell editor is active and `text` is the selected
      portion of the live cell text.
    - 'edit-empty': no transferable, or the editor is active without any
      text selected.
    """
    if mime_types is None:
        return "edit-empty"
    for mime in mime_types:
        if str(mime).lower().startswith("application/x-openoffice-embed-source"):
            return "cells"
    if str(text or "").strip():
        return "edit-selection"
    return "edit-empty"


def is_shape_selection(selection):
    """True when the Calc selection is a drawing shape or shape collection."""
    if selection is None:
        return False
    try:
        if selection.supportsService("com.sun.star.drawing.Shape"):
            return True
    except Exception:
        return False
    if hasattr(selection, "getCount") and hasattr(selection, "getByIndex"):
        try:
            return (selection.getCount() > 0
                    and is_shape_selection(selection.getByIndex(0)))
        except Exception:
            return False
    return False

import unittest

from translator.selection_kind import is_shape_selection, probe_kind


EMBED = "application/x-openoffice-embed-source-xml;windows_formatname=\"Star Embed Source (XML)\""
TEXT = "text/plain;charset=utf-16"


class ProbeKindTests(unittest.TestCase):
    def test_cell_copy_always_wins_via_embed_source(self):
        # A copy of cells carries the embed-source flavor even when the copied
        # text equals anything else — this is the decisive edit-mode signal.
        self.assertEqual(probe_kind([EMBED, TEXT], "hello"), "cells")
        self.assertEqual(probe_kind([TEXT, EMBED], ""), "cells")

    def test_text_only_transferable_with_text_is_an_edit_selection(self):
        self.assertEqual(probe_kind([TEXT], "hello world"), "edit-selection")
        self.assertEqual(probe_kind(["text/rtf", TEXT], "hallo"), "edit-selection")

    def test_text_only_transferable_without_text_is_edit_empty(self):
        self.assertEqual(probe_kind([TEXT], ""), "edit-empty")
        self.assertEqual(probe_kind([TEXT], "   "), "edit-empty")
        self.assertEqual(probe_kind([], ""), "edit-empty")

    def test_no_transferable_is_edit_empty(self):
        self.assertEqual(probe_kind(None, ""), "edit-empty")
        self.assertEqual(probe_kind(None, "whatever"), "edit-empty")

    def test_mime_comparison_is_case_insensitive(self):
        self.assertEqual(probe_kind([EMBED.upper()], "x"), "cells")
        self.assertEqual(probe_kind([TEXT.upper()], "x"), "edit-selection")


class _FakeObject(object):
    def __init__(self, services, items=None):
        self._services = set(services)
        self._items = items

    def supportsService(self, name):
        return name in self._services

    def getCount(self):
        return len(self._items) if self._items is not None else 0

    def getByIndex(self, index):
        return self._items[index]


SHAPE = ("com.sun.star.drawing.Shape",)
CELL = ("com.sun.star.sheet.SheetCell",)


class IsShapeSelectionTests(unittest.TestCase):
    def test_none_is_not_a_shape(self):
        self.assertFalse(is_shape_selection(None))

    def test_single_shape(self):
        self.assertTrue(is_shape_selection(_FakeObject(SHAPE)))

    def test_shape_collection(self):
        shapes = _FakeObject(("com.sun.star.drawing.Shapes",),
                             items=[_FakeObject(SHAPE), _FakeObject(SHAPE)])
        self.assertTrue(is_shape_selection(shapes))

    def test_cells_are_not_shapes(self):
        self.assertFalse(is_shape_selection(_FakeObject(CELL)))
        ranges = _FakeObject(("com.sun.star.sheet.SheetCellRanges",),
                             items=[_FakeObject(CELL)])
        self.assertFalse(is_shape_selection(ranges))


if __name__ == "__main__":
    unittest.main()

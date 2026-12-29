"""The pages scroll inside the sheet panel, so a table must hand a vertical scroll on to it."""

import re
import unittest
from pathlib import Path

CSS = (Path(__file__).resolve().parents[1] / "docs/assets/sheet.css").read_text(encoding="utf-8")


def rule(selector):
    found = re.findall(r"^" + re.escape(selector) + r"\{([^}]*)\}", CSS, re.M)
    assert len(found) == 1, f"{selector}: {len(found)} rules"
    return dict(d.split(":", 1) for d in found[0].split(";") if d)


class SheetScroll(unittest.TestCase):
    def test_table_passes_vertical_scroll_to_the_sheet(self):
        # x contained (no accidental back-swipe), y chained
        self.assertEqual(rule(".sg-vp")["overscroll-behavior"], "contain auto")

    def test_table_that_fills_a_fixed_sheet_keeps_its_scroll(self):
        self.assertEqual(rule(".sh-panel.sh-fill")["overflow"], "hidden")
        self.assertEqual(rule(".sh-fill .sg-vp")["overscroll-behavior"], "contain")


if __name__ == "__main__":
    unittest.main()

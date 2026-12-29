"""The method page of a model with sized priors: what it calls better, and that the ODI page can be written from what is on file."""
import json
import unittest

try:
    from models.intl import method, method_sized
except ImportError:         # GitHub's runner has no numba
    method = method_sized = None


@unittest.skipIf(method_sized is None, "needs numba")
class Words(unittest.TestCase):
    def test_better_only_if_the_interval_leaves_out_zero(self):
        self.assertEqual([method_sized.word(dict(lo=a, hi=b)) for a, b in ((-2, -1), (-1, 1), (1, 2))], ["better", "no clear difference", "worse"])

    def test_the_evidence_quotes_the_confirmation(self):
        S = json.loads((method_sized.BACKTEST / "odi" / "sized.json").read_text())
        text = method_sized.evidence("odi", S, 9)
        self.assertIn(f"{S['matches']['two_way']['new']:.3f}", text)
        self.assertIn("two associates", text)
        self.assertNotIn("nan", text)

    def test_the_closing_price_is_not_said_to_be_beaten(self):
        self.assertIn("has not been shown to beat the closing price", method_sized.closing())
        self.assertEqual(method_sized.closing(method_sized.BACKTEST / "none.json"), "")

    def test_the_ipl_page_can_be_written_from_its_confirmation(self):
        from models.ipl import method as ipl
        S = json.loads(ipl.SIZED.read_text())
        text = ipl.evidence(S, 9) + ipl.weaknesses(S)
        self.assertIn(f"{S['context']['post_toss']['new']:.4f}", text)
        self.assertIn("Not shown to beat a coin", text)
        self.assertNotIn("nan", text)

    def test_the_drawing_in_is_told_only_where_it_was_done(self):
        self.assertEqual(method_sized.drawn_in({}, "the average man"), "")
        self.assertIn("batters to 0.85", method_sized.drawn_in({"narrowed": {"bat": 0.85}}, "the average man"))

    def test_lineup_text_reads_the_file_on_record(self):
        for key in ("odi", "test"):             # its rows for "all" gaps have no number to read: the page stopped on them in December 2026
            self.assertIn("of the eleven", method.lineup_text(key))


class Page(unittest.TestCase):
    def test_the_diagnostics_page_shows_the_run_on_unseen_matches_and_not_the_older_design(self):
        import json
        from models.intl import config
        try:
            from models.intl.diagnostics import confirmed
        except ImportError:                      # numba
            confirmed = None
        for key, names in (("odi", 3), ("test", 4)):
            d = json.loads((config.FORMATS[key].export / "diagnostics.json").read_text())
            self.assertNotIn("walkforward", d)
            self.assertNotIn("market", d)
            self.assertEqual(d["replay"]["label"], "in sample")
            C = d["confirmed"]
            self.assertEqual(len(C["rows"]), names)
            for r in C["rows"]:
                self.assertAlmostEqual(r["new"] - r["old"], r["diff"], places=4)
                self.assertTrue(r["lo"] < r["diff"] < r["hi"])
            self.assertEqual(sum(r["n"] for r in C["favourites"]), {"odi": C["decided"] - 10, "test": C["decided"]}[key])      # ten ODIs were tied
            if confirmed:
                self.assertEqual([r["name"] for r in confirmed(key)["rows"]], [r["name"] for r in C["rows"]])


if __name__ == "__main__":
    unittest.main()

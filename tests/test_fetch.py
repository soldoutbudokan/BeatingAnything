"""What a download may leave behind (models/fetch.py)."""
import io
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from models import fetch

PAGE = b"<!DOCTYPE html>\n<html><title>One moment, please...</title></html>"


def archive():
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        z.writestr("1.json", "{}")
    return b.getvalue()


class Fetch(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.dir, self.waited = Path(t.name), []

    def run_with(self, replies, name):
        replies = iter(replies)
        with mock.patch.object(fetch.urllib.request, "urlretrieve", lambda url, p: Path(p).write_bytes(next(replies))), mock.patch("builtins.print"):
            return fetch.fetch("https://x.test/" + name, self.dir / name, waits=(1, 2), sleep=self.waited.append)

    def test_a_page_is_asked_for_again_and_never_kept(self):
        p = self.run_with([PAGE, archive()], "a.zip")
        self.assertTrue(zipfile.is_zipfile(p))
        self.assertEqual(self.waited, [1])
        self.assertEqual([x.name for x in self.dir.iterdir()], ["a.zip"])

    def test_the_old_file_outlives_a_failed_download(self):
        for name, old in (("a.zip", archive()), ("people.csv", b"identifier,name\n1,A\n")):
            (self.dir / name).write_bytes(old)
            self.waited.clear()
            with self.assertRaises(RuntimeError):
                self.run_with([PAGE] * 3, name)
            self.assertEqual((self.dir / name).read_bytes(), old)
            self.assertEqual(self.waited, [1, 2])

    def test_half_an_archive_is_no_archive(self):
        with self.assertRaises(RuntimeError):
            self.run_with([archive()[:40]] * 3, "a.zip")
        self.assertEqual(list(self.dir.iterdir()), [])


if __name__ == "__main__":
    unittest.main()

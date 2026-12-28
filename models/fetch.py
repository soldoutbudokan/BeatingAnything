"""Downloads that check what came. Cricsheet's front end now and then answers with a page that says "One moment, please" and the status 200 in place
of the file; taken for the archive, it would stop a build half-way, or sit in the cache for the next one."""
# %% imports
import time
import urllib.request
import zipfile
from pathlib import Path


def is_page(path):
    """Whether a file is a web page and not data."""
    with open(path, "rb") as fh:
        head = fh.read(512).lstrip().lower()
    return head.startswith((b"<!doctype html", b"<html"))


def good(path, name):
    """Whether what came can be the file that was asked for: whole, if it is an archive, and never a web page."""
    if not path.stat().st_size or is_page(path):
        return False
    return zipfile.is_zipfile(path) if name.endswith(".zip") else True


def fetch(url, path, waits=(60, 180, 600), sleep=time.sleep):
    """Save a url as `path`, which only ever holds a file that passed `good`; an older one stays until then. The server is asked again after each of
    `waits` seconds, no more often."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(path.name + ".part")
    try:
        for wait in (*waits, None):
            urllib.request.urlretrieve(url, part)
            if good(part, path.name):
                part.replace(path)
                return path
            if wait is not None:
                print(f"[download] {url}: a web page came, not the file; asking again in {wait} seconds", flush=True)
                sleep(wait)
    finally:
        part.unlink(missing_ok=True)
    raise RuntimeError(f"{url} sent a web page in place of the file {len(waits) + 1} times")

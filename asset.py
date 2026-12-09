# Default asset type
import os


def cstr(raw):
    """Decode a NUL-terminated name field. Bytes after the first NUL are ignored:
    the desk leaves leftovers from longer, older names there."""
    return raw.split(b"\0", 1)[0].decode("latin-1").strip()


class Asset:
    def __init__(self, name, filename, path):
        self.name = name
        self.filename = filename
        self.path = os.path.normpath(path)
        # Which mixer family the file came from ("qu" / "sq"), set by the reader.
        # Used to pick the field map in formats/<mixer>/<kind>.json
        self.mixer = None

    def __str__(self):
        return f"Name: {self.name}, Filename: {self.filename}, Path: {self.path}"

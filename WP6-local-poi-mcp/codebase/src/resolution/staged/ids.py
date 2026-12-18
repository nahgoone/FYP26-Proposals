"""Place IDs for new places.

RandomIds is the default and makes the same kind of ID as the existing
exact-ID resolver ("poi_" + 32 hex digits). RepeatableIds makes the same IDs
on every run (poi_0001, poi_0002, ...) so that checks and evaluation runs can
be compared byte for byte.
"""

from uuid import uuid4


class RandomIds:
    def new_place_id(self):
        return "poi_" + uuid4().hex

    def mark(self):
        return None

    def restore(self, mark):
        pass


class RepeatableIds:
    def __init__(self, prefix="poi_", start=1, width=4):
        self.prefix, self.next, self.width = prefix, start, width

    def new_place_id(self):
        poi_id = f"{self.prefix}{self.next:0{self.width}d}"
        self.next += 1
        return poi_id

    def mark(self):
        """Where the counter stands, so a batch that is not saved can give its IDs back."""
        return self.next

    def restore(self, mark):
        if mark is not None:
            self.next = mark

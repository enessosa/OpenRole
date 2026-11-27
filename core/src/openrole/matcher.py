"""Matches roles against a user's filters; rules in docs/phases/2. Specification.md#filter-rules."""

import re
import unicodedata
from dataclasses import dataclass

from openrole.config import Filters

TRANSLITERATION = str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue", "ß": "ss"})
SEPARATORS = re.compile(r"[-/_]")


def normalize(text: str) -> str:
    """NFKC, casefold, ä→ae ö→oe ü→ue ß→ss, - / _ as space, repeated spaces as one."""
    text = unicodedata.normalize("NFKC", text).casefold().translate(TRANSLITERATION)
    return " ".join(SEPARATORS.sub(" ", text).split())


def contains_any(text: str, keywords: tuple[str, ...]) -> bool:
    """True if a keyword is a substring of the text; an empty list does not restrict."""
    return not keywords or any(keyword in text for keyword in keywords)


@dataclass(frozen=True)
class Matcher:
    """A user's filters with normalized keywords (normalized once, not per role)."""

    title_any: tuple[str, ...]
    title_also_any: tuple[str, ...]
    location_any: tuple[str, ...]

    @classmethod
    def from_filters(cls, filters: Filters) -> Matcher:
        def prepared(keywords: list[str]) -> tuple[str, ...]:
            return tuple(n for n in (normalize(k) for k in keywords) if n)

        return cls(
            prepared(filters.title_any),
            prepared(filters.title_also_any),
            prepared(filters.location_any),
        )

    def matches(self, title: str, location: str | None) -> bool:
        """All non-empty lists must match; a role without location fails a location filter."""
        title = normalize(title)
        if not contains_any(title, self.title_any):
            return False
        if not contains_any(title, self.title_also_any):
            return False
        if not self.location_any:
            return True
        return location is not None and contains_any(normalize(location), self.location_any)

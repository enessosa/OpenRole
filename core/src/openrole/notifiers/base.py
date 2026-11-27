"""The notifier interface every channel implements."""

from dataclasses import dataclass
from typing import Protocol

from openrole.config import User


@dataclass(frozen=True)
class Match:
    """One role to tell a user about."""

    company: str
    title: str
    url: str


class Notifier(Protocol):
    def send(self, user: User, matches: list[Match]) -> None:
        """Deliver all matches to the user at once; raises if delivery failed."""
        ...

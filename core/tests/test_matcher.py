import pytest

from openrole.config import Filters
from openrole.matcher import Matcher, normalize

USER_B = Filters(
    title_any=["Werkstudent", "Working Student"],
    title_also_any=[
        "Projekt", "Prozess", "Process", "Qualität", "Quality", "Abweichung", "Einkauf",
        "Beschaffung", "Procurement", "Logistik", "Supply Chain", "Disposition", "Produktion",
        "Fabrikplanung", "Industrial Engineering", "Industrialisierung", "Lean",
        "Technischer Vertrieb", "Technical Sales", "Controlling",
    ],
    location_any=["München"],
)  # fmt: skip


@pytest.mark.parametrize(
    ("title", "location", "expected"),
    [
        ("Werkstudent Qualitätssicherung (all genders)", "München", True),
        ("Werkstudentin Supply-Chain-Management", "München", True),
        ("WERKSTUDENT Einkauf", "Muenchen", True),
        ("Werkstudent Software Development", "München", False),
        ("Werkstudent im operativen Einkauf", "Memmingen", False),
        ("Praktikant Logistik", "München", False),
        ("Werkstudent Projektmanagement", None, False),
        ("People & Culture Processes & Systems Werkstudent", "München", True),
    ],
)
def test_specification_table(title: str, location: str | None, expected: bool) -> None:
    assert Matcher.from_filters(USER_B).matches(title, location) is expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("München", "muenchen"),
        ("STRASSE Straße", "strasse strasse"),
        ("Supply-Chain/Logistik_Team", "supply chain logistik team"),
        ("  viele   Leerzeichen ", "viele leerzeichen"),
        ("München", "muenchen"),
        ("münchen_ger", "muenchen ger"),
    ],
)
def test_normalize(text: str, expected: str) -> None:
    assert normalize(text) == expected


@pytest.mark.parametrize(
    "title", ["Werkstudentin", "Werkstudent/-in", "Werkstudent:in", "Werkstudent*in"]
)
def test_gender_forms_match_the_stem(title: str) -> None:
    assert Matcher.from_filters(Filters(title_any=["Werkstudent"])).matches(title, None)


def test_werkstudierende_needs_its_own_stem() -> None:
    title = "Werkstudierende Einkauf"
    assert not Matcher.from_filters(Filters(title_any=["Werkstudent"])).matches(title, None)
    assert Matcher.from_filters(Filters(title_any=["Werkstudier"])).matches(title, None)


def test_empty_filters_match_everything() -> None:
    assert Matcher.from_filters(Filters()).matches("Anything", None)


def test_keyword_is_substring_of_compound() -> None:
    matcher = Matcher.from_filters(Filters(title_any=["Projekt"]))
    assert matcher.matches("Werkstudent Multiprojektmanagement", None)

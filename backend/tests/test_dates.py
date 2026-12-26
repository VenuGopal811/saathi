from datetime import date

import pytest

from dates import resolve_due

SATURDAY = date(2026, 12, 26)


@pytest.mark.parametrize(
    ("phrase", "expected"),
    [
        ("today", date(2026, 12, 26)),
        ("kal tak", date(2026, 12, 27)),
        ("कल तक", date(2026, 12, 27)),
        ("tomorrow", date(2026, 12, 27)),
        ("day after tomorrow", date(2026, 12, 28)),
        ("parso", date(2026, 12, 28)),
        ("परसों", date(2026, 12, 28)),
        ("Monday", date(2026, 12, 28)),
        ("सोमवार को", date(2026, 12, 28)),
        ("shukrawar", date(2027, 1, 1)),
        ("saturday", date(2027, 1, 2)),
        ("in 3 days", date(2026, 12, 29)),
        ("5 दिन में", date(2026, 12, 31)),
        ("in 2 weeks", date(2027, 1, 9)),
        ("end of month", date(2026, 12, 31)),
        ("5 January", date(2027, 1, 5)),
        ("28 Dec", date(2026, 12, 28)),
        ("29 February", date(2028, 2, 29)),
        ("5 January 2027", date(2027, 1, 5)),
        ("5th", date(2027, 1, 5)),
        ("2027-01-05", date(2027, 1, 5)),
        ("05/01/2027", date(2027, 1, 5)),
        ("31/02/2027", None),
        ("5 kilo chawal lana hai", None),
        ("jaldi", None),
        ("", None),
        (None, None),
    ],
)
def test_resolve_due(phrase, expected):
    assert resolve_due(phrase, SATURDAY) == expected

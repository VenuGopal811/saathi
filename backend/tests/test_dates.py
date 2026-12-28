from datetime import date

import pytest

from dates import in_words, resolve_due, settle_kal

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


def test_in_words():
    days = [date(2026, 12, 23), date(2026, 12, 25), SATURDAY, date(2026, 12, 27)]
    assert [in_words(day, SATURDAY) for day in days] == [
        "was due 3 days ago",
        "was due yesterday",
        "due today",
        "due tomorrow",
    ]
    assert in_words(date(2027, 1, 1), SATURDAY) == "due on Friday"
    assert in_words(date(2027, 1, 2), SATURDAY) == "due on 2 January"


@pytest.mark.parametrize(
    ("said", "expected"),
    [
        ("कल तक बिल भरना है, पिछली बार रह गया था", date(2026, 12, 27)),
        ("कल डॉक्टर के पास जाऊँगी, पिछली बार नहीं जा पाई", date(2026, 12, 27)),
        ("कल तक नहीं भरा तो line कट जाएगी", date(2026, 12, 27)),
        ("कल school में meeting रखी गई है, leave लेनी है", date(2026, 12, 27)),
        ("कल की ticket नहीं मिली, hotel book करना है", date(2026, 12, 27)),
        ("कल गया जाना है, दी को भी बताना है", date(2026, 12, 27)),  # a town and a sister
        ("मुझे कल छुट्टी चाहिए थी", date(2026, 12, 27)),
        ("मुझे कल तक ticket book करनी थी, पता नहीं कैसे करते हैं", date(2026, 12, 27)),
        ("कल बिल भरना था, रह गया", date(2026, 12, 25)),
        ("मैं भूल गई, बिल भरना था कल।", date(2026, 12, 25)),
        ("परसों fees भरनी चाहिए थी, नहीं भरी", date(2026, 12, 24)),
        ("मुझे कल पासपोर्ट renew करवाना था, आज करवाना है", SATURDAY),
        ("दोस्त को sorry बोलना है, कल पार्टी में नहीं आ पाई", None),
        ("कल बुखार था इसलिए office नहीं गई, mail लिखना है", None),
        ("कल रात से पानी नहीं आ रहा है, शिकायत करनी है", None),
        ("दवाई लानी है, खत्म हो गई कल", None),
    ],
)
def test_kal_is_yesterday_or_tomorrow(said, expected):
    assert resolve_due(settle_kal(said, SATURDAY), SATURDAY) == expected

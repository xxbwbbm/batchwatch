from datetime import date

import pytest

from batchwatch.holidays import holidays, nearby_holiday


@pytest.mark.parametrize(
    "day, name",
    [
        (date(2001, 5, 28), "Memorial Day"),
        (date(2021, 5, 31), "Memorial Day"),  # the last Monday can be the 31st
        (date(2001, 9, 3), "Labor Day"),
        (date(2001, 11, 22), "Thanksgiving"),
        (date(2024, 1, 15), "Martin Luther King Jr. Day"),
    ],
)
def test_known_dates(day, name):
    assert holidays(day.year)[day] == name


def test_long_weekend_counts_as_near():
    assert nearby_holiday(date(2001, 5, 26)) == "Memorial Day"
    assert nearby_holiday(date(2001, 5, 14)) is None


def test_year_end_looks_into_the_next_year():
    assert nearby_holiday(date(2001, 12, 31)) == "New Year's Day"


def test_juneteenth_only_since_it_became_a_holiday():
    assert nearby_holiday(date(2001, 6, 19)) is None
    assert nearby_holiday(date(2022, 6, 19)) == "Juneteenth"

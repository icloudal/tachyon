from datetime import date, datetime

import pytest
from django.utils import timezone

from ui import timerange

TZ = timezone.get_default_timezone()
NOW = datetime(2026, 12, 19, 14, 35, tzinfo=TZ)


def test_default_is_30_days_including_today():
    r, err = timerange.resolve({}, NOW)
    assert err is None and r.key == "30"
    assert r.start == datetime(2026, 11, 20, tzinfo=TZ) and r.end == NOW
    assert r.bucket == "day" and len(timerange.buckets(r)) == 30


def test_24h_uses_hours():
    r, _ = timerange.resolve({"period": "24h"}, NOW)
    b = timerange.buckets(r)
    assert r.bucket == "hour" and len(b) == 24
    assert b[-1][0] == datetime(2026, 12, 19, 14, tzinfo=TZ)


def test_90_days_uses_days_long_custom_uses_weeks():
    r, _ = timerange.resolve({"period": "90"}, NOW)
    assert r.bucket == "day" and len(timerange.buckets(r)) == 90
    r, _ = timerange.resolve({"period": "custom", "from": "2026-01-01", "to": "2026-12-19"}, NOW)
    b = timerange.buckets(r)
    assert r.bucket == "week" and len(b) == 51
    assert b[0][0] == r.start and b[-1][1] >= NOW


def test_custom_range():
    r, err = timerange.resolve({"period": "custom", "from": "2026-12-01", "to": "2026-12-10"}, NOW)
    assert err is None and r.key == "custom"
    assert r.start == datetime(2026, 12, 1, tzinfo=TZ) and r.end == datetime(2026, 12, 11, tzinfo=TZ)
    assert len(timerange.buckets(r)) == 10
    assert r.first == date(2026, 12, 1) and r.last == date(2026, 12, 10)


def test_custom_range_ending_today_stops_now():
    r, _ = timerange.resolve({"period": "custom", "from": "2026-12-18", "to": "2026-12-19"}, NOW)
    assert r.end == NOW


@pytest.mark.parametrize(
    "first,last",
    [
        ("2026-12-10", "2026-12-01"),  # the wrong way round
        ("2026-12-01", "2027-01-05"),  # future
        ("2025-01-01", "2026-12-01"),  # longer than a year
        ("x", "2026-12-01"),
        ("2026-02-30", "2026-03-01"),
        ("", ""),
    ],
)
def test_bad_custom_range_falls_back(first, last):
    r, err = timerange.resolve({"period": "custom", "from": first, "to": last}, NOW)
    assert err and r.key == timerange.DEFAULT


def test_unknown_key_falls_back_silently():
    r, err = timerange.resolve({"period": "<script>"}, NOW)
    assert r.key == timerange.DEFAULT and err is None


def test_previous_period_has_same_length():
    r, _ = timerange.resolve({"period": "7"}, NOW)
    assert r.end - r.start == r.prev_end - r.prev_start and r.prev_end == r.start

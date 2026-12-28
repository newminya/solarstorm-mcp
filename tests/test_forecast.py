"""Offline regression tests for issue #1."""
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import server  # noqa: E402

start = datetime(2026, 11, 30, tzinfo=timezone.utc)


def forecast(rows, now=start + timedelta(minutes=31, seconds=56)):
    feed = [["time_tag", "kp", "observed", "noaa_scale"]]
    for hour, kp, status in rows:
        stamp = start + timedelta(hours=hour)
        feed.append([stamp.strftime("%Y-%m-%d %H:%M:%S"), str(kp), status, None])
    clock = Mock(wraps=datetime)
    clock.now.return_value = now
    with patch.object(server, "datetime", clock), patch.object(server, "_fetch", return_value=feed):
        return server.get_aurora_visibility(64), server.get_kp_forecast_3day()["days"]


def test_forecast_days_takes_the_daily_maximum():
    rows = [(h, 5.67 if h == 3 else 2, "predicted") for h in range(0, 72, 3)]
    _, days = forecast(rows)
    assert [d["max_kp"] for d in days] == [5.67, 2, 2]
    assert all(d["level"] == server._level(d["max_kp"]) for d in days)


def test_forecast_days_caps_at_three():
    _, days = forecast([(h, 3, "predicted") for h in range(0, 120, 3)])
    assert len(days) == 3


def test_observed_points_are_excluded_from_forecasts():
    rows = [(h, 2, "predicted") for h in range(0, 25, 3)]
    result, _ = forecast(rows + [(3, 9, "observed")])
    assert result["forecast_max_kp_24h"] == 2


def test_next24_max_ignores_points_beyond_the_window():
    rows = [(h, 2, "predicted") for h in range(0, 24, 3)]
    result, _ = forecast(rows + [(-3, 9, "predicted"), (24, 9, "predicted")], start)
    assert result["forecast_max_kp_24h"] == 2


def test_next24_max_is_none_without_usable_points():
    result, _ = forecast([(0, 9, "observed")])
    assert result["forecast_max_kp_24h"] is None


class ForecastTests(unittest.TestCase):
    def test_missing_day(self):
        rows = [(-3, 2, "observed")] + [(h, 1.67, "predicted") for h in range(24, 73, 3)]
        result, days = forecast(rows)
        self.assertIsNone(result["visible_tonight"])
        self.assertIsNone(result["forecast_max_kp_24h"])
        self.assertEqual((result["blocks_found"], result["blocks_expected"]), (1, 9))
        self.assertEqual([d["date"] for d in days], ["2026-11-30", "2026-12-01", "2026-12-02"])
        self.assertEqual([d["blocks_found"] for d in days], [0, 8, 8])
        self.assertIsNone(days[0]["max_kp"])
        self.assertIsNone(days[0]["level"])
        self.assertEqual(days[1]["max_kp"], 1.67)

    def test_complete(self):
        result, days = forecast([(0, 3, "estimated")] +
                                [(h, 1.67, "predicted") for h in range(3, 72, 3)])
        self.assertIs(result["visible_tonight"], True)
        self.assertEqual(result["forecast_max_kp_24h"], 3)
        self.assertEqual(days[0]["level"], "moderate")

    def test_exact_boundary(self):
        result, _ = forecast([(h, 1, "predicted") for h in range(0, 24, 3)], start)
        self.assertIs(result["visible_tonight"], False)
        self.assertEqual(result["blocks_expected"], 8)

    def test_duplicate_cannot_fill_gap(self):
        rows = [(h, 1, "predicted") for h in (0, 3, 6, 6, 12, 15, 18, 21, 24)]
        result, days = forecast(rows + [(9, 3, "observed")])
        self.assertIsNone(result["visible_tonight"])
        self.assertEqual(days[0]["blocks_found"], 7)
        self.assertIsNone(days[0]["max_kp"])

    def test_berlin_midnight(self):
        _, days = forecast([(h, 1, "predicted") for h in range(-3, 72, 3)],
                           start - timedelta(minutes=30))
        self.assertEqual(days[0]["date"], "2026-11-30")
        self.assertEqual(days[0]["blocks_expected"], 8)

    def test_empty(self):
        result, days = forecast([])
        self.assertFalse(result["complete"])
        self.assertIsNone(result["visible_tonight"])
        self.assertEqual([d["blocks_found"] for d in days], [0, 0, 0])

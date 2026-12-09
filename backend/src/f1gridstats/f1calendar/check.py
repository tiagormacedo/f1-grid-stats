"""
Check whether an F1 race took place last weekend.

Console script: f1calendar-check. Inside GitHub Actions it writes
should_run=true|false to $GITHUB_OUTPUT; elsewhere it just prints.
"""

import os
import yaml

from datetime import date, datetime, timedelta, timezone
from importlib import resources


_CALENDAR = resources.files("f1gridstats.calendar") / "data" / "f1-calendar.yml"


def load_race_dates() -> set[date]:
    """Load and validate the packaged race calendar (UTC dates, YYYY-MM-DD)."""
    calendar = yaml.safe_load(_CALENDAR.read_text(encoding="utf-8"))
    race_dates = {date.fromisoformat(r["date"]) for r in calendar["races"]}
    if not race_dates:
        raise ValueError("f1-calendar.yml has no race dates — update it for the new season")
    return race_dates


def race_last_weekend(race_dates: set[date], today: date) -> bool:
    """True if a race fell on the most recent Saturday or Sunday before `today`."""
    days_to_sat = (today.weekday() - 5) % 7
    days_to_sun = (today.weekday() - 6) % 7
    return bool({today - timedelta(days=days_to_sat),
                 today - timedelta(days=days_to_sun)} & race_dates)


def main() -> int:
    today = datetime.now(timezone.utc).date()
    happened = race_last_weekend(load_race_dates(), today)
    if out_path := os.environ.get("GITHUB_OUTPUT"):
        with open(out_path, "a", encoding="utf-8") as fh:
            fh.write(f"should_run={str(happened).lower()}\n")
    print(f"Race last weekend: {happened}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

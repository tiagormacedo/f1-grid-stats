"""Race-weekend calendar checking for the scheduled CSV pipeline.

The calendar data ships as package data: calendar/data/f1-calendar.yml
(included via [tool.setuptools.package-data]).
"""

from f1gridstats.calendar.check import main, race_last_weekend

__all__ = ["main", "race_last_weekend"]

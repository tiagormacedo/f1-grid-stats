import os

import pytest

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(os.environ.get("F1_LIVE_TESTS") != "1",
                       reason="set F1_LIVE_TESTS=1 to run live API smoke test"),
]

def test_season_data_smoke():
    from f1gridstats.averages import SeasonData
    sd = SeasonData(2023)
    assert len(sd.rounds) >= 20
    assert sd.sprint_rounds
    assert ("gp", 1) in sd.last_entrant and sd.last_entrant[("gp", 1)] >= 20

def test_standings_smoke():
    from f1gridstats.standings import driver_standings
    rows = driver_standings(2023)
    assert rows and all({"id", "name", "points"} <= set(r) for r in rows)

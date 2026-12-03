import pytest
from f1gridstats import standings


def _freeze_year(monkeypatch, year):
    monkeypatch.setattr(
        standings, "datetime",
        type("Date", (), {"now": staticmethod(lambda tz: type("Now", (), {"year": year})())}),
    )

def test_driver_standings_maps_records_and_uses_current_year_cache_policy(monkeypatch):
    _freeze_year(monkeypatch, 2025)
    calls = []
    def get(slug, params, **kwargs):
        calls.append((slug, params, kwargs))
        return {"MRData": {"total": "2", "StandingsTable": {"StandingsLists": [
            {"DriverStandings": [
                {"Driver": {"driverId": "one", "givenName": "Ada", "familyName": "Racer"}, "points": "22.5"},
                {"Driver": {"driverId": "two", "givenName": "Max", "familyName": "Speed"}, "points": "0"},
            ]}
        ]}}}
    monkeypatch.setattr(standings, "ergast_get", get)
    assert standings.driver_standings(2024) == [
        {"id": "one", "name": "Ada Racer", "points": 22.5},
        {"id": "two", "name": "Max Speed", "points": 0.0},
    ]
    assert calls == [("2024/driverstandings.json", {"limit": 100},
                      {"use_cache": True, "valid": standings._valid_standings})]


@pytest.mark.parametrize("now_year, expected", [(2024, False), (2025, True)])
def test_driver_standings_cache_policy_both_branches(monkeypatch, now_year, expected):
    _freeze_year(monkeypatch, now_year)
    captured = {}
    monkeypatch.setattr(standings, "ergast_get",
                        lambda slug, params, **kw: captured.update(kw) or {"MRData": {"total": "0", "StandingsTable": {}}})
    standings.driver_standings(2024)
    assert captured["use_cache"] is expected


def test_driver_standings_empty_lists_return_empty(monkeypatch):
    monkeypatch.setattr(standings, "ergast_get", lambda *a, **k: {"MRData": {"StandingsTable": {}}})
    assert standings.driver_standings(2020) == []


@pytest.mark.parametrize("records", [
    [{"DriverStandings": [{"Driver": {}, "points": "1"}]}],
    [{"DriverStandings": [{"Driver": {"driverId": "x", "givenName": "A", "familyName": "B"}, "points": "bad"}]}],
])
def test_driver_standings_rejects_malformed_entries(monkeypatch, records):
    monkeypatch.setattr(standings, "ergast_get", lambda *a, **k: {"MRData": {"StandingsTable": {"StandingsLists": records}}})
    with pytest.raises(RuntimeError, match="Unexpected data format"):
        standings.driver_standings(2020)


def test_valid_standings_checks_response_shape():
    assert standings._valid_standings({"MRData": {"StandingsTable": {}}})
    assert not standings._valid_standings({"MRData": {"RaceTable": {}}})


def test_driver_standings_rejects_truncated_response(monkeypatch):
    monkeypatch.setattr(standings, "ergast_get", lambda *a, **k: {
        "MRData": {"total": "3", "StandingsTable": {"StandingsLists": [
            {"DriverStandings": [
                {"Driver": {"driverId": "a", "givenName": "A", "familyName": "B"}, "points": "1"},
                {"Driver": {"driverId": "c", "givenName": "C", "familyName": "D"}, "points": "2"},
            ]}
        ]}}})
    with pytest.raises(RuntimeError, match="truncated"):
        standings.driver_standings(2020)

from collections import defaultdict

import pytest
import requests
from f1gridstats import averages


def result(position, status="Finished", driver="x"):
    return {"positionText": str(position), "status": status, "Driver": {"driverId": driver}}


def season(gp=None, sprint=None, rounds=(1, 2), last=None):
    sd = object.__new__(averages.SeasonData)
    sd.rounds = list(rounds)
    sd.gp = defaultdict(dict, gp or {})
    sd.sprint = defaultdict(dict, sprint or {})
    sd.last_entrant = last or {}
    return sd


@pytest.mark.parametrize("value, expected", [("1", True), ("22", True), ("R", False), ("1st", False), ("", False)])
def test_is_classified_requires_numeric_position_text(value, expected):
    assert averages.is_classified({"positionText": value, "status": "Finished"}) is expected


@pytest.mark.parametrize("status", ["Disqualified", "Excluded", "disqualified by stewards"])
def test_disqualified_or_excluded_is_not_classified(status):
    assert not averages.is_classified({"positionText": "1", "status": status})


def test_average_position_flat_and_per_weekend_have_distinct_weighting():
    sd = season(gp={1: {"x": result(1)}, 2: {"x": result(10)}},
                sprint={1: {"x": result(10)}}, rounds=(1, 2))
    assert averages.average_position(sd, "x", include_sprints=True) == pytest.approx(7)
    assert averages.average_position(sd, "x", include_sprints=True, per_weekend=True) == pytest.approx(7.75)


def test_missing_and_unclassified_results_are_ignored_unless_punished():
    sd = season(gp={1: {"x": result("R", "Retired")}, 2: {"x": result(2)}},
                last={("gp", 1): 8, ("gp", 2): 9})
    assert averages.average_position(sd, "x", include_sprints=False) == 2
    assert averages.average_position(sd, "x", include_sprints=False, punish=True) == pytest.approx(5.5)


def test_punishment_uses_separate_last_entrant_counts_and_can_ignore_sprints():
    sd = season(gp={1: {"x": result("R", "Retired")}},
                sprint={1: {"x": result("R", "Retired")}}, rounds=(1,),
                last={("gp", 1): 19, ("sprint", 1): 10})
    assert averages.average_position(sd, "x", punish=True) == pytest.approx(15.5)
    assert averages.average_position(sd, "x", punish=True, include_sprints=False) == 20


def test_no_countable_entries_and_fmt():
    sd = season()
    assert averages.average_position(sd, "x") is None
    assert averages.fmt(None) == "-"
    assert averages.fmt(2.345) == "2.35"


def test_paged_handles_page_boundary_and_malformed_empty_page(monkeypatch):
    pages = [
        {"MRData": {"total": "2", "RaceTable": {"Races": [{"round": "1", "Results": [result(1)]}]} }},
        {"MRData": {"total": "2", "RaceTable": {"Races": [{"round": "2", "Results": [result(2)]}]} }},
    ]
    monkeypatch.setattr(averages, "ergast_get", lambda *a, **k: pages.pop(0))
    assert averages.SeasonData._paged(2020, "results", "Results") == [(1, result(1)), (2, result(2))]

    monkeypatch.setattr(averages, "ergast_get", lambda *a, **k: {"MRData": {"total": "2", "RaceTable": {"Races": []}}})
    with pytest.raises(RuntimeError, match="empty page"):
        averages.SeasonData._paged(2020, "results", "Results")


def test_paged_handles_race_results_straddling_pages(monkeypatch):
    pages = [
        {"MRData": {"total": "4", "RaceTable": {"Races": [
            {"round": "1", "Results": [result(1), result(2)]}]}}},
        {"MRData": {"total": "4", "RaceTable": {"Races": [
            {"round": "1", "Results": [result(3)]},
            {"round": "2", "Results": [result(4)]}]}}},
    ]
    monkeypatch.setattr(averages, "ergast_get", lambda *a, **k: pages.pop(0))
    assert averages.SeasonData._paged(2020, "results", "Results") == [
        (1, result(1)), (1, result(2)), (1, result(3)), (2, result(4)),
    ]


def test_sprints_fall_back_to_round_requests(monkeypatch):
    sd = object.__new__(averages.SeasonData)
    sd.year, sd.sprint_rounds, sd._use_cache = 2023, {2, 4}, True
    calls = []

    def get(slug, *args, **kwargs):
        calls.append(slug)
        if slug.endswith("/sprint.json"):
            return {"MRData": {"RaceTable": {"Races": [{"round": slug.split("/")[1], "SprintResults": [result(1)]}]}}}
        raise RuntimeError("batch endpoint unavailable")

    monkeypatch.setattr(averages, "ergast_get", get)
    assert [rnd for rnd, _ in sd._sprints()] == [2, 4]
    assert calls == ["2023/sprint.json", "2023/2/sprint.json", "2023/4/sprint.json"]


def test_season_table_builds_headers_rows_and_errors_without_standings(monkeypatch):
    sd = season(gp={1: {"x": result(3)}})
    monkeypatch.setattr(averages, "driver_standings", lambda _: [{"id": "x", "name": "A Driver", "points": 12.5}])
    monkeypatch.setattr(averages, "SeasonData", lambda _: sd)
    headers, rows = averages.season_table(2020)
    assert headers == ["Driver", "Points", "Avg", "PAvg", "Races #"]
    assert rows == [["A Driver", "12.5", "3.00", "3.00", "1"]]
    monkeypatch.setattr(averages, "driver_standings", lambda _: [])
    with pytest.raises(RuntimeError, match="No drivers"):
        averages.season_table(2020)


def test_season_table_sprint_era_metrics(monkeypatch):
    sd = season(gp={1: {"x": result(3)}, 2: {"x": result(5)}},
                sprint={1: {"x": result(6)}},
                last={("gp", 1): 20, ("gp", 2): 20, ("sprint", 1): 20})
    monkeypatch.setattr(averages, "driver_standings",
                        lambda _: [{"id": "x", "name": "A Driver", "points": 25}])
    monkeypatch.setattr(averages, "SeasonData", lambda _: sd)
    headers, rows = averages.season_table(2024)
    assert headers == ["Driver", "Points", "AvgGP", "AvgWknd", "AvgAll",
                       "PAvgGP", "PAvgWknd", "PAvgAll", "Races #"]
    # AvgGP mean(3,5)=4; AvgWknd mean(4.5,5)=4.75; AvgAll mean(3,6,5)=4.67;
    # punish adds nothing here (all classified); Races # counts GP entries.
    assert rows == [["A Driver", "25", "4.00", "4.75", "4.67",
                     "4.00", "4.75", "4.67", "2"]]


def _schedule_payload(rounds, sprint_rounds=()):
    races = [{"round": str(r)} for r in rounds]
    for r in sprint_rounds:
        races[r - 1]["Sprint"] = {"date": "2023-05-06"}
    return {"MRData": {"total": str(len(races)), "RaceTable": {"Races": races}}}


def _results_payload(entries, key="Results"):
    by_round = defaultdict(list)
    for rnd, res in entries:
        by_round[rnd].append(res)
    races = [{"round": str(r), key: v} for r, v in sorted(by_round.items())]
    return {"MRData": {"total": str(sum(len(v) for v in by_round.values())),
                       "RaceTable": {"Races": races}}}


def test_season_data_parses_schedule_results_sprints_and_last_entrant(monkeypatch):
    calls = []
    dns = {"positionText": "W", "status": "DNS", "Driver": {"driverId": "z"}}
    def get(slug, params=None, use_cache=True, valid=None):
        calls.append(slug)
        if slug == "2023.json":
            return _schedule_payload([1, 2], sprint_rounds=[2])
        if slug == "2023/results.json":
            return _results_payload([(1, result(1, driver="x")), (1, result(2, driver="y")),
                                     (1, dns), (2, result(1, driver="x"))])
        if slug == "2023/sprint.json":
            return _results_payload([(2, result(1, driver="x"))], key="SprintResults")
        raise AssertionError(f"unexpected slug {slug}")
    monkeypatch.setattr(averages, "ergast_get", get)
    sd = averages.SeasonData(2023)
    assert sd.rounds == [1, 2]
    assert sd.sprint_rounds == {2}
    assert sd.gp[1]["x"]["positionText"] == "1"
    assert sd.sprint[2]["x"]["positionText"] == "1"
    assert sd.last_entrant == {("gp", 1): 3, ("gp", 2): 1, ("sprint", 2): 1}
    assert not averages.is_classified(dns)
    assert calls == ["2023.json", "2023/results.json", "2023/sprint.json"]


def test_season_data_wraps_network_errors(monkeypatch):
    def get(slug, params=None, use_cache=True, valid=None):
        if slug == "2023.json":
            return _schedule_payload([1])
        raise requests.HTTPError("404")
    monkeypatch.setattr(averages, "ergast_get", get)
    with pytest.raises(RuntimeError, match="cannot load 2023 race results"):
        averages.SeasonData(2023)


def test_season_data_raises_when_results_are_silently_empty(monkeypatch):
    def get(slug, params=None, use_cache=True, valid=None):
        return _schedule_payload([1, 2]) if slug == "2023.json" else \
            {"MRData": {"total": "0", "RaceTable": {"Races": []}}}
    monkeypatch.setattr(averages, "ergast_get", get)
    with pytest.raises(RuntimeError, match="no race results"):
        averages.SeasonData(2023)


def test_punishment_skipped_when_last_entrant_unknown():
    sd = season(gp={1: {"x": result("R", "Retired")}}, rounds=(1,), last={})
    assert averages.average_position(sd, "x", punish=True) is None


@pytest.mark.parametrize("value, expected", [(3, True), (21, True), (None, False)])
def test_is_classified_accepts_non_string_position_text(value, expected):
    assert averages.is_classified({"positionText": value, "status": "Finished"}) is expected


def test_is_classified_tolerates_none_status():
    assert averages.is_classified({"positionText": "4", "status": None}) is True
